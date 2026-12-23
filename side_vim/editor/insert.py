from PySide6.QtGui import QTextCursor, QTextDocument

from side_vim.core.motions import BLANKS, Range
from side_vim.editor.cursor import Cursor
from side_vim.editor.document import KEEP_ANCHOR, DocumentLines
from side_vim.editor.editing import can_repeat
from side_vim.editor.undo import UndoHistory, UndoStep
from side_vim.text import PARAGRAPH_SEPARATOR, Pos, utf16_len


class InsertSession:
    """An insert session, from `i` (or `o`, `cw`, ...) to Esc."""

    def __init__(
        self, cursor: Cursor, history: UndoHistory, saved: Pos | None, count: int, open_line: bool
    ) -> None:
        self._cursor = cursor
        self._history = history
        self._editor = cursor.editor
        document = self._editor.document()
        self.document = document
        history.check(document)
        self.count = count  # how many times the typed text goes in, like `3ix<Esc>`
        self.open_line = open_line  # o and O open a new line for every repeat
        self.size = document.characterCount()
        self.origin = document.toRawText() if document.isUndoAvailable() else None
        self.saved = saved  # where `u` puts the cursor back; None: where typing starts
        self.start_pos = 0  # the Qt position where typing started
        self.before = b""  # the document as UTF-16 then
        self.undo_steps = 0
        self._merged_with_previous = False
        self.redo_became_available = False
        self.no_lines = history.no_lines
        self.edited = False  # the text changed during the session, even if back as it was

    def start(self, lines: DocumentLines, pos: Pos, name: str) -> None:
        text = lines[pos.line]
        cursor = self._editor.textCursor()
        cursor.clearSelection()
        if self.open_line:
            at = lines.to_qt(Pos(pos.line, len(text) if name == "o" else 0))
            # in an edit block, so Qt can't add it to the undo step before
            edit = QTextCursor(self.document)
            edit.beginEditBlock()
            edit.setPosition(at)
            edit.insertText("\n")
            edit.endEditBlock()
            cursor.setPosition(at + 1 if name == "o" else at)
        else:
            if name == "i":
                col = pos.col
            elif name == "a":
                col = min(pos.col + 1, len(text))
            elif name == "I":
                # the first non-blank, or the line end if it's all blanks
                col = next((i for i, ch in enumerate(text) if ch not in BLANKS), len(text))
            else:
                col = len(text)
            cursor.setPosition(lines.to_qt(Pos(pos.line, col)))
        self._typing_starts(cursor)

    def change(self, lines: DocumentLines, r: Range, empty: bool) -> None:
        begin, end = lines.span(r)
        if not empty and end > begin:
            edit = QTextCursor(self.document)
            edit.beginEditBlock()
            edit.setPosition(begin)
            edit.setPosition(end, KEEP_ANCHOR)
            edit.removeSelectedText()
            edit.endEditBlock()
        cursor = self._editor.textCursor()
        cursor.setPosition(begin)
        self._typing_starts(cursor)

    def _typing_starts(self, cursor: QTextCursor) -> None:
        self._editor.setTextCursor(cursor)
        if self.count > 1:
            self.start_pos = cursor.position()
            self.before = self._utf16()

    def on_change(self, position: int) -> None:
        if self.undo_steps == 0:
            # no new undo step for this change: Qt added it to the one before
            self._merged_with_previous = True
        self.edited = True
        if self.saved is None:
            # the session's own document: the editor may show another one by now, or be
            # half gone, as when the app quits in Insert mode
            self.saved = DocumentLines(self.document).from_qt(position)

    def finish(self) -> None:
        history = self._history
        document = self.document
        one_step = self.undo_steps == 1 and not self._merged_with_previous
        if self.redo_became_available or not document.isUndoRedoEnabled():
            changed = None
        elif not self.edited:
            changed = False
        elif one_step and document.characterCount() != self.size:
            changed = True
        else:
            changed = self._regroup()
        if changed is None:
            history.clear()
        elif changed:
            history.record(UndoStep(self.saved, self.no_lines))
        elif self.edited and self.no_lines:
            # typed and deleted again: Qt has no step, but vim's goes back to no lines
            history.record(UndoStep(self.saved, True, in_qt=False))
        if self.edited:
            history.no_lines = False
        history.sync(document)

    def _regroup(self) -> bool | None:
        document = self.document
        final = document.toRawText()
        modified = document.isModified()
        position = self._editor.textCursor().position()
        try:
            with self._cursor.suspend_tracking():
                return self._combine_steps(final)
        finally:
            # The app may have saved during Insert mode. Regrouping undo steps
            # leaves the text as it was, so it must keep that saved state too.
            document.setModified(modified)
            cursor = self._editor.textCursor()
            cursor.setPosition(min(position, document.characterCount() - 1))
            self._editor.setTextCursor(cursor)

    def _combine_steps(self, final: str) -> bool | None:
        document = self.document
        steps = self.undo_steps
        if self._merged_with_previous:
            steps += 1
        undone = 0
        while undone < steps and document.isUndoAvailable():
            document.undo()
            undone += 1
        now = document.toRawText()
        origin = now if self.origin is None else self.origin
        restored = now == origin and document.characterCount() == self.size
        if undone != steps or (not restored and not self._merged_with_previous):
            for _ in range(undone):
                document.redo()
            return None
        if now != origin:
            # the step before took the session's first change: make it again alone
            _replace(document, now, origin)
        if final == origin:
            document.clearUndoRedoStacks(QTextDocument.Stacks.RedoStack)
            return False
        _replace(document, origin, final)
        return True

    def repeat(self) -> None:
        """Type the text again, count - 1 more times, like vim's `3ix<Esc>`."""
        cursor = self._editor.textCursor()
        typed = self._typed(cursor.position())
        if typed is None or not (typed or self.open_line):
            return
        chunk = "\n" + typed if self.open_line else typed
        if not can_repeat(chunk, self.count):
            return
        cursor.clearSelection()
        cursor.insertText(chunk * (self.count - 1))
        self._editor.setTextCursor(cursor)

    def _typed(self, position: int) -> str | None:
        """The text typed in this session, or None if more happened than typing at one
        spot: the cursor moved away, or text before the start changed. Vim drops the
        repeat then too."""
        after = self._utf16()
        start = self.start_pos * 2
        grown = len(after) - len(self.before)
        if grown < 0 or position * 2 != start + grown:
            return None
        if after[:start] != self.before[:start] or after[start + grown :] != self.before[start:]:
            return None
        return after[start : start + grown].decode("utf-16-le").replace(PARAGRAPH_SEPARATOR, "\n")

    def _utf16(self) -> bytes:
        return self.document.toRawText().encode("utf-16-le", "surrogatepass")


def _replace(document: QTextDocument, old: str, new: str) -> None:
    """Turn the document's text from old into new with one edit block, changing only
    the part between what they share at the start and at the end."""
    head = _shared_head(old, new)
    tail = _shared_head(old[head:][::-1], new[head:][::-1])
    edit = QTextCursor(document)
    edit.beginEditBlock()
    edit.setPosition(utf16_len(old[:head]))
    edit.setPosition(utf16_len(old[: len(old) - tail]), KEEP_ANCHOR)
    edit.removeSelectedText()
    text = new[head : len(new) - tail]
    if text:
        edit.insertText(text.replace(PARAGRAPH_SEPARATOR, "\n"))
    edit.endEditBlock()


def _shared_head(a: str, b: str) -> int:
    """How many code points a and b share at the start."""
    low, high = 0, min(len(a), len(b))
    while low < high:
        mid = (low + high + 1) // 2
        if a[:mid] == b[:mid]:
            low = mid
        else:
            high = mid - 1
    return low
