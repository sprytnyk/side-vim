from PySide6.QtCore import QSignalBlocker
from PySide6.QtGui import QClipboard, QGuiApplication

from side_vim.core.edits import Register

LINEWISE_PROPERTY = "side_vim_linewise"


class RegisterStore:
    def __init__(self) -> None:
        self._value = Register()

    def write(self, value: Register, *, clipboard: bool = False) -> None:
        self._value = value
        if not clipboard:
            return
        system = QGuiApplication.clipboard()
        with QSignalBlocker(system):
            system.setText(value.text)
            data = system.mimeData()
            if data is not None:
                data.setProperty(LINEWISE_PROPERTY, value.linewise)
        system.dataChanged.emit()
        system.changed.emit(QClipboard.Mode.Clipboard)

    def read(self, *, clipboard: bool = False) -> Register:
        if not clipboard:
            return self._value
        data = QGuiApplication.clipboard().mimeData()
        if data is None:
            return Register()
        text = data.text().replace("\r\n", "\n")
        linewise = data.property(LINEWISE_PROPERTY)
        if linewise is None:
            linewise = text.endswith("\n")
        return Register(text, linewise)
