from collections.abc import Sequence
from typing import NamedTuple, overload

from PySide6.QtGui import QTextCursor, QTextDocument
from PySide6.QtWidgets import QPlainTextEdit

from side_vim.core.motions import Range
from side_vim.text import Lines, Pos

KEEP_ANCHOR = QTextCursor.MoveMode.KeepAnchor


class _Blocks(Sequence[str]):
    """The texts of a document's blocks (vim's lines), read when asked."""

    def __init__(self, document: QTextDocument) -> None:
        self._document = document

    def __len__(self) -> int:
        return self._document.blockCount()

    @overload
    def __getitem__(self, index: int) -> str: ...
    @overload
    def __getitem__(self, index: slice) -> list[str]: ...
    def __getitem__(self, index: int | slice) -> str | list[str]:
        if isinstance(index, slice):
            return [self[i] for i in range(*index.indices(len(self)))]
        if not 0 <= index < len(self):
            raise IndexError(index)
        return self._document.findBlockByNumber(index).text()


class DocumentLines(Lines):
    def __init__(self, document: QTextDocument) -> None:
        super().__init__(_Blocks(document))
        self.document = document

    def to_qt(self, pos: Pos) -> int:
        """Like Lines.to_qt, but the document knows where each line starts."""
        start = self.document.findBlockByNumber(pos.line).position()
        return start + self.offset(pos)

    def from_qt(self, position: int) -> Pos:
        """Like Lines.from_qt, but the document finds the line."""
        block = self.document.findBlock(position)
        if not block.isValid():
            block = self.document.lastBlock()
        line = block.blockNumber()
        return Pos(line, self.col_at(line, position - block.position()))

    def bounds(self, line: int) -> tuple[int, int]:
        block = self.document.findBlockByNumber(line)
        return block.position(), block.position() + block.length() - 1

    def span(self, r: Range) -> tuple[int, int]:
        if not r.linewise:
            return self.to_qt(r.start), self.to_qt(r.end)
        document = self.document
        first = document.findBlockByNumber(r.start.line)
        last = document.findBlockByNumber(r.end.line)
        return first.position(), last.position() + last.length() - 1


class EditRange(NamedTuple):
    lines: DocumentLines
    span: Range
    start: Pos


class CommandTarget:
    def __init__(self, editor: QPlainTextEdit, r: Range | None = None) -> None:
        self.document = editor.document()
        if r is None:
            first = last = editor.textCursor().block()
        else:
            first = self.document.findBlockByNumber(r.start.line)
            last = self.document.findBlockByNumber(r.end.line)
        self._lines = QTextCursor(first)
        self._lines.setPosition(last.position() + last.length() - 1, KEEP_ANCHOR)
        self._before = self._state()

    def _state(self) -> tuple[int, int, int, int, int, str]:
        cursor = self._lines
        return (
            self.document.characterCount(),
            cursor.anchor(),
            cursor.position(),
            cursor.blockNumber(),
            cursor.block().revision(),
            cursor.selectedText(),
        )

    def unchanged(self, editor: QPlainTextEdit) -> bool:
        return editor.document() is self.document and self._state() == self._before
