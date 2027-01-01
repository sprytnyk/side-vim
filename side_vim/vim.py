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
from contextlib import suppress

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QTimer, Signal
from PySide6.QtGui import QFocusEvent, QInputMethodEvent, QKeyEvent, QKeySequence, QTextCursor
from PySide6.QtWidgets import QApplication, QPlainTextEdit

from side_vim.core.edits import Register, visual_start
from side_vim.core.motions import (
    Range,
    column_for,
    first_non_blank,
    range_text,
    screen_col,
    visual_range,
)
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
from side_vim.core.scroll import SCROLL_KEYS, scroll
from side_vim.editor.cursor import DRAWS_CURSOR as DRAWS_CURSOR
from side_vim.editor.cursor import VISUAL_MODES, Cursor
from side_vim.editor.document import KEEP_ANCHOR as KEEP_ANCHOR
from side_vim.editor.document import CommandTarget, DocumentLines
from side_vim.editor.editing import MAX_REPEAT_CHARS as MAX_REPEAT_CHARS
from side_vim.editor.editing import Edits, can_repeat, takes_nothing
from side_vim.editor.focus import KEEPS_KEYS
from side_vim.editor.insert import InsertSession
from side_vim.editor.keys import ESC, key_token, map_layout
from side_vim.editor.layouts import UKRAINIAN
from side_vim.editor.registers import RegisterStore
from side_vim.editor.undo import UndoHistory
from side_vim.mode import Mode
from side_vim.text import PARAGRAPH_SEPARATOR, Pos, split_clusters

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

type _Handlers = dict[str, Callable[[Command], None]]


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
    _insert: InsertSession | None = None

    def __init__(self, editor: QPlainTextEdit, *, registers: RegisterStore | None = None) -> None:
        super().__init__(editor)
        self.registers = _default_registers if registers is None else registers
        self.clipboard = False
        self.escape_hook: Callable[[], bool] | None = None
        self.search_hook: Callable[[bool], None] | None = None
        self.command_hook: Callable[[], None] | None = None
        self.window_hook: Callable[[str], None] | None = None
        self.spell_hook: Callable[[str, int | None], None] | None = None
        self.layout_map: dict[str, str] | None = UKRAINIAN.copy()
        # what Ctrl+D and Ctrl+U scroll, once a count set it (vim's 'scroll')
        self._scroll_amount: int | None = None
        self._editor = editor
        self._parser = Parser()
        self._pending = ""
        self._attached = True
        self._mouse_down = False
        self._history = UndoHistory(self, editor.document())
        self._cursor = Cursor(editor)
        self._caret = self._cursor.caret
        self._edits = Edits(self._cursor, self._history)
        editor.installEventFilter(self)
        editor.viewport().installEventFilter(self)
        editor.cursorPositionChanged.connect(self._on_cursor_moved)
        # the app can move the anchor alone, which doesn't move the cursor
        editor.selectionChanged.connect(self._on_cursor_moved)
        self._on_cursor_moved()
        self._normal_handlers, self._visual_handlers = self._handlers()

    def _handlers(self) -> tuple[_Handlers, _Handlers]:
        """What runs each command, in Normal mode and in Visual mode. They cover every
        name in the parser's tables, and the tests check that."""
        both: _Handlers = {
            "move": self._cursor.move,
            "n": self._cursor.search_next,
            "N": self._cursor.search_next,
            "/": self._open_search,
            "?": self._open_search,
            "v": self._switch_visual,
            "V": self._switch_visual,
        }
        both |= dict.fromkeys(SCROLL_KEYS, self._scroll)
        both |= dict.fromkeys(OPERATORS, self._operate)
        normal = both | dict.fromkeys(INSERT_COMMANDS, self._start_insert)
        normal |= {
            ":": self._open_command,
            "p": self._paste,
            "P": self._paste,
            "J": self._edits.join,
            "u": self._edits.undo,
            "<C-r>": self._edits.undo,
            REPLACE: self._edits.replace,
            "~": self._edits.switch_case,
            WINDOW: self._window,
        }
        normal |= dict.fromkeys(SPELL, self._spell)
        visual = both | {
            "p": self._visual_paste,
            "o": self._cursor.swap_ends,
            REPLACE: self._change_each_char,
            "~": self._change_each_char,
        }
        return normal, visual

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
        text = text.replace("\r\n", "\n").replace(PARAGRAPH_SEPARATOR, "\n")
        pattern = tuple(split_clusters(part) for part in text.split("\n"))
        self._cursor.search = (pattern, forward) if text else None
        if self.enabled and self.mode is not Mode.INSERT:
            self._cursor.search_next(Command("n"))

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
        self._drop_insert()
        self._cursor.drop_visual()
        self._clear_pending()
        self._cursor.enabled = enabled
        if enabled:
            self._set_mode(Mode.NORMAL)
            self._on_cursor_moved()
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
        self._editor.cursorPositionChanged.disconnect(self._on_cursor_moved)
        self._editor.selectionChanged.disconnect(self._on_cursor_moved)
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
                self._mouse_down = True
            elif kind == QEvent.Type.MouseButtonRelease:
                self._mouse_down = False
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
            self._cursor.saved_flags = None
            if self.mode is Mode.INSERT and self._cursor.read_only():
                self._leave_insert()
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
            target = CommandTarget(self._editor)
            self._emit_pending()
            if not self._can_continue(mode, target):
                return False
        focus = QApplication.focusWidget()
        self._run(command)
        is_hook = command.name in (":", "/", "?", WINDOW) or command.name in SPELL
        return is_hook and QApplication.focusWidget() is not focus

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
            self._leave_insert()
            return
        self._clear_pending()
        if self.mode in VISUAL_MODES:
            self._leave_visual()

    def _run(self, command: Command) -> None:
        visual = self.mode in VISUAL_MODES
        if changes_text(command, visual) and self._cursor.read_only():
            return
        handlers = self._visual_handlers if visual else self._normal_handlers
        handlers[command.name](command)

    def _open_search(self, command: Command) -> None:
        if self.search_hook is not None:
            self.search_hook(command.name == "/")

    def _open_command(self, command: Command) -> None:
        if self.command_hook is not None:
            self.command_hook()

    def _window(self, command: Command) -> None:
        if self.window_hook is not None and command.key is not None:
            self.window_hook(command.key)

    def _spell(self, command: Command) -> None:
        if self.spell_hook is not None:
            self.spell_hook(command.name, command.count)

    def _view(self) -> tuple[int, int, int]:
        """The first line on the screen, how many lines fit on it, and the highest
        first line the editor scrolls to (the last line at the bottom)."""
        first, _, height = self._visible()
        rows = self._editor.verticalScrollBar().maximum()
        document = self._editor.document()
        block = document.findBlockByLineNumber(rows)
        if not block.isValid():
            block = document.lastBlock()
        return first, height, block.blockNumber()

    def _visible(self) -> tuple[int, int, int]:
        """The first and last lines fully on the screen, and how many lines fit on it
        (vim's window height). Lines can differ in height: emoji often make a line
        taller. Past the end of the text, lines as high as the last one would fit."""
        editor = self._editor
        offset = editor.contentOffset()
        bottom = editor.viewport().height()
        block = editor.firstVisibleBlock()
        first = last = block.blockNumber()
        count = 0
        while block.isValid():
            geometry = editor.blockBoundingGeometry(block).translated(offset)
            if geometry.bottom() > bottom + 0.5 and count:
                break
            last = block.blockNumber()
            count += 1
            if not block.next().isValid():
                row = geometry.height() / max(block.lineCount(), 1)
                if row > 0:
                    count += max(int((bottom - geometry.bottom()) // row), 0)
            block = block.next()
        return first, last, max(count, 1)

    def _scroll_to(self, line: int) -> None:
        """Scroll so that a line is the first on the screen, as far as the editor goes."""
        block = self._editor.document().findBlockByNumber(line)
        self._editor.verticalScrollBar().setValue(block.firstLineNumber())

    def _scroll(self, command: Command) -> None:
        lines = self._cursor.lines()
        pos = self._cursor.pos(lines)
        top, height, max_top = self._view()
        scrolled = scroll(
            command.name,
            command.count,
            top=top,
            line=pos.line,
            height=height,
            lines=len(lines),
            max_top=max_top,
            amount=self._scroll_amount,
        )
        if scrolled is None:
            return
        self._scroll_amount = scrolled.amount
        want = self._cursor.wanted()
        self._scroll_to(scrolled.top)
        # keep the cursor on a line that's fully on the screen, like vim
        first, last, _ = self._visible()
        line = min(max(scrolled.line, first), last)
        visual = self.mode in VISUAL_MODES
        text = lines[line]
        if not scrolled.keep_column:
            self._cursor.go(lines, Pos(line, first_non_blank(text)))
            self._cursor.forget_column()
        elif line != pos.line:
            tabstop = self._cursor.tabstop()
            if want is None:
                want = screen_col(lines[pos.line], pos.col, tabstop)
            col = column_for(text, want, visual, tabstop)
            self._cursor.go(lines, Pos(line, col))
            self._cursor.remember_column(want)

    def _on_cursor_moved(self) -> None:
        """Outside Insert mode, keep the cursor on a character, never after the last
        one, and never inside one (an app or Qt's flag bug can put it there)."""
        if not self.enabled or self._cursor.busy or self.mode is Mode.INSERT:
            return
        cursor = self._editor.textCursor()
        if cursor.isNull():
            # With a selection, Qt's setPlainText signals a move while it has no
            # cursor yet. It signals again once it has one.
            return
        if self.mode in VISUAL_MODES:
            self._visual_cursor_moved(cursor)
            return
        if cursor.hasSelection():
            if self._mouse_down:
                self._adopt_selection(cursor)
            else:
                self._cursor.update()
            return
        lines = self._cursor.lines()
        pos = lines.from_qt(cursor.position())
        fixed = Pos(pos.line, min(pos.col, max(len(lines[pos.line]) - 1, 0)))
        if lines.to_qt(fixed) != cursor.position():
            self._cursor.go(lines, fixed)
        else:
            self._cursor.update()

    def _switch_visual(self, command: Command) -> None:
        mode = Mode.VISUAL if command.name == "v" else Mode.VISUAL_LINE
        if mode is self.mode:
            self._leave_visual()
            return
        self._cursor.start_visual()
        if self._set_mode(mode):
            self._cursor.show_visual()

    def _adopt_selection(self, cursor: QTextCursor) -> None:
        self._cursor.adopt_selection(cursor)
        self._set_mode(Mode.VISUAL)

    def _visual_cursor_moved(self, cursor: QTextCursor) -> None:
        """The editor's cursor moved in Visual mode, and not by vim: a click, a drag, or
        the app. Text changes move both ends along, which shows nothing new."""
        if not self._mouse_down and self._cursor.matches_selection(cursor):
            self._cursor.update()
        elif cursor.hasSelection():
            self._adopt_selection(cursor)
        else:
            # a click, or the app put the cursor somewhere: back to Normal mode there
            self._cursor.drop_visual()
            self._set_mode(Mode.NORMAL)
            self._on_cursor_moved()

    def _leave_visual(
        self, command: Command | None = None
    ) -> tuple[DocumentLines, Range, Pos] | None:
        lines = self._cursor.lines()
        anchor, end = self._cursor.selection(lines)
        linewise = self.mode is Mode.VISUAL_LINE
        r = visual_range(lines, anchor, end, linewise)
        start = visual_start(anchor, end, linewise)
        target = CommandTarget(self._editor, r if command else None)
        self._cursor.drop_visual()
        if not self._set_mode(Mode.NORMAL, target, end) or command is None:
            return None
        if changes_text(command, visual=True) and self._cursor.read_only():
            return None
        return lines, r, start

    def _operate(self, command: Command) -> None:
        name = command.name
        visual = self.mode in VISUAL_MODES
        target = self._leave_visual(command) if visual else self._edits.motion_range(command)
        if target is None:
            return
        lines, r, start = target
        empty = takes_nothing(r, self._has_no_lines(lines))
        if name == "c":
            self._change_text(lines, r, start, empty)
        elif name == "y":
            if not self._store(lines, r, yank=True):
                return
            self._cursor.put(lines, start)
            self._cursor.forget_column()  # j and k aim for the cursor's column again
        elif name == "d":
            if empty and visual:
                self._cursor.put(lines, start)
            elif not empty and self._store(lines, r):
                self._edits.delete(lines, r, start)

    def _change_each_char(self, command: Command) -> None:
        char = command.key
        if char == "\r":
            return
        target = self._leave_visual(command)
        if target is not None:
            self._edits.change_each_char(*target, char)

    def _visual_paste(self, command: Command) -> None:
        """p in Visual mode: the register's text takes the selection's place, and the
        selection goes into the register. Whole lines put in part of a line go on lines
        of their own; part of a line put over whole lines becomes a line."""
        count = command.count or 1
        register = self.registers.read(clipboard=self.clipboard)
        if not can_repeat(register.text, count):
            return
        target = self._leave_visual(command)
        if target is None:
            return
        lines, r, start = target
        no_lines = self._has_no_lines(lines)
        empty = takes_nothing(r, no_lines)
        if not empty and not self._store(lines, r):
            return
        if not register.text:
            if not empty:
                self._edits.delete(lines, r, start)
            return
        self._edits.visual_paste(lines, r, start, register, count, no_lines)

    def _paste(self, command: Command) -> None:
        register = self.registers.read(clipboard=self.clipboard)
        count = command.count or 1
        if not register.text or not can_repeat(register.text, count):
            return
        self._edits.paste(register, count, command.name == "p")

    def _store(self, lines: DocumentLines, r: Range, *, yank: bool = False) -> bool:
        value = Register(range_text(lines, r), r.linewise)
        if not self.clipboard:
            self.registers.write(value)
            return True
        mode = self.mode
        target = CommandTarget(self._editor, r)
        self.registers.write(value, clipboard=True)
        return self._can_continue(mode, target) and (yank or not self._cursor.read_only())

    def _has_no_lines(self, lines: DocumentLines) -> bool:
        self._history.check(self._editor.document())
        return self._history.no_lines and len(lines) == 1 and not lines[0]

    def _change_text(self, lines: DocumentLines, r: Range, start: Pos, empty: bool) -> None:
        """c: delete the range and type in its place. Whole lines leave one empty line
        (no autoindent). The delete and the typing are one undo step."""
        if r.linewise and r.end.line > r.start.line:
            # vim deletes the lines below the first one with the cursor a line down, so
            # that's where its undo puts it back
            start = Pos(start.line + 1, start.col)
        change = None if empty else (lines, r)
        insert = self._begin_insert(start, count=1, open_line=False, change=change)
        if insert is not None:
            insert.change(lines, r, empty)

    def _start_insert(self, command: Command) -> None:
        lines = self._cursor.lines()
        pos = self._cursor.pos(lines)
        name = command.name
        open_line = name in ("o", "O")
        insert = self._begin_insert(pos if open_line else None, command.count or 1, open_line)
        if insert is not None:
            insert.start(lines, pos, name)

    def _begin_insert(
        self,
        saved: Pos | None,
        count: int,
        open_line: bool,
        change: tuple[DocumentLines, Range] | None = None,
    ) -> InsertSession | None:
        """Start an insert session, before anything in it changes the text."""
        target = CommandTarget(self._editor, change[1] if change else None)
        if (
            not self._set_mode(Mode.INSERT, target)
            or self._cursor.read_only()
            or (change is not None and not self._store(*change))
        ):
            if self.mode is Mode.INSERT:
                self._set_mode(Mode.NORMAL)
            return None
        self._insert = InsertSession(self._cursor, self._history, saved, count, open_line)
        document = self._insert.document
        document.undoCommandAdded.connect(self._on_undo_step)
        document.contentsChange.connect(self._on_insert_change)
        document.redoAvailable.connect(self._on_redo_available)
        return self._insert

    def _on_undo_step(self) -> None:
        if self._insert is not None and not self._cursor.busy:
            self._insert.undo_steps += 1

    def _on_insert_change(self, position: int, removed: int, added: int) -> None:
        if self._insert is not None and not self._cursor.busy:
            self._insert.on_change(position)

    def _on_redo_available(self, available: bool) -> None:
        if available and self._insert is not None and not self._cursor.busy:
            self._insert.redo_became_available = True

    def _leave_insert(self) -> None:
        insert = self._insert
        if insert is not None and insert.document is self._editor.document():
            if insert.count > 1:
                insert.repeat()
            self._disconnect(insert)
            insert.finish()
        else:
            # A tab switch may have deleted the old document. Drop its session
            # before reading it again or repeating its text in the new one.
            self._drop_insert()
        if not self._set_mode(Mode.NORMAL):
            return
        # like vim, the cursor steps back onto the last character typed
        lines = self._cursor.lines()
        pos = self._cursor.pos(lines)
        self._cursor.go(lines, Pos(pos.line, max(pos.col - 1, 0)))

    def _disconnect(self, insert: InsertSession) -> None:
        self._insert = None
        document = insert.document
        with suppress(RuntimeError, TypeError):
            document.undoCommandAdded.disconnect(self._on_undo_step)
            document.contentsChange.disconnect(self._on_insert_change)
            document.redoAvailable.disconnect(self._on_redo_available)

    def _drop_insert(self) -> None:
        """End a session without making it one undo step."""
        insert = self._insert
        if insert is None:
            return
        self._disconnect(insert)
        self._history.clear()
        document = self._editor.document()
        self._history.sync(document)
        if insert.document is not document:
            self._history.no_lines = document.isEmpty()
        elif insert.edited:
            self._history.no_lines = False

    def _can_continue(self, mode: Mode, target: CommandTarget) -> bool:
        return self.enabled and self.mode is mode and target.unchanged(self._editor)

    def _set_mode(
        self, mode: Mode, target: CommandTarget | None = None, position: Pos | None = None
    ) -> bool:
        if target is None:
            target = CommandTarget(self._editor)
        changed = mode is not self.mode
        self._cursor.mode = mode
        if position is None:
            self._cursor.update()
        else:
            with self._cursor.suspend_tracking():
                self._cursor.put(self._cursor.lines(), position)
        if changed:
            self.mode_changed.emit(mode)
        return self._can_continue(mode, target)

    def _clear_pending(self) -> None:
        self._parser.reset()
        self._emit_pending()

    def _emit_pending(self) -> None:
        pending = self._parser.pending
        if pending != self._pending:
            self._pending = pending
            self.pending_changed.emit(pending)
