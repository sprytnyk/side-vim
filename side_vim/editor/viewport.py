from PySide6.QtWidgets import QPlainTextEdit


class Viewport:
    def __init__(self, editor: QPlainTextEdit) -> None:
        self._editor = editor

    def view(self) -> tuple[int, int, int]:
        """The first line on the screen, how many lines fit on it, and the highest
        first line the editor scrolls to (the last line at the bottom)."""
        first, _, height = self.visible()
        rows = self._editor.verticalScrollBar().maximum()
        document = self._editor.document()
        block = document.findBlockByLineNumber(rows)
        if not block.isValid():
            block = document.lastBlock()
        return first, height, block.blockNumber()

    def visible(self) -> tuple[int, int, int]:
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
            next_block = block.next()
            if not next_block.isValid():
                row = geometry.height() / max(block.lineCount(), 1)
                if row > 0:
                    count += max(int((bottom - geometry.bottom()) // row), 0)
            block = next_block
        return first, last, max(count, 1)

    def scroll_to(self, line: int) -> None:
        """Scroll so that a line is the first on the screen, as far as the editor goes."""
        block = self._editor.document().findBlockByNumber(line)
        self._editor.verticalScrollBar().setValue(block.firstLineNumber())
