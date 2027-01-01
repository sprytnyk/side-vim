"""VimMode: vim keys for a QPlainTextEdit.

It sits on the editor as an event filter. In Normal mode it takes the keys, turns them
into commands with the parser, and moves the cursor or edits the text. In Insert mode
the editor types as usual, and only Esc (or Ctrl+[) is taken.

In Visual mode the selection is the editor's own, set to exactly what vim selects, and
caret.Caret draws vim's cursor over it. A mouse drag in Normal mode starts Visual mode.
The Caret also draws the cursor in a read-only editor, where Qt draws none.

Outside Insert mode, keys typed on the Ukrainian layout work as the Latin keys in the
same place (layout_map), so `к` is `r` and Ctrl+к is Ctrl+R. The character after r is
text, so it stays as typed: `кц` replaces with ц.

Every position goes through text.Lines, which works in whole characters (a family
emoji is one) and converts to Qt's UTF-16 positions.

Undo uses the document's own undo stack, so the app's undo (Ctrl+Z in Insert mode, an
Edit menu) and vim's `u` see the same steps. Each Normal mode command is one edit
block, so one step. An insert session (from `i`, `o` or `cw` to Esc) is one step too:
Qt splits typing into several steps, or adds it to the step before, so at Esc the
session's steps are undone and its whole change is made again as one block. An app
that watches textChanged sees the text change a few times then, ending as it was.
"""

from collections.abc import Callable
from typing import Literal

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QTimer, Signal
from PySide6.QtGui import QFocusEvent, QInputMethodEvent, QKeyEvent, QKeySequence
from PySide6.QtWidgets import QApplication, QPlainTextEdit

from side_vim.core.parser import (
    CTRL_KEYS,
    INSERT_COMMANDS,
    OPERATORS,
    REPLACE,
    SPELL,
    WINDOW,
    Command,
    Parser,
    changes_text,
)
from side_vim.core.scroll import SCROLL_KEYS
from side_vim.editor.cursor import DRAWS_CURSOR as DRAWS_CURSOR
from side_vim.editor.cursor import VISUAL_MODES, Cursor
from side_vim.editor.document import KEEP_ANCHOR as KEEP_ANCHOR
from side_vim.editor.editing import MAX_REPEAT_CHARS as MAX_REPEAT_CHARS
from side_vim.editor.editing import Edits
from side_vim.editor.focus import KEEPS_KEYS
from side_vim.editor.keys import ESC, key_token, map_layout
from side_vim.editor.layouts import UKRAINIAN
from side_vim.editor.registers import RegisterStore
from side_vim.editor.repository import DocumentRepository
from side_vim.editor.undo import UndoHistory
from side_vim.editor.viewport import Viewport
from side_vim.mode import Mode
from side_vim.services.modes import ModeService
from side_vim.services.navigation import NavigationService
from side_vim.services.operators import OperatorService
from side_vim.text import split_clusters

# Qt's own keys that change the text, like Ctrl+V. Outside Insert mode they do nothing,
# so only vim's commands edit there.
QT_EDIT_KEYS = (
    QKeySequence.StandardKey.Paste,
    QKeySequence.StandardKey.Cut,
    QKeySequence.StandardKey.DeleteStartOfWord,
    QKeySequence.StandardKey.DeleteEndOfWord,
    QKeySequence.StandardKey.DeleteEndOfLine,
    QKeySequence.StandardKey.DeleteCompleteLine,
)

_default_registers = RegisterStore()

type _HandlerResult = Literal["focus_changed"] | None
type _Handlers = dict[str, Callable[[Command], _HandlerResult]]


class VimMode(QObject):
    """Vim keys for one QPlainTextEdit. Starts in Normal mode.

    clipboard: False keeps yanked and deleted text in vim's own register. True puts
    it on the system clipboard, and p pastes from there.
    escape_hook: called first on every Esc that reaches the editor. If it returns True
    (it closed a popup, say), vim does nothing else with that Esc.
    search_hook: `/` calls it with True, `?` with False. The app shows its search, and
    passes the text to set_search.
    command_hook: `:` calls it in Normal mode. The app opens its command line.
    window_hook: Ctrl+W and one more key call it with that key, in Normal mode: "h"
    for Ctrl+W h, Ctrl+W Ctrl+H and Ctrl+W Left. The app moves the focus, to a panel
    beside the editor say.
    spell_hook: the spelling commands call it in Normal mode, with the command and the
    count typed (None if none): "z=", "]s", "[s", "zg" and "zG". The app has the
    dictionary, so it suggests, moves the cursor or adds the word. z= never runs in a
    read-only editor.
    layout_map: keys outside Insert mode go through it, so a Cyrillic letter works as
    the Latin key in the same place. UKRAINIAN by default; None turns it off.

    Hooks that change focus should do so before returning. If an input method sends
    several characters at once, vim passes the rest to the new focus. If the hook moves
    focus later, vim handles the rest as keys in the editor.
    """

    mode_changed = Signal(Mode)
    pending_changed = Signal(str)

    # When a window closes, Python may clear this object while Qt still sends its
    # editor's last events. These defaults make the filter let them all through.
    _attached = False

    def __init__(self, editor: QPlainTextEdit, *, registers: RegisterStore | None = None) -> None:
        super().__init__(editor)
        self.escape_hook: Callable[[], bool] | None = None
        self.search_hook: Callable[[bool], None] | None = None
        self.command_hook: Callable[[], None] | None = None
        self.window_hook: Callable[[str], None] | None = None
        self.spell_hook: Callable[[str, int | None], None] | None = None
        self.layout_map: dict[str, str] | None = UKRAINIAN.copy()
        self._editor = editor
        self._parser = Parser()
        self._pending = ""
        self._attached = True
        self._history = UndoHistory(self, editor.document())
        self._cursor = Cursor(editor)
        self._caret = self._cursor.caret
        document = DocumentRepository(self._cursor, self._history)
        self._edits = Edits(self._cursor, document)
        self._navigation = NavigationService(self._cursor, Viewport(editor))
        self._modes = ModeService(self, self._cursor, self._history, self.mode_changed.emit)
        self._operators = OperatorService(
            self._cursor,
            self._modes,
            self._edits,
            _default_registers if registers is None else registers,
        )
        editor.installEventFilter(self)
        editor.viewport().installEventFilter(self)
        editor.cursorPositionChanged.connect(self._modes.cursor_moved)
        # the app can move the anchor alone, which doesn't move the cursor
        editor.selectionChanged.connect(self._modes.cursor_moved)
        self._modes.cursor_moved()
        self._normal_handlers, self._visual_handlers = self._handlers()

    def _handlers(self) -> tuple[_Handlers, _Handlers]:
        """What runs each command, in Normal mode and in Visual mode. They cover every
        name in the parser's tables, and the tests check that."""
        both: _Handlers = {
            "move": self._navigation.move,
            "n": self._navigation.search_next,
            "N": self._navigation.search_next,
            "/": self._app_command,
            "?": self._app_command,
            "v": self._modes.switch_visual,
            "V": self._modes.switch_visual,
            "p": self._operators.paste,
        }
        both |= dict.fromkeys(SCROLL_KEYS, self._navigation.scroll)
        both |= dict.fromkeys(OPERATORS, self._operators.operate)
        normal = both | dict.fromkeys(INSERT_COMMANDS, self._modes.start_insert)
        normal |= {
            ":": self._app_command,
            "P": self._operators.paste,
            "J": self._edits.join,
            "u": self._edits.undo,
            "<C-r>": self._edits.undo,
            REPLACE: self._edits.replace,
            "~": self._edits.switch_case,
            WINDOW: self._app_command,
        }
        normal |= dict.fromkeys(SPELL, self._app_command)
        visual = both | {
            "o": self._cursor.swap_ends,
            REPLACE: self._operators.change_each_char,
            "~": self._operators.change_each_char,
        }
        return normal, visual

    @property
    def registers(self) -> RegisterStore:
        return self._operators.registers

    @registers.setter
    def registers(self, registers: RegisterStore) -> None:
        self._operators.registers = registers

    @property
    def clipboard(self) -> bool:
        return self._operators.clipboard

    @clipboard.setter
    def clipboard(self, enabled: bool) -> None:
        self._operators.clipboard = enabled

    @property
    def mode(self) -> Mode:
        return self._cursor.mode

    @property
    def enabled(self) -> bool:
        return self._attached and self._cursor.enabled

    def set_search(self, text: str, forward: bool = True) -> None:
        """Search for plain text, like typing it after `/` (forward) or `?` in vim and
        pressing Enter: the cursor goes to the next match, if there is one. After that n
        looks for the text the same way, and N the other way."""
        self._navigation.set_search(text, forward)

    def normal(self) -> None:
        """Go to Normal mode as Esc does: what was typed since `i` is one undo step,
        and Visual mode drops its selection. For an app that takes the user back to
        the text, from its search bar say."""
        if self.enabled:
            self._escape()

    def set_enabled(self, enabled: bool) -> None:
        """False: a plain editor again, with its own cursor. True: back in Normal mode."""
        if not self._attached:
            return
        self._modes.drop_insert()
        self._cursor.drop_visual()
        self._clear_pending()
        self._cursor.enabled = enabled
        if enabled:
            self._modes.reset()
        else:
            self._cursor.update()

    def detach(self) -> None:
        """Take vim off the editor for good."""
        if not self._attached:
            return
        self.set_enabled(False)
        self._attached = False
        self._history.clear()
        self._editor.removeEventFilter(self)
        self._editor.viewport().removeEventFilter(self)
        self._editor.cursorPositionChanged.disconnect(self._modes.cursor_moved)
        self._editor.selectionChanged.disconnect(self._modes.cursor_moved)
        self._caret.detach()
        self.deleteLater()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if not self.enabled:
            return False
        kind = event.type()
        if watched is not self._editor:
            if kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
                # a click forgets the column j and k aim for, even on the same spot
                self._cursor.forget_column()
                self._modes.mouse_down = True
            elif kind == QEvent.Type.MouseButtonRelease:
                self._modes.mouse_down = False
            elif kind == QEvent.Type.Resize:
                # Qt skips the call if the caret is deleted before the timer fires
                QTimer.singleShot(0, self._caret, self._caret.place)
            return False
        if kind == QEvent.Type.ShortcutOverride:
            assert isinstance(event, QKeyEvent)
            token = self._token(event)
            if self._app_first(token):
                return False
            if self._takes(token) or self._blocks(event):
                event.accept()
                return True
            return False
        if kind == QEvent.Type.KeyPress:
            assert isinstance(event, QKeyEvent)
            return self._key_press(event)
        if kind == QEvent.Type.InputMethod:
            if self.mode is Mode.INSERT:
                return False
            # Outside Insert mode an input method's text never goes in: it's keys. On
            # Linux, letters typed on a layout like Ukrainian often come this way.
            assert isinstance(event, QInputMethodEvent)
            self._input_keys(event.commitString())
            return True
        if kind == QEvent.Type.ReadOnlyChange:
            # the app's setReadOnly: its flags are the ones to put back after Visual
            self._cursor.interaction_flags_changed()
            if self.mode is Mode.INSERT and self._cursor.read_only():
                self._modes.leave_insert()
            self._cursor.update()
        if kind in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            self._caret.restart_blink()
        if kind == QEvent.Type.FocusOut:
            assert isinstance(event, QFocusEvent)
            if event.reason() not in KEEPS_KEYS:
                # another widget has the focus now. Like a click in another window in
                # vim, that drops the pending keys.
                self._clear_pending()
        if kind == QEvent.Type.FontChange:
            # the editor lays out the text again first
            QTimer.singleShot(0, self, self._cursor.update)
        return False

    def _token(self, event: QKeyEvent) -> str | None:
        token = key_token(event)
        return None if token is None else self._mapped(token)

    def _mapped(self, token: str) -> str:
        """The key as vim reads it now: through layout_map, outside Insert mode. In
        Insert mode only Ctrl+х maps, to Esc, since it's the key of Ctrl+[. r's
        character is text, so only Ctrl keys map then, for Ctrl+V and Ctrl+K."""
        mapped = map_layout(token, self.layout_map)
        if self.mode is Mode.INSERT:
            return ESC if mapped == ESC else token
        if self._parser.wants_text and not token.startswith("<C-"):
            return token
        return mapped

    def _takes(self, token: str | None) -> bool:
        """True if vim handles this key now, instead of the editor or the app."""
        if token is None:
            return False
        if self.mode is Mode.INSERT:
            return token == ESC
        if token == ESC:
            # Esc with nothing pending goes on to the app, to close a dialog say
            return bool(self._parser.pending) or self.mode in VISUAL_MODES
        if token.startswith("<C-"):
            return token in CTRL_KEYS or self._parser.wants_any_key
        # every other key is vim's, so Normal mode never types text
        return True

    def _app_first(self, token: str | None) -> bool:
        """True for an Alt key, unless r or Ctrl+W waits for the next key. The app's
        shortcuts get it first, so Alt+H can open a Help menu, as in gvim with
        winaltkeys=menu. side-vim has no Alt keys. If no shortcut takes the key, the key
        press still comes here, so Normal mode types no text."""
        return token is not None and token.startswith("<A-") and not self._parser.wants_any_key

    def _blocks(self, event: QKeyEvent) -> bool:
        """True for a key of Qt's that would change the text outside Insert mode. Vim's
        keys come first: on Linux, Ctrl+U deletes a line in Qt but scrolls in vim."""
        return self.mode is not Mode.INSERT and any(event.matches(key) for key in QT_EDIT_KEYS)

    def _key_press(self, event: QKeyEvent) -> bool:
        token = self._token(event)
        if token == ESC and self.escape_hook is not None and self.escape_hook():
            return True
        if not self._takes(token):
            return self._blocks(event)
        assert token is not None
        if token == ESC and not self._parser.wants_text:
            self._escape()
            return True
        self._feed(token)
        return True

    def _feed(self, token: str) -> bool:
        command = self._parser.feed(token, visual=self.mode in VISUAL_MODES)
        if command is None:
            self._emit_pending()
            return False
        if self._pending:
            mode = self.mode
            target = self._modes.target()
            self._emit_pending()
            if not self._modes.can_continue(mode, target):
                return False
        visual = self.mode in VISUAL_MODES
        if changes_text(command, visual) and self._cursor.read_only():
            return False
        handlers = self._visual_handlers if visual else self._normal_handlers
        return handlers[command.name](command) == "focus_changed"

    def _input_keys(self, text: str) -> None:
        """Text from an input method outside Insert mode, as keys one by one. If one of
        them starts Insert mode (like `i`), the rest is typed."""
        chars = split_clusters(text)
        for i, ch in enumerate(chars):
            if self.mode is Mode.INSERT:
                cursor = self._editor.textCursor()
                cursor.insertText("".join(chars[i:]))
                self._editor.setTextCursor(cursor)
                return
            if self._feed(self._mapped(ch)):
                target = QApplication.focusWidget()
                if target is not None and i + 1 < len(chars):
                    event = QInputMethodEvent()
                    event.setCommitString("".join(chars[i + 1 :]))
                    QCoreApplication.sendEvent(target, event)
                return

    def _escape(self) -> None:
        if self.mode is Mode.INSERT:
            self._modes.leave_insert()
            return
        self._clear_pending()
        if self.mode in VISUAL_MODES:
            self._modes.leave_visual()

    def _app_command(self, command: Command) -> _HandlerResult:
        focus = QApplication.focusWidget()
        if command.name in ("/", "?"):
            if self.search_hook is not None:
                self.search_hook(command.name == "/")
        elif command.name == ":":
            if self.command_hook is not None:
                self.command_hook()
        elif command.name == WINDOW:
            if self.window_hook is not None and command.key is not None:
                self.window_hook(command.key)
        elif self.spell_hook is not None:
            self.spell_hook(command.name, command.count)
        return "focus_changed" if QApplication.focusWidget() is not focus else None

    def _clear_pending(self) -> None:
        self._parser.reset()
        self._emit_pending()

    def _emit_pending(self) -> None:
        pending = self._parser.pending
        if pending != self._pending:
            self._pending = pending
            self.pending_changed.emit(pending)
