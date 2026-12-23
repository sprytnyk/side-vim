from collections.abc import Iterator
from contextlib import contextmanager

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor, QTextDocument
from PySide6.QtWidgets import QPlainTextEdit

from side_vim.core.motions import move, visual_range
from side_vim.core.parser import Command
from side_vim.core.search import Pattern, search
from side_vim.editor.caret import Caret, char_width
from side_vim.editor.document import KEEP_ANCHOR, DocumentLines
from side_vim.mode import Mode
from side_vim.text import Pos

VISUAL_MODES = frozenset({Mode.VISUAL, Mode.VISUAL_LINE})

# The editor draws its cursor only if one of these is on.
DRAWS_CURSOR = Qt.TextInteractionFlag.TextEditable | Qt.TextInteractionFlag.TextSelectableByKeyboard


class _Selection:
    def __init__(self, document: QTextDocument, anchor: int, end: int) -> None:
        self.anchor = QTextCursor(document)
        self.anchor.setPosition(anchor)
        self.end = QTextCursor(document)
        self.end.setPosition(end)

    def swap(self) -> None:
        self.anchor, self.end = self.end, self.anchor


class Cursor:
    def __init__(self, editor: QPlainTextEdit) -> None:
        self.editor = editor
        self.mode = Mode.NORMAL
        self.enabled = True
        self.search: tuple[Pattern, bool] | None = None
        # the screen column j and k aim for, valid while the cursor stays where we put it
        self._want: tuple[int, int, tuple[QTextDocument, int]] | None = None
        self._plain_cursor: tuple[int, bool] | None = None
        # set while vim edits, so the signals that fires don't count as the user's
        self.busy = False
        # Visual mode: the two ends of the selection, as positions Qt moves along when
        # the text changes. None outside Visual mode.
        self._visual: _Selection | None = None
        self.caret = Caret(editor)
        # the editor's interaction flags while Visual mode has turned DRAWS_CURSOR off
        self.saved_flags: Qt.TextInteractionFlag | None = None

    @contextmanager
    def suspend_tracking(self) -> Iterator[None]:
        self.busy = True
        try:
            yield
        finally:
            self.busy = False

    def read_only(self) -> bool:
        """The app made the editor read-only (Visual mode's own change doesn't count)."""
        flags = self.saved_flags
        if flags is None:
            flags = self.editor.textInteractionFlags()
        return not flags & Qt.TextInteractionFlag.TextEditable

    def lines(self) -> DocumentLines:
        """The text as it is now. Make a new one after changing the text."""
        return DocumentLines(self.editor.document())

    def position(self) -> int:
        """vim's cursor as a Qt position. In Visual mode it's one end of the selection,
        not always where the editor's cursor is."""
        if self._visual is not None:
            return self._visual.end.position()
        return self.editor.textCursor().position()

    def pos(self, lines: DocumentLines) -> Pos:
        return lines.from_qt(self.position())

    def go(self, lines: DocumentLines, pos: Pos) -> None:
        if self._visual is not None:
            self._visual.end.setPosition(lines.to_qt(pos))
            self.show_visual()
            return
        cursor = self.editor.textCursor()
        cursor.setPosition(lines.to_qt(pos))
        self.editor.setTextCursor(cursor)
        self.update()

    def put(self, lines: DocumentLines, pos: Pos) -> None:
        """Go to pos, kept on a character of a line that exists, as Normal mode wants."""
        line = min(max(pos.line, 0), len(lines) - 1)
        last_col = max(len(lines[line]) - 1, 0)
        self.go(lines, Pos(line, min(max(pos.col, 0), last_col)))

    def remember_column(self, column: int) -> None:
        self._want = column, self.position(), self._version()

    def forget_column(self) -> None:
        self._want = None

    def _version(self) -> tuple[QTextDocument, int]:
        document = self.editor.document()
        return document, document.revision()

    def tabstop(self) -> int:
        """The editor's tab width in spaces."""
        space = self.editor.fontMetrics().horizontalAdvance(" ")
        if space <= 0:
            return 8
        return max(1, round(self.editor.tabStopDistance() / space))

    def wanted(self) -> int | None:
        """The screen column j and k aim for, if the cursor is still where vim put it."""
        if self._want is None:
            return None
        column, position, version = self._want
        if position == self.position() and version == self._version():
            return column
        return None

    def move(self, command: Command) -> None:
        assert command.motion is not None
        lines = self.lines()
        moved = move(
            lines,
            self.pos(lines),
            command.motion,
            command.count,
            want=self.wanted(),
            visual=self.mode in VISUAL_MODES,
            tabstop=self.tabstop(),
        )
        if moved is None:
            return
        self.go(lines, moved.pos)
        self.remember_column(moved.want)

    def search_next(self, command: Command) -> None:
        if self.search is None:
            return
        pattern, forward = self.search
        lines = self.lines()
        found = search(
            lines, self.pos(lines), pattern, forward == (command.name == "n"), command.count
        )
        if found is None:
            return
        self.go(lines, found)
        self.forget_column()

    def update(self) -> None:
        """A block cursor in Normal mode, the editor's own cursor in Insert mode. In
        Visual mode the editor's cursor is hidden and the Caret draws vim's.

        Qt draws a wide cursor by inverting what's under it, so a dim character, like a
        comment, stays dim on the block. In overwrite mode Qt draws the character in
        the background colour on the block, as vim does, so overwrite mode is on
        outside Insert mode. Typing doesn't change, since vim takes the keys there."""
        visual = self.enabled and self.mode in VISUAL_MODES and self._visual is not None
        if self.enabled and self.mode is not Mode.INSERT:
            if self._plain_cursor is None:
                self._plain_cursor = self.editor.cursorWidth(), self.editor.overwriteMode()
            width = 0 if visual else char_width(self.editor, self.position())
            self._set_cursor(width, overwrite=True)
        elif self._plain_cursor is not None:
            width, overwrite = self._plain_cursor
            self._plain_cursor = None
            self._set_cursor(width, overwrite)
        self._hide_editor_cursor(visual)
        # a read-only editor draws no cursor of its own
        no_cursor = not self.editor.textInteractionFlags() & DRAWS_CURSOR
        normal = self.enabled and self.mode is Mode.NORMAL and no_cursor
        self.caret.show_at(self.position() if visual or normal else None)

    def _set_cursor(self, width: int, overwrite: bool) -> None:
        """Qt repaints only the cursor's new area when its width changes, and nothing
        when overwrite mode changes, so the block turning into Insert mode's line left
        the rest of the block on screen. Both areas are repainted here; the old one is
        read first, since overwrite mode makes it wider."""
        editor = self.editor
        if (editor.cursorWidth(), editor.overwriteMode()) != (width, overwrite):
            editor.viewport().update(editor.cursorRect())
            editor.setOverwriteMode(overwrite)
            editor.setCursorWidth(width)
            editor.viewport().update(editor.cursorRect())

    def _hide_editor_cursor(self, hide: bool) -> None:
        """Width 0 doesn't hide the editor's cursor everywhere: on a screen scaled by a
        fraction (125%, 150%) Qt still draws a thin blinking line. So in Visual mode the
        editor stops taking keys to edit (vim takes them anyway), and then Qt draws no
        cursor. Meanwhile isReadOnly() is True. If the app changes the flags meanwhile
        (setReadOnly, or other flags), its change stays."""
        flags = self.editor.textInteractionFlags()
        if hide:
            if self.saved_flags is None and flags & DRAWS_CURSOR:
                self.saved_flags = flags
                self.editor.setTextInteractionFlags(flags & ~DRAWS_CURSOR)
        elif self.saved_flags is not None:
            if flags == self.saved_flags & ~DRAWS_CURSOR:
                self.editor.setTextInteractionFlags(self.saved_flags)
            self.saved_flags = None

    def start_visual(self) -> None:
        if self._visual is None:
            position = self.editor.textCursor().position()
            self._visual = _Selection(self.editor.document(), position, position)

    def swap_ends(self, command: Command) -> None:
        """o in Visual mode: the cursor goes to the other end of the selection."""
        assert self._visual is not None
        self._visual.swap()
        self.forget_column()
        self.show_visual()

    def matches_selection(self, cursor: QTextCursor) -> bool:
        return (
            self._visual is not None
            and self._visual.anchor.document() is self.editor.document()
            and self._qt_selection(self.lines()) == (cursor.anchor(), cursor.position())
        )

    def selection(self, lines: DocumentLines) -> tuple[Pos, Pos]:
        """The two ends of the Visual selection: where it started, and the cursor."""
        assert self._visual is not None
        return (
            lines.from_qt(self._visual.anchor.position()),
            lines.from_qt(self._visual.end.position()),
        )

    def _qt_selection(self, lines: DocumentLines) -> tuple[int, int]:
        """The editor's anchor and position that show the Visual selection."""
        anchor, end = self.selection(lines)
        r = visual_range(lines, anchor, end, self.mode is Mode.VISUAL_LINE)
        low, high = lines.span(r)
        return (low, high) if anchor <= end else (high, low)

    def show_visual(self) -> None:
        """Set the editor's selection to the Visual one, and draw the cursor."""
        anchor, position = self._qt_selection(self.lines())
        cursor = self.editor.textCursor()
        if (cursor.anchor(), cursor.position()) != (anchor, position):
            cursor.setPosition(anchor)
            cursor.setPosition(position, KEEP_ANCHOR)
            with self.suspend_tracking():
                self.editor.setTextCursor(cursor)
        self.update()

    def adopt_selection(self, cursor: QTextCursor) -> None:
        """Visual mode for a selection the mouse or the app made: the same characters,
        with vim's cursor on the last one at the editor's cursor end."""
        lines = self.lines()
        first = lines.from_qt(cursor.selectionStart())
        last = lines.from_qt(cursor.selectionEnd())
        if last.col > 0:
            last = Pos(last.line, last.col - 1)
        elif last.line > first.line:
            last = Pos(last.line - 1, len(lines[last.line - 1]))
        anchor, end = (first, last) if cursor.position() >= cursor.anchor() else (last, first)
        self._visual = _Selection(self.editor.document(), lines.to_qt(anchor), lines.to_qt(end))
        self.forget_column()

    def drop_visual(self) -> None:
        """Forget the Visual selection; the editor's selection stays as it is."""
        self._visual = None
        self.caret.show_at(None)
