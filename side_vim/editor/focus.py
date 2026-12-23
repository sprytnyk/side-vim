"""Focus changes that leave a Vim interaction in progress."""

from PySide6.QtCore import Qt

KEEPS_KEYS = frozenset(
    {
        Qt.FocusReason.ActiveWindowFocusReason,
        Qt.FocusReason.PopupFocusReason,
        Qt.FocusReason.MenuBarFocusReason,
    }
)
