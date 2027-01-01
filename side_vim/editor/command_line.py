"""A command line that an application can place and give its own commands."""

from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtGui import QFocusEvent, QKeyEvent
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QWidget
from shiboken6 import isValid

from side_vim.editor.focus import KEEPS_KEYS


class CommandLine(QWidget):
    """Read commands and pass them to callbacks registered by the application.

    Call open(origin) from an editor's command_hook or a key binding in another
    pane. Callbacks receive the text after the command name without surrounding
    whitespace. Unknown commands emit unknown_command with the full entered text.
    """

    unknown_command = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._commands: dict[str, Callable[[str], None]] = {}
        self._origin: QWidget | None = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(QLabel(":"))
        self.field = QLineEdit()
        layout.addWidget(self.field)
        self.field.installEventFilter(self)
        self.field.returnPressed.connect(self._submit)
        self.hide()

    def register(self, name: str, callback: Callable[[str], None]) -> None:
        """Register a command name and replace any earlier callback for it."""
        if not name or any(char.isspace() for char in name):
            raise ValueError("A command name must be one nonempty word")
        self._commands[name] = callback

    def unregister(self, name: str) -> None:
        """Remove a registered name. Raise KeyError if it is not registered."""
        del self._commands[name]

    def open(self, origin: QWidget) -> None:
        """Start an empty command and return focus to origin when finished."""
        self._origin = origin
        self.field.clear()
        self.show()
        self.field.setFocus()

    def cancel(self) -> None:
        """Close without executing a command and return focus to its origin."""
        origin, self._origin = self._origin, None
        if origin is not None and isValid(origin):
            origin.setFocus()
        self.hide()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if watched is not self.field:
            return super().eventFilter(watched, event)
        kind = event.type()
        if kind == QEvent.Type.ShortcutOverride:
            assert isinstance(event, QKeyEvent)
            if event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Return, Qt.Key.Key_Enter):
                event.accept()
                return True
        elif kind == QEvent.Type.KeyPress:
            assert isinstance(event, QKeyEvent)
            if event.key() == Qt.Key.Key_Escape:
                self.cancel()
                return True
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.field.keyPressEvent(event)
                event.accept()
                return True
        elif kind == QEvent.Type.FocusOut and self.isVisible():
            assert isinstance(event, QFocusEvent)
            if event.reason() not in KEEPS_KEYS:
                self._origin = None
                self.hide()
        return super().eventFilter(watched, event)

    def _submit(self) -> None:
        command = self.field.text().strip()
        self.cancel()
        if not command:
            return
        parts = command.split(maxsplit=1)
        callback = self._commands.get(parts[0])
        if callback is None:
            self.unknown_command.emit(command)
        else:
            callback(parts[1] if len(parts) > 1 else "")
