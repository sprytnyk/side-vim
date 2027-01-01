from collections.abc import Iterator, Sequence
from contextlib import contextmanager

from PySide6.QtGui import QTextCursor

from side_vim.editor.cursor import Cursor
from side_vim.editor.document import KEEP_ANCHOR, DocumentLines, EditRange
from side_vim.editor.undo import UndoHistory
from side_vim.text import Pos


class DocumentRepository:
    def __init__(self, cursor: Cursor, history: UndoHistory) -> None:
        self._cursor = cursor
        self._editor = cursor.editor
        self._history = history

    @contextmanager
    def _change(self, saved: Pos, *, deletes_all_lines: bool = False) -> Iterator[QTextCursor]:
        with (
            self._cursor.suspend_tracking(),
            self._history.change(
                self._editor.document(), saved, deletes_all_lines=deletes_all_lines
            ) as edit,
        ):
            yield edit

    def has_no_lines(self, lines: DocumentLines) -> bool:
        return self._history.has_no_lines(lines.document) and len(lines) == 1 and not lines[0]

    def undo(self, count: int, *, redo: bool) -> tuple[Pos | None, list[tuple[int, int]]]:
        with self._cursor.suspend_tracking():
            return self._history.apply(self._editor.document(), count, redo=redo)

    def replace(self, saved: Pos, begin: int, end: int, text: str) -> None:
        self.replace_many(saved, [(begin, end, text)])

    def replace_many(self, saved: Pos, changes: Sequence[tuple[int, int, str]]) -> None:
        with self._change(saved) as edit:
            for begin, end, text in reversed(changes):
                edit.setPosition(begin)
                if begin != end:
                    edit.setPosition(end, KEEP_ANCHOR)
                edit.insertText(text)

    def delete(self, target: EditRange) -> None:
        lines, r, start = target
        begin, end = lines.span(r)
        if r.linewise:
            if r.end.line < len(lines) - 1:
                end += 1
            else:
                begin = max(begin - 1, 0)
        every_line = r.linewise and r.start.line == 0 and r.end.line == len(lines) - 1
        with self._change(start, deletes_all_lines=every_line) as edit:
            edit.setPosition(begin)
            edit.setPosition(end, KEEP_ANCHOR)
            edit.removeSelectedText()

    def join(self, pos: Pos, parts: list[tuple[int, str]]) -> int:
        document = self._editor.document()
        last_break = document.findBlockByNumber(pos.line + len(parts)).position() - 1
        removed = sum(1 + blanks - len(space) for blanks, space in parts[:-1])
        with self._change(pos) as edit:
            for i in range(len(parts), 0, -1):
                blanks, space = parts[i - 1]
                block = document.findBlockByNumber(pos.line + i)
                edit.setPosition(block.position() - 1)
                edit.setPosition(block.position() + blanks, KEEP_ANCHOR)
                edit.removeSelectedText()
                if space:
                    edit.insertText(space)
        return last_break - removed
