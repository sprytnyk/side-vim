from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from PySide6.QtCore import QMetaObject, QObject, Qt, Slot
from PySide6.QtGui import QTextCursor, QTextDocument

from side_vim.text import Pos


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
        self._no_lines = document.isEmpty()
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

    def _check(self, document: QTextDocument) -> None:
        current = _stack(document)
        if self._synced != current:
            self.clear()
            self._no_lines = document.isEmpty()
            self._synced = current

    def has_no_lines(self, document: QTextDocument) -> bool:
        self._check(document)
        return self._no_lines

    def _sync(self, document: QTextDocument) -> None:
        self._synced = _stack(document)
        if self._connection is None and (self.done or self.undone):
            self._connection = document.contentsChange.connect(
                self._invalidate, Qt.ConnectionType.SingleShotConnection
            )

    def _record(self, step: UndoStep) -> None:
        self.done.append(step)
        self.undone.clear()

    def finish_insert(
        self, document: QTextDocument, step: UndoStep, *, edited: bool, changed: bool | None
    ) -> None:
        if changed is None:
            self.clear()
        elif changed:
            self._record(step)
        elif edited and step.no_lines:
            self._record(UndoStep(step.cursor, True, in_qt=False))
        if edited:
            self._no_lines = False
        self._sync(document)

    def abandon_insert(
        self, document: QTextDocument, original: QTextDocument, *, edited: bool
    ) -> None:
        self.clear()
        if document is not original:
            self._no_lines = document.isEmpty()
        elif edited:
            self._no_lines = False
        self._sync(document)

    @contextmanager
    def change(
        self, document: QTextDocument, saved: Pos, *, deletes_all_lines: bool = False
    ) -> Iterator[QTextCursor]:
        no_lines = self.has_no_lines(document)
        steps = document.availableUndoSteps()
        edit = QTextCursor(document)
        edit.beginEditBlock()
        try:
            yield edit
        finally:
            edit.endEditBlock()
        in_qt = document.availableUndoSteps() > steps
        if in_qt or deletes_all_lines:
            self._record(UndoStep(saved, no_lines, in_qt=in_qt))
            self._no_lines = deletes_all_lines
        self._sync(document)

    def apply(
        self, document: QTextDocument, count: int, *, redo: bool
    ) -> tuple[Pos | None, list[tuple[int, int]]]:
        self._check(document)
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
                target.append(UndoStep(saved, self._no_lines, in_qt=False))
                self._no_lines = step.no_lines
                continue
            if not available():
                break
            step = source.pop() if source else None
            saved = step.cursor if step else None
            target.append(UndoStep(saved, self._no_lines))
            changed.clear()
            document.contentsChange.connect(on_change)
            try:
                apply_step()
            finally:
                document.contentsChange.disconnect(on_change)
            self._no_lines = step.no_lines if step else document.isEmpty()
        self._sync(document)
        return saved, changed
