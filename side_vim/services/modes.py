from collections.abc import Callable
from contextlib import suppress

from PySide6.QtCore import QObject
from PySide6.QtGui import QTextCursor

from side_vim.core.edits import visual_start
from side_vim.core.motions import Range, visual_range
from side_vim.core.parser import Command, changes_text
from side_vim.editor.cursor import VISUAL_MODES, Cursor
from side_vim.editor.document import CommandTarget, EditRange
from side_vim.editor.insert import InsertSession
from side_vim.editor.undo import UndoHistory
from side_vim.mode import Mode
from side_vim.text import Pos


class ModeService(QObject):
    _insert: InsertSession | None = None

    def __init__(
        self, parent: QObject, cursor: Cursor, history: UndoHistory, notify: Callable[[Mode], None]
    ) -> None:
        super().__init__(parent)
        self._cursor = cursor
        self._editor = cursor.editor
        self._history = history
        self._notify = notify
        self.mouse_down = False

    def target(self, span: Range | None = None) -> CommandTarget:
        return CommandTarget(self._editor, span)

    def can_continue(self, mode: Mode, target: CommandTarget) -> bool:
        return self._cursor.enabled and self._cursor.mode is mode and target.unchanged(self._editor)

    def reset(self) -> None:
        self._set_mode(Mode.NORMAL)
        self.cursor_moved()

    def _set_mode(
        self, mode: Mode, target: CommandTarget | None = None, position: Pos | None = None
    ) -> bool:
        if target is None:
            target = self.target()
        changed = mode is not self._cursor.mode
        self._cursor.mode = mode
        if position is None:
            self._cursor.update()
        else:
            with self._cursor.suspend_tracking():
                self._cursor.put(self._cursor.lines(), position)
        if changed:
            self._notify(mode)
        return self.can_continue(mode, target)

    def cursor_moved(self) -> None:
        """Outside Insert mode, keep the cursor on a character, never after the last
        one, and never inside one (an app or Qt's flag bug can put it there)."""
        if not self._cursor.enabled or self._cursor.busy or self._cursor.mode is Mode.INSERT:
            return
        cursor = self._editor.textCursor()
        if cursor.isNull():
            return
        if self._cursor.mode in VISUAL_MODES:
            self._visual_cursor_moved(cursor)
            return
        if cursor.hasSelection():
            if self.mouse_down:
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

    def switch_visual(self, command: Command) -> None:
        mode = Mode.VISUAL if command.name == "v" else Mode.VISUAL_LINE
        if mode is self._cursor.mode:
            self.leave_visual()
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
        if not self.mouse_down and self._cursor.matches_selection(cursor):
            self._cursor.update()
        elif cursor.hasSelection():
            self._adopt_selection(cursor)
        else:
            self._cursor.drop_visual()
            self._set_mode(Mode.NORMAL)
            self.cursor_moved()

    def leave_visual(self, command: Command | None = None) -> EditRange | None:
        lines = self._cursor.lines()
        anchor, end = self._cursor.selection(lines)
        linewise = self._cursor.mode is Mode.VISUAL_LINE
        r = visual_range(lines, anchor, end, linewise)
        start = visual_start(anchor, end, linewise)
        target = self.target(r if command else None)
        self._cursor.drop_visual()
        if not self._set_mode(Mode.NORMAL, target, end) or command is None:
            return None
        if changes_text(command, visual=True) and self._cursor.read_only():
            return None
        return EditRange(lines, r, start)

    def start_insert(self, command: Command) -> None:
        lines = self._cursor.lines()
        pos = self._cursor.pos(lines)
        open_line = command.name in ("o", "O")
        if self._enter_insert(self.target()):
            saved = pos if open_line else None
            session = self._start_session(saved, command.count or 1, open_line)
            session.start(lines, pos, command.name)

    def start_change(
        self, edit: EditRange, *, empty: bool, store: Callable[[EditRange], bool]
    ) -> None:
        lines, span, saved = edit
        if span.linewise and span.end.line > span.start.line:
            saved = Pos(saved.line + 1, saved.col)
        target = self.target(None if empty else span)
        if not self._enter_insert(target, None if empty else lambda: store(edit)):
            return
        session = self._start_session(saved, count=1, open_line=False)
        session.change(lines, span, empty)

    def _enter_insert(
        self, target: CommandTarget, prepare: Callable[[], bool] | None = None
    ) -> bool:
        if (
            self._set_mode(Mode.INSERT, target)
            and not self._cursor.read_only()
            and (prepare is None or prepare())
        ):
            return True
        if self._cursor.mode is Mode.INSERT:
            self._set_mode(Mode.NORMAL)
        return False

    def _start_session(self, saved: Pos | None, count: int, open_line: bool) -> InsertSession:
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

    def leave_insert(self) -> None:
        insert = self._insert
        if insert is not None and insert.document is self._editor.document():
            if insert.count > 1:
                insert.repeat()
            self._disconnect(insert)
            insert.finish()
        else:
            self.drop_insert()
        if not self._set_mode(Mode.NORMAL):
            return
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

    def drop_insert(self) -> None:
        """End a session without making it one undo step."""
        insert = self._insert
        if insert is None:
            return
        self._disconnect(insert)
        self._history.abandon_insert(self._editor.document(), insert.document, edited=insert.edited)
