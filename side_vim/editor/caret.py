"""vim's block cursor in Visual mode.

The selection is the editor's own, so the app's copy (Ctrl+C) copies what `y` yanks.
But Qt draws its cursor at one end of its selection, and in vim the character under
the cursor is part of the selection, so the two don't line up. In Visual mode the
editor's cursor is hidden and this widget draws vim's one on top of the text. It
blinks like the editor's cursor, and only while the editor has focus.
"""

from math import ceil

from PySide6.QtCore import QPointF, QRect, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QPainter, QPaintEvent, QPalette, QTextCursor, QTextLine
from PySide6.QtWidgets import QPlainTextEdit, QWidget

from side_vim.text import simple_ascii, split_clusters, utf16_len


class Caret(QWidget):
    def __init__(self, editor: QPlainTextEdit) -> None:
        super().__init__(editor.viewport())
        self._editor = editor
        self._position: int | None = None
        self._text = ""
        self._ascent = 0.0
        self._on = True  # the half of the blink it's drawn in
        self._blink = QTimer(self)
        self._blink.timeout.connect(self._toggle)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.hide()
        editor.updateRequest.connect(self._on_update_request)

    def detach(self) -> None:
        self._editor.updateRequest.disconnect(self._on_update_request)
        self.deleteLater()

    @property
    def position(self) -> int | None:
        """The Qt position of the character it's on, or None when hidden."""
        return self._position

    def show_at(self, position: int | None) -> None:
        """Draw the cursor on the character at this Qt position; None hides it."""
        if position != self._position:
            self._position = position
            self.restart_blink()
        self.place()

    def restart_blink(self) -> None:
        """Drawn from now on for half a blink, like the editor's cursor after a move.
        Call it when the editor gets or loses focus."""
        self._on = True
        flash = QGuiApplication.styleHints().cursorFlashTime()
        if self._position is not None and flash > 0 and self._editor.hasFocus():
            self._blink.start(flash // 2)
        else:
            self._blink.stop()
        self.update()

    def _toggle(self) -> None:
        self._on = not self._on
        self.update()

    def place(self) -> None:
        """Put the widget over its character again, after a scroll or a change."""
        position = self._position
        document = self._editor.document()
        if position is None or position >= document.characterCount():
            self.hide()
            return
        cursor = QTextCursor(document)
        cursor.setPosition(position)
        block = cursor.block()
        offset = position - block.position()
        line = block.layout().lineForTextPosition(offset)
        if not line.isValid():
            self.hide()
            return
        self._text = char_at(block.text(), offset)
        self._ascent = line.ascent()
        rect = self._editor.cursorRect(cursor)
        width = _width(self._editor, line, offset, self._text)
        geometry = QRect(rect.left(), rect.top(), width, ceil(line.height()))
        if self.geometry() != geometry:
            self.setGeometry(geometry)
        self.update()
        self.show()
        self.raise_()

    def _on_update_request(self, _rect: QRect, _dy: int) -> None:
        if self._position is not None:
            self.place()

    def paintEvent(self, event: QPaintEvent) -> None:
        if not (self._on and self._editor.hasFocus()):
            return
        palette = self._editor.palette()
        painter = QPainter(self)
        painter.fillRect(self.rect(), palette.color(QPalette.ColorRole.Text))
        if self._text.strip():
            painter.setPen(palette.color(QPalette.ColorRole.Base))
            painter.setFont(self._editor.font())
            painter.drawText(QPointF(0, self._ascent), self._text)
        painter.end()


def char_at(text: str, offset: int) -> str:
    """The character starting at a UTF-16 offset in a block's text, or "" at its end."""
    if simple_ascii(text):
        offset = max(offset, 0)
        return text[offset : offset + 1]
    end = 0
    for cluster in split_clusters(text):
        end += utf16_len(cluster)
        if end > offset:
            return cluster
    return ""


def char_width(editor: QPlainTextEdit, position: int) -> int:
    """The width of the character at a Qt position, as the editor draws it. At the end
    of a line, the width of an "x"."""
    cursor = QTextCursor(editor.document())
    cursor.setPosition(position)
    block = cursor.block()
    offset = position - block.position()
    cluster = char_at(block.text(), offset)
    line = block.layout().lineForTextPosition(offset)
    return _width(editor, line, offset, cluster)


def _width(editor: QPlainTextEdit, line: QTextLine, offset: int, cluster: str) -> int:
    if not cluster:
        return max(editor.fontMetrics().horizontalAdvance("x"), 1)
    end = offset + utf16_len(cluster)
    if line.isValid() and end <= line.textStart() + line.textLength():
        width = line.cursorToX(end)[0] - line.cursorToX(offset)[0]
        if width >= 1:
            return ceil(width)
    metrics = editor.fontMetrics()
    return max(metrics.horizontalAdvance(cluster), metrics.horizontalAdvance("x"), 1)
