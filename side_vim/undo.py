from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from PySide6.QtCore import QMetaObject, QObject, Qt, Slot
from PySide6.QtGui import QTextCursor, QTextDocument

from side_vim.motions import Pos


@dataclass
class UndoStep:
    """Extra information Vim needs to undo or redo an edit.

    The cursor is None if its position is unknown. Vim uses no_lines to
    distinguish an empty buffer from one empty line. Deleting that line
    with `dd` leaves the Qt text unchanged, so the step has in_qt=False.
    """

    cursor: Pos | None
    no_lines: bool
    in_qt: bool = True


type _Stack = tuple[QTextDocument, int, int, int, int]


def _stack(document: QTextDocument) -> _Stack:
    return (
        document,
        document.availableUndoSteps(),
        document.availableRedoSteps(),
        document.characterCount(),
        document.firstBlock().revision(),
    )


class UndoHistory(QObject):
    def __init__(self, parent: QObject, document: QTextDocument) -> None:
        super().__init__(parent)
        self.done: list[UndoStep] = []
        self.undone: list[UndoStep] = []
        self.no_lines = document.isEmpty()
        self._synced: _Stack | None = _stack(document)
        self._connection: QMetaObject.Connection | None = None

    @Slot()
    def _invalidate(self) -> None:
        self._synced = None
        self._connection = None

    def clear(self) -> None:
        if self._connection is not None:
            QObject.disconnect(self._connection)
        self._invalidate()
        self.done.clear()
        self.undone.clear()

    def check(self, document: QTextDocument) -> None:
        current = _stack(document)
        if self._synced != current:
            self.clear()
            self.no_lines = document.isEmpty()
            self._synced = current

    def sync(self, document: QTextDocument) -> None:
        self._synced = _stack(document)
        if self._connection is None and (self.done or self.undone):
            self._connection = document.contentsChange.connect(
                self._invalidate, Qt.ConnectionType.SingleShotConnection
            )

    def record(self, step: UndoStep) -> None:
        self.done.append(step)
        self.undone.clear()

    @contextmanager
    def change(self, document: QTextDocument, saved: Pos) -> Iterator[QTextCursor]:
        self.check(document)
        steps = document.availableUndoSteps()
        edit = QTextCursor(document)
        edit.beginEditBlock()
        try:
            yield edit
        finally:
            edit.endEditBlock()
        if document.availableUndoSteps() > steps:
            self.record(UndoStep(saved, self.no_lines))
            self.no_lines = False
        self.sync(document)

    def apply(
        self, document: QTextDocument, count: int, *, redo: bool
    ) -> tuple[Pos | None, list[tuple[int, int]]]:
        self.check(document)
        if redo:
            source, target = self.undone, self.done
            available, apply_step = document.isRedoAvailable, document.redo
        else:
            source, target = self.done, self.undone
            available, apply_step = document.isUndoAvailable, document.undo
        changed: list[tuple[int, int]] = []
        saved: Pos | None = None

        def on_change(position: int, removed: int, added: int) -> None:
            changed.append((position, position + added))

        for _ in range(count):
            if source and not source[-1].in_qt:
                step = source.pop()
                saved = step.cursor
                target.append(UndoStep(saved, self.no_lines, in_qt=False))
                self.no_lines = step.no_lines
                continue
            if not available():
                break
            step = source.pop() if source else None
            saved = step.cursor if step else None
            target.append(UndoStep(saved, self.no_lines))
            changed.clear()
            document.contentsChange.connect(on_change)
            try:
                apply_step()
            finally:
                document.contentsChange.disconnect(on_change)
            self.no_lines = step.no_lines if step else document.isEmpty()
        self.sync(document)
        return saved, changed
