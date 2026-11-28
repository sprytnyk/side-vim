"""The reusable command line and its application-supplied commands."""

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QFocusEvent, QInputMethodEvent, QKeySequence, QShortcut, QValidator
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from side_vim import CommandLine, VimMode, char_class, split_clusters, utf16_len


@pytest.fixture
def prompt(qapp):
    window = QWidget()
    layout = QVBoxLayout(window)
    origin = QLineEdit()
    line = CommandLine()
    layout.addWidget(origin)
    layout.addWidget(line)
    window.show()
    window.activateWindow()
    origin.setFocus()
    qapp.processEvents()
    yield line, origin
    window.close()
    window.deleteLater()


def test_registered_commands_and_arguments(prompt):
    line, origin = prompt
    calls = []
    line.register("w", calls.append)
    line.open(origin)
    QTest.keyClicks(line.field, "w  path with spaces")
    QTest.keyClick(line.field, Qt.Key.Key_Return)
    assert calls == ["path with spaces"]
    assert line.isHidden()
    assert origin.hasFocus()


def test_unknown_empty_and_cancel(prompt):
    line, origin = prompt
    unknown = []
    line.unknown_command.connect(unknown.append)
    line.open(origin)
    QTest.keyClicks(line.field, "missing arg")
    QTest.keyClick(line.field, Qt.Key.Key_Return)
    assert unknown == ["missing arg"]
    line.open(origin)
    QTest.keyClick(line.field, Qt.Key.Key_Return)
    line.open(origin)
    QTest.keyClicks(line.field, "not executed")
    QTest.keyClick(line.field, Qt.Key.Key_Escape)
    assert unknown == ["missing arg"]
    assert origin.hasFocus()


def test_register_replaces_and_unregister_removes(prompt):
    line, origin = prompt
    calls = []
    line.register("q", lambda args: calls.append("old"))
    line.register("q", lambda args: calls.append("new"))
    line.open(origin)
    QTest.keyClicks(line.field, "q")
    QTest.keyClick(line.field, Qt.Key.Key_Return)
    assert calls == ["new"]
    line.unregister("q")
    with pytest.raises(KeyError):
        line.unregister("q")
    with pytest.raises(ValueError):
        line.register("not a command", calls.append)


def test_colon_opens_registered_command_from_editor(qapp):
    window = QWidget()
    layout = QVBoxLayout(window)
    editor = QPlainTextEdit()
    line = CommandLine()
    layout.addWidget(editor)
    layout.addWidget(line)
    vim = VimMode(editor)
    vim.command_hook = lambda: line.open(editor)
    calls = []
    line.register("w", calls.append)
    window.show()
    window.activateWindow()
    editor.setFocus()
    qapp.processEvents()
    QTest.keyClicks(editor, ":")
    assert line.field.hasFocus()
    QTest.keyClicks(line.field, "w")
    QTest.keyClick(line.field, Qt.Key.Key_Return)
    assert calls == [""]
    assert editor.hasFocus()
    window.close()
    window.deleteLater()


def test_public_text_helpers():
    assert split_clusters("a\u0301b") == ("a\u0301", "b")
    assert utf16_len("😀") == 2
    assert char_class("a") == char_class("b")


@pytest.mark.parametrize(
    ("reason", "hidden"),
    [
        (Qt.FocusReason.ActiveWindowFocusReason, False),
        (Qt.FocusReason.PopupFocusReason, False),
        (Qt.FocusReason.MenuBarFocusReason, False),
        (Qt.FocusReason.MouseFocusReason, True),
    ],
)
def test_focus_loss_preserves_commands_only_for_temporary_changes(prompt, reason, hidden):
    line, origin = prompt
    line.open(origin)
    line.field.setText("w")
    QApplication.sendEvent(line.field, QFocusEvent(QEvent.Type.FocusOut, reason))
    assert line.isHidden() is hidden
    assert line.field.text() == "w"


def test_escape_closes_before_window_shortcut(prompt):
    line, origin = prompt
    called = []
    shortcut = QShortcut(QKeySequence("Esc"), line.window())
    shortcut.activated.connect(lambda: called.append(True))
    line.open(origin)
    QTest.keyClick(line.field, Qt.Key.Key_Escape)
    assert line.isHidden()
    assert origin.hasFocus()
    assert not called


@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Escape])
def test_closing_returns_focus_without_visiting_another_widget(qapp, key):
    window = QWidget()
    layout = QVBoxLayout(window)
    origin = QPlainTextEdit()
    line = CommandLine()
    other = QPlainTextEdit()
    for widget in (origin, line, other):
        layout.addWidget(widget)
    window.show()
    window.activateWindow()
    origin.setFocus()
    qapp.processEvents()
    line.open(origin)
    assert line.field.hasFocus()
    focused = []

    def focus_changed(_old, new):
        focused.append(new)

    qapp.focusChanged.connect(focus_changed)
    try:
        QTest.keyClick(line.field, key)
        assert focused == [origin]
        assert line.isHidden()
    finally:
        qapp.focusChanged.disconnect(focus_changed)
        window.close()
        window.deleteLater()


def test_input_method_hands_rest_to_command_line(qapp):
    window = QWidget()
    layout = QVBoxLayout(window)
    editor = QPlainTextEdit("one two")
    line = CommandLine()
    layout.addWidget(editor)
    layout.addWidget(line)
    vim = VimMode(editor)
    vim.command_hook = lambda: line.open(editor)
    window.show()
    window.activateWindow()
    editor.setFocus()
    qapp.processEvents()
    event = QInputMethodEvent()
    event.setCommitString(":x")
    QApplication.sendEvent(editor, event)
    assert line.field.text() == "x"
    assert editor.toPlainText() == "one two"
    assert line.field.hasFocus()
    window.close()
    window.deleteLater()


def test_input_method_edit_keeps_remaining_keys_in_original_editor(qapp):
    window = QWidget()
    layout = QVBoxLayout(window)
    source = QPlainTextEdit("abc")
    destination = QPlainTextEdit("XYZ")
    layout.addWidget(source)
    layout.addWidget(destination)
    source_vim = VimMode(source)
    destination_vim = VimMode(destination)
    source.textChanged.connect(destination.setFocus)
    window.show()
    window.activateWindow()
    source.setFocus()
    qapp.processEvents()
    event = QInputMethodEvent()
    event.setCommitString("xx")
    QApplication.sendEvent(source, event)
    assert destination.hasFocus()
    assert source.toPlainText() == "c"
    assert destination.toPlainText() == "XYZ"
    assert source_vim.enabled and destination_vim.enabled
    window.close()
    window.deleteLater()


def test_pending_signal_focus_change_does_not_forward_input(qapp):
    window = QWidget()
    layout = QVBoxLayout(window)
    source = QPlainTextEdit("abc")
    destination = QPlainTextEdit("XYZ")
    layout.addWidget(source)
    layout.addWidget(destination)
    vim = VimMode(source)
    other_vim = VimMode(destination)
    vim.pending_changed.connect(lambda text: destination.setFocus() if not text else None)
    window.show()
    window.activateWindow()
    source.setFocus()
    qapp.processEvents()
    event = QInputMethodEvent()
    event.setCommitString("2:x")
    QApplication.sendEvent(source, event)
    assert destination.hasFocus()
    assert source.toPlainText() == "bc"
    assert destination.toPlainText() == "XYZ"
    assert other_vim.enabled
    window.close()
    window.deleteLater()


def test_return_fixes_up_validator_input(prompt):
    line, origin = prompt

    class Validator(QValidator):
        def validate(self, text, position):
            state = self.State.Acceptable if text == "w" else self.State.Intermediate
            return state, text, position

        def fixup(self, text):
            return text.lower()

    validator = Validator(line.field)
    line.field.setValidator(validator)
    calls = []
    line.register("w", calls.append)
    line.open(origin)
    QTest.keyClicks(line.field, "W")
    QTest.keyClick(line.field, Qt.Key.Key_Return)
    assert calls == [""]
    assert line.isHidden()


@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Enter])
def test_return_does_not_activate_dialog_default_button(qapp, key):
    dialog = QDialog()
    layout = QVBoxLayout(dialog)
    origin = QPlainTextEdit()
    line = CommandLine()
    button = QPushButton("Apply")
    button.setDefault(True)
    for widget in (origin, line, button):
        layout.addWidget(widget)
    commands = []
    clicks = []
    line.register("w", commands.append)
    button.clicked.connect(lambda: clicks.append(True))
    dialog.show()
    dialog.activateWindow()
    origin.setFocus()
    qapp.processEvents()
    line.open(origin)
    QTest.keyClicks(line.field, "w")
    QTest.keyClick(line.field, key)
    assert commands == [""]
    assert clicks == []
    assert origin.hasFocus()
    dialog.close()
    dialog.deleteLater()
