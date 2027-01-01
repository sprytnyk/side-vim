"""Operators, paste, join, undo and the register, on a real QPlainTextEdit.

Expected results marked "vim" were checked against vim 9.1 (`vim -u NONE`, with
'nojoinspaces'). In keys, | only splits commands: vim's `:normal` makes one undo step of
everything it runs, so the vim check ran each part on its own.
"""

import pytest
import shiboken6
from PySide6.QtCore import QSignalBlocker
from PySide6.QtGui import QGuiApplication, QKeySequence, QTextCursor, QTextDocument
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPlainTextDocumentLayout, QPlainTextEdit
from qtkeys import cursor_of, put_cursor, send, start_vim, text_of

from side_vim import Mode, Register, RegisterStore, VimMode
from side_vim.motions import Pos

SMILE = "\U0001f600"
FAMILY = "\U0001f468\u200d\U0001f469\u200d\U0001f467"
UA = "\U0001f1fa\U0001f1e6"
E_ACUTE = "e\u0301"


@pytest.mark.parametrize(
    ("text", "line", "col", "keys", "expected", "cursor"),
    [
        ("abc\ndef", 0, 1, "ixy<BS><Esc>|u", "abc\ndef", [0, 1]),
    ],
)
def test_vim(
    editor: QPlainTextEdit,
    text: str,
    line: int,
    col: int,
    keys: str,
    expected: str,
    cursor: tuple[int, int],
) -> None:
    vim = start_vim(editor, text, line, col)
    send(editor, keys.replace("|", ""))
    assert text_of(editor) == expected
    assert cursor_of(editor) == Pos(*cursor)
    assert vim.mode is Mode.NORMAL


# Edits take whole characters. Vim splits family emoji and flags into parts.
@pytest.mark.parametrize(
    ("text", "line", "col", "keys", "expected", "cursor"),
    [
        (f"a{FAMILY}b", 0, 1, "x", "ab", (0, 1)),
        (f"a{FAMILY}b", 0, 1, "2x", "a", (0, 0)),
        (f"{UA}{UA}", 0, 0, "x", UA, (0, 0)),
        # a flag after an emoji, which Qt 6.12 splits in two on its own
        (f"{SMILE}{UA}x", 0, 1, "x", f"{SMILE}x", (0, 1)),
        (f"a{E_ACUTE}b", 0, 1, "x", "ab", (0, 1)),
        (f"{FAMILY} {UA}", 0, 0, "dw", UA, (0, 0)),
        (f"{FAMILY} {UA}", 0, 0, "yw|$|p", f"{FAMILY} {UA}{FAMILY} ", (0, 4)),
        (f"a{FAMILY}\n  {UA}b", 0, 0, "J", f"a{FAMILY} {UA}b", (0, 2)),
        (f"{UA}\n  {FAMILY}\n\tend", 0, 0, "3J", f"{UA} {FAMILY} end", (0, 3)),
        ("a\n   \n)b", 0, 0, "3J", "a)b", (0, 1)),
        (f"{UA}\na\nb", 1, 0, f"2cc{SMILE}<Esc>", f"{UA}\n{SMILE}", (1, 0)),
        (f"{FAMILY}x", 0, 0, "x|u", f"{FAMILY}x", (0, 0)),
        (f"{FAMILY}x", 0, 0, "x|p", f"x{FAMILY}", (0, 1)),
        (f"{UA}x", 0, 0, "x|p", f"x{UA}", (0, 1)),
        (f"a{FAMILY}b", 0, 1, f"cw{UA}<Esc>", f"a{UA}b", (0, 1)),
        ("日本語", 0, 1, "yl|$|p", "日本語本", (0, 3)),
        (f"{SMILE}\n{FAMILY}", 0, 0, "dd|p", f"{FAMILY}\n{SMILE}", (1, 0)),
        (f"x{UA}", 0, 1, "yl|0|P", f"{UA}x{UA}", (0, 0)),
        (f"{UA}", 0, 0, "yl|p", f"{UA}{UA}", (0, 1)),
        # a soft line break (U+2028) is part of its line
        ("ab cd\nef", 0, 0, "dd|p", "ef\nab cd", (1, 0)),
        ("ab cd\nef", 0, 0, "J", "ab cd ef", (0, 5)),
        ("ab cd\nef", 0, 1, "d$", "a\nef", (0, 0)),
    ],
)
def test_whole_characters(
    editor: QPlainTextEdit,
    text: str,
    line: int,
    col: int,
    keys: str,
    expected: str,
    cursor: tuple[int, int],
) -> None:
    start_vim(editor, text, line, col)
    send(editor, keys.replace("|", ""))
    assert text_of(editor) == expected
    assert cursor_of(editor) == Pos(*cursor)


UNDO_TEXT = "abc def ghi\n  jkl\nmno pqr\nstu"


@pytest.mark.parametrize(
    "keys",
    [
        "3dd",
        "d2w",
        "x|x|x",
        "5x",
        "D",
        "3J",
        "yy|p",
        "yw|P",
        "x|p|x|P",
        "cwfoo<Esc>",
        "cw<Esc>",
        "ccx<CR>y<Esc>",
        "C<CR><Esc>",
        "3ix<Esc>",
        "Afoo<Esc>",
        "o<Esc>",
        "3ofoo<CR>bar<Esc>",
        "ifoo<BS><BS>x<Left>y<Esc>",
        "a<CR><CR><BS>z<Esc>",
        "ix<Del><Del><Esc>",
        "ix<BS><Esc>",
        f"a{SMILE}<CR>{UA}{FAMILY}<Esc>",
        "dd|ix<Esc>",
        "x|a<Esc>",
        # Qt adds typing right after a paste or an earlier insert to that undo step;
        # each must still be its own step
        "ix<Esc>|ay<Esc>",
        "ix<Esc>|ix<Esc>",
        "yy|p|A!<Esc>",
        "yw|P|a!<Esc>",
        "o<Esc>|ix<Esc>",
        "3rX|lrY",
        "2r<CR>",
        "vjrX|Vr<C-k>e:",
        "3~|l~",
        "vj~|Vj~",
    ],
)
def test_each_command_is_one_undo_step(editor: QPlainTextEdit, keys: str) -> None:
    """The document's own undo (the app's Ctrl+Z or Edit menu) and vim's u both step
    back one command or one insert session at a time."""
    start_vim(editor, UNDO_TEXT, 0, 4)
    states = [text_of(editor)]
    for part in keys.split("|"):
        send(editor, part)
        if text_of(editor) != states[-1]:
            states.append(text_of(editor))
    final = states[-1]

    for state in reversed(states[:-1]):
        send(editor, "u")
        assert text_of(editor) == state
    send(editor, "u")
    assert text_of(editor) == states[0]
    for state in states[1:]:
        send(editor, "<C-r>")
        assert text_of(editor) == state
    send(editor, "<C-r>")
    assert text_of(editor) == final

    document = editor.document()
    for state in reversed(states[:-1]):
        document.undo()
        assert text_of(editor) == state
    assert not document.isUndoAvailable()
    for state in states[1:]:
        document.redo()
        assert text_of(editor) == state
    assert not document.isRedoAvailable()


def test_an_empty_insert_keeps_the_redo(editor: QPlainTextEdit) -> None:
    start_vim(editor, "abc", 0, 1)
    send(editor, "xu")
    send(editor, "i<Esc>")
    send(editor, "<C-r>")
    assert text_of(editor) == "ac"


def test_a_new_change_drops_the_redo(editor: QPlainTextEdit) -> None:
    start_vim(editor, "abcd", 0, 0)
    send(editor, "xxuu")
    send(editor, "$x")
    send(editor, "<C-r>")
    assert text_of(editor) == "abc"
    assert not editor.document().isRedoAvailable()


def test_the_editors_own_undo_in_insert_mode(editor: QPlainTextEdit) -> None:
    """The editor's undo shortcut works in Insert mode. Vim's u still works after it."""
    vim = start_vim(editor, "abc", 0, 0)
    send(editor, "x")
    send(editor, "Afoo")
    QTest.keySequence(editor, QKeySequence.StandardKey.Undo)
    assert text_of(editor) == "bc"
    assert vim.mode is Mode.INSERT
    send(editor, "<Esc>u")
    assert text_of(editor) == "abc"
    send(editor, "<C-r>")
    assert text_of(editor) == "bc"
    send(editor, "x")
    assert cursor_of(editor).col <= 1


def test_an_edit_by_the_app_is_undone_in_its_turn(editor: QPlainTextEdit) -> None:
    start_vim(editor, "abc def", 0, 0)
    send(editor, "x")
    cursor = QTextCursor(editor.document())
    cursor.movePosition(QTextCursor.MoveOperation.End)
    cursor.insertText("!")
    send(editor, "u")
    assert text_of(editor) == "bc def"
    send(editor, "u")
    assert text_of(editor) == "abc def"
    assert cursor_of(editor) == Pos(0, 0)
    send(editor, "2<C-r>")
    assert text_of(editor) == "bc def!"
    assert cursor_of(editor).col <= len("bc def!") - 1


def test_new_text_from_the_app_has_nothing_to_undo(editor: QPlainTextEdit) -> None:
    start_vim(editor, "abc")
    send(editor, "x")
    editor.setPlainText("new text")
    send(editor, "u")
    assert text_of(editor) == "new text"
    send(editor, "x")
    send(editor, "u")
    assert text_of(editor) == "new text"


def test_deleting_the_last_empty_line_has_its_own_undo_step(editor: QPlainTextEdit) -> None:
    vim = start_vim(editor, "a")
    for keys, expected in [("x", ""), ("dd", ""), ("u", ""), ("u", "a"), ("<C-r>", "")]:
        send(editor, keys)
        assert text_of(editor) == expected
        assert cursor_of(editor) == Pos(0, 0)
    assert vim.registers.read() == Register("\n", linewise=True)
    send(editor, "<C-r>u")
    assert text_of(editor) == ""
    send(editor, "u")
    assert text_of(editor) == "a"


def test_silent_reload_discards_vim_only_undo_step(editor: QPlainTextEdit) -> None:
    start_vim(editor, "a")
    send(editor, "xdd")
    document = editor.document()
    with QSignalBlocker(document):
        editor.setPlainText("XY")
        QTextCursor(document).insertText("Z")
    send(editor, "u")
    assert text_of(editor) == "XY"


@pytest.mark.parametrize("prepare", ["", "xu", "rZu", "ix<Esc>u", "ggxu", "xuxu"])
@pytest.mark.parametrize("keys", ["x", "rQ", "~", "iX<Esc>"])
@pytest.mark.parametrize(("first", "last"), [(1, 2), (1, 1), (2, 1), (1, 3), (0, 1)])
def test_shared_undo_matches_vim_9_1(
    editor: QPlainTextEdit, prepare: str, keys: str, first: int, last: int
) -> None:
    text = "header\nabcdef\nghijkl\nmnopqr"
    start_vim(editor, text, first, 3)
    other = QPlainTextEdit()
    other.setDocument(editor.document())
    VimMode(other)
    send(editor, prepare)
    assert text_of(editor) == text
    put_cursor(editor, Pos(first, 3))
    send(editor, keys)
    send(other, "u")
    assert text_of(editor) == text
    put_cursor(other, Pos(last, 0))
    send(other, keys)
    assert text_of(editor) != text
    send(editor, "u")
    assert text_of(editor) == text
    assert cursor_of(editor) == Pos(last, 0)
    send(editor, "x")
    expected = text.splitlines()
    expected[last] = expected[last][1:]
    assert text_of(editor) == "\n".join(expected)


def test_undo_in_a_long_document(editor: QPlainTextEdit) -> None:
    rows = [f"{i} {SMILE} word" for i in range(5000)]
    start_vim(editor, "\n".join(rows))
    send(editor, "2500G3dd")
    assert text_of(editor).split("\n")[2499] == rows[2502]
    send(editor, "Gofoo<CR>bar<Esc>")
    send(editor, "uu")
    assert text_of(editor) == "\n".join(rows)
    assert cursor_of(editor) == Pos(2499, 0)


def test_the_register_is_shared_by_editors(qapp: QApplication) -> None:
    a, b = QPlainTextEdit(), QPlainTextEdit()
    a.setPlainText("foo bar")
    b.setPlainText("x")
    vims = VimMode(a), VimMode(b)
    send(a, "yw")
    send(b, "p")
    assert b.toPlainText() == "xfoo "
    send(b, "dd")
    send(a, "P")
    assert a.toPlainText() == "xfoo \nfoo bar"
    assert all(vim.mode is Mode.NORMAL for vim in vims)


def test_editors_can_share_a_private_register(qapp: QApplication) -> None:
    a, b, c = QPlainTextEdit("one"), QPlainTextEdit("two"), QPlainTextEdit("three")
    shared = RegisterStore()
    first = VimMode(a, registers=shared)
    second = VimMode(b, registers=shared)
    third = VimMode(c, registers=RegisterStore())
    send(a, "yy")
    send(c, "yl")
    send(b, "p")
    send(c, "p")
    assert text_of(b) == "two\none"
    assert text_of(c) == "tthree"
    assert first.registers is second.registers
    assert third.registers is not shared


def test_switch_registers_between_commands(editor: QPlainTextEdit) -> None:
    vim = start_vim(editor, "one two")
    original = vim.registers
    send(editor, "yw")
    vim.registers = RegisterStore()
    send(editor, "wcwX<Esc>")
    assert original.read() == Register("one ")
    assert vim.registers.read() == Register("two")
    assert text_of(editor) == "one X"
    assert cursor_of(editor) == Pos(0, 4)
    send(editor, "u")
    assert text_of(editor) == "one two"
    assert cursor_of(editor) == Pos(0, 4)
    vim.registers = original
    send(editor, "P")
    assert text_of(editor) == "one one two"


def test_clipboard_setting_stays_with_the_editor(qapp: QApplication) -> None:
    a, b = QPlainTextEdit("first"), QPlainTextEdit("second")
    shared = RegisterStore()
    first = VimMode(a, registers=shared)
    second = VimMode(b, registers=shared)
    first.clipboard = True
    send(a, "yy")
    QGuiApplication.clipboard().setText("other")
    send(b, "p")
    assert not second.clipboard
    assert text_of(b) == "second\nfirst"
    send(a, "P")
    assert text_of(a) == "otherfirst"


@pytest.mark.parametrize(("keys", "expected"), [("v$y", "ax\nb"), ("yy", "ab\nx")])
def test_clipboard_keeps_the_yank_kind_across_stores(
    qapp: QApplication, keys: str, expected: str
) -> None:
    a, b = QPlainTextEdit("x\ny"), QPlainTextEdit("ab")
    first = VimMode(a, registers=RegisterStore())
    second = VimMode(b, registers=RegisterStore())
    first.clipboard = second.clipboard = True
    previous = Register("x\n", linewise=keys != "yy")
    second.registers.write(previous)
    send(a, keys)
    assert QGuiApplication.clipboard().text() == "x\n"
    assert second.registers.read(clipboard=True) == first.registers.read()
    send(b, "p")
    assert text_of(b) == expected
    assert second.registers.read() == previous
    send(b, "u")
    assert text_of(b) == "ab"


def test_operators_fill_the_register(editor: QPlainTextEdit) -> None:
    vim = start_vim(editor, "foo bar\nbaz", 0, 4)
    send(editor, "yw")
    assert vim.registers.read() == Register("bar", linewise=False)
    send(editor, "yy")
    assert vim.registers.read() == Register("foo bar\n", linewise=True)
    send(editor, "x")
    assert vim.registers.read() == Register("b", linewise=False)
    send(editor, "2dd")
    assert vim.registers.read() == Register("foo ar\nbaz\n", linewise=True)
    send(editor, "cwx<Esc>")  # an empty line: nothing to delete
    assert vim.registers.read() == Register("foo ar\nbaz\n", linewise=True)


def test_clipboard(editor: QPlainTextEdit) -> None:
    clipboard = QGuiApplication.clipboard()
    clipboard.setText("")
    vim = start_vim(editor, "foo bar\nbaz")
    send(editor, "yw")
    assert clipboard.text() == ""  # off by default
    vim.clipboard = True
    send(editor, "yw")
    assert clipboard.text() == "foo "
    send(editor, "yyjp")  # our own yank keeps its kind: whole lines
    assert text_of(editor) == "foo bar\nbaz\nfoo bar"
    # text from another app: whole lines if it ends in a newline
    clipboard.setText("one\n")
    send(editor, "ggP")
    assert text_of(editor) == "one\nfoo bar\nbaz\nfoo bar"
    clipboard.setText("two")
    send(editor, "P")
    assert text_of(editor) == "twoone\nfoo bar\nbaz\nfoo bar"
    clipboard.setText("w\r\nx\r\n")
    send(editor, "Gp")
    assert text_of(editor) == "twoone\nfoo bar\nbaz\nfoo bar\nw\nx"


def test_clipboard_keeps_the_kind_of_our_own_yank(editor: QPlainTextEdit) -> None:
    vim = start_vim(editor, "ab\ncd\nef", 0, 1)
    vim.clipboard = True
    send(editor, "yj")  # whole lines
    send(editor, "y2w")  # part of lines, yet it ends at a line end
    assert QGuiApplication.clipboard().text() == "b\ncd"
    vim.registers.write(Register("x\n", linewise=False), clipboard=True)
    send(editor, "Gp")
    assert text_of(editor) == "ab\ncd\nex\nf"
    QGuiApplication.clipboard().setText("x\n")
    assert vim.registers.read(clipboard=True) == Register("x\n", linewise=True)


@pytest.mark.parametrize(("redirect", "expected"), [(False, "ax\nb"), (True, "aQb")])
def test_clipboard_listener_sees_the_selection_type(
    editor: QPlainTextEdit, redirect: bool, expected: str
) -> None:
    clipboard = QGuiApplication.clipboard()
    source = start_vim(editor, "x\ny")
    peer = QPlainTextEdit()
    target = start_vim(peer, "ab")
    source.clipboard = target.clipboard = True

    def paste() -> None:
        clipboard.dataChanged.disconnect(paste)
        if redirect:
            clipboard.setText("Q")
        send(peer, "p")

    clipboard.dataChanged.connect(paste)
    send(editor, "yy" if redirect else "v$y")
    assert text_of(peer) == expected
    send(peer, "u0p")
    assert text_of(peer) == expected


@pytest.mark.parametrize("keys", ["vld", "cw", "x"])
def test_clipboard_reload_stops_edit(editor: QPlainTextEdit, keys: str) -> None:
    vim = start_vim(editor, "abc")
    vim.clipboard = True
    clipboard = QGuiApplication.clipboard()

    def reload_text() -> None:
        editor.setPlainText("xyz")

    clipboard.dataChanged.connect(reload_text)
    try:
        send(editor, keys)
    finally:
        clipboard.dataChanged.disconnect(reload_text)
    assert text_of(editor) == "xyz"
    assert vim.mode is Mode.NORMAL


def test_excessive_insert_count_keeps_typed_text_once(editor: QPlainTextEdit) -> None:
    start_vim(editor, "abc")
    send(editor, "500001ixy<Esc>")
    assert text_of(editor) == "xyabc"
    send(editor, "u")
    assert text_of(editor) == "abc"


@pytest.mark.parametrize("keys", ["1000000000p", "1000000000P", "vl1000000000p"])
def test_excessive_paste_keeps_text_and_register(editor: QPlainTextEdit, keys: str) -> None:
    vim = start_vim(editor, "abc")
    vim.registers.write(Register("old"))
    send(editor, keys)
    assert text_of(editor) == "abc"
    assert vim.registers.read() == Register("old")
    assert not editor.document().isUndoAvailable()


def test_clipboard_off_pastes_the_register(editor: QPlainTextEdit) -> None:
    QGuiApplication.clipboard().setText("from the clipboard")
    start_vim(editor, "abc", 0, 0)
    send(editor, "ylp")
    assert text_of(editor) == "aabc"


def test_signals_for_operators(editor: QPlainTextEdit) -> None:
    vim = start_vim(editor, "foo bar baz")
    pending: list[str] = []
    modes: list[Mode] = []
    vim.pending_changed.connect(pending.append)
    vim.mode_changed.connect(modes.append)
    send(editor, "d2w")
    assert pending == ["d", "d2", ""]
    send(editor, "cwx<Esc>")
    assert modes == [Mode.INSERT, Mode.NORMAL]
    assert text_of(editor) == "x"


@pytest.mark.parametrize("keys", ["dd", "cw", "rZ", "2x"])
def test_reload_when_pending_keys_clear_stops_command(editor: QPlainTextEdit, keys: str) -> None:
    vim = start_vim(editor, "abc")

    def reload_text(pending: str) -> None:
        if not pending:
            editor.setPlainText("xyz")

    vim.pending_changed.connect(reload_text)
    send(editor, keys)
    assert text_of(editor) == "xyz"
    assert vim.mode is Mode.NORMAL


@pytest.mark.parametrize("keys", ["cw", "vlc"])
@pytest.mark.parametrize("action", ["reload", "read_only"])
def test_canceled_change_keeps_register_and_clipboard(
    editor: QPlainTextEdit, keys: str, action: str
) -> None:
    vim = start_vim(editor, "abc")
    vim.clipboard = True
    vim.registers.write(Register("old"), clipboard=True)

    def cancel(mode: Mode) -> None:
        if mode is Mode.INSERT:
            if action == "reload":
                editor.setPlainText("xyz")
            else:
                editor.setReadOnly(True)

    vim.mode_changed.connect(cancel)
    send(editor, keys)
    assert vim.mode is Mode.NORMAL
    assert vim.registers.read() == Register("old")
    assert QGuiApplication.clipboard().text() == "old"


def test_esc_cancels_a_pending_operator(editor: QPlainTextEdit) -> None:
    start_vim(editor, "foo bar baz")
    send(editor, "d<Esc>w")
    assert text_of(editor) == "foo bar baz"
    assert cursor_of(editor) == Pos(0, 4)
    send(editor, "2d<Esc>x")
    assert text_of(editor) == "foo ar baz"


def test_counts_multiply(editor: QPlainTextEdit) -> None:
    start_vim(editor, "a b c d e f g")
    send(editor, "2d2w")
    assert text_of(editor) == "e f g"


def swap_in(editor: QPlainTextEdit, text: str, revision: int) -> None:
    """Give the editor a new document, as an app with tabs does, and edit it until its
    revision is the one given. Then the revision alone can't tell the two apart."""
    document = QTextDocument(editor)
    document.setDocumentLayout(QPlainTextDocumentLayout(document))
    document.setPlainText(text)
    edit = QTextCursor(document)
    while document.revision() < revision:  # each edit adds one
        if document.toPlainText() == text:
            edit.insertText(text[0])
        else:
            edit.deletePreviousChar()
    assert document.revision() == revision
    editor.setDocument(document)


def test_visual_delete_stops_when_the_app_swaps_documents(
    editor: QPlainTextEdit, qt_errors: list[str]
) -> None:
    vim = start_vim(editor, "abc\ndef")
    send(editor, "Vj")

    def switch_document(mode: Mode) -> None:
        if mode is Mode.NORMAL:
            swap_in(editor, "new\ntext", editor.document().revision())

    vim.mode_changed.connect(switch_document)
    send(editor, "d")
    assert text_of(editor) == "new\ntext"
    assert cursor_of(editor) == Pos(0, 0)
    assert vim.registers.read() == Register()
    assert qt_errors == []


def test_insert_stops_when_the_app_swaps_in_identical_text(
    editor: QPlainTextEdit, qt_errors: list[str]
) -> None:
    vim = start_vim(editor, "abc")

    def switch_document(mode: Mode) -> None:
        if mode is Mode.INSERT:
            swap_in(editor, "abc", editor.document().revision())

    vim.mode_changed.connect(switch_document)
    send(editor, "o")
    assert text_of(editor) == "abc"
    assert vim.mode is Mode.NORMAL
    assert qt_errors == []


@pytest.mark.parametrize("keys", ["vlc", "cw", "o"])
@pytest.mark.parametrize("replacement", ["NEW TEXT", "XYZ", "abc"])
def test_insert_command_stops_when_insert_callback_reloads_text(
    editor: QPlainTextEdit, qt_errors: list[str], keys: str, replacement: str
) -> None:
    vim = start_vim(editor, "abc")

    def reload_text(mode: Mode) -> None:
        if mode is Mode.INSERT:
            editor.setPlainText(replacement)

    vim.mode_changed.connect(reload_text)
    send(editor, keys)
    assert text_of(editor) == replacement
    assert vim.mode is Mode.NORMAL
    assert not editor.document().isUndoAvailable()
    assert qt_errors == []


@pytest.mark.parametrize("keys", ["vld", "cw", "o"])
@pytest.mark.parametrize("replacement", ["NEW TAB", "pay teh"])
@pytest.mark.parametrize("blocked", [True, False])
def test_command_stops_before_document_signals_arrive(
    editor: QPlainTextEdit, qt_errors: list[str], keys: str, replacement: str, blocked: bool
) -> None:
    vim = start_vim(editor, "pay teh")
    cursor = QTextCursor(editor.document())
    target = Mode.NORMAL if keys == "vld" else Mode.INSERT
    called = False

    def reload_text(mode: Mode) -> None:
        nonlocal called
        if mode is not target:
            return
        called = True
        if blocked:
            with QSignalBlocker(editor.document()):
                editor.setPlainText(replacement)
        else:
            cursor.beginEditBlock()
            cursor.select(QTextCursor.SelectionType.Document)
            cursor.insertText(replacement)

    vim.mode_changed.connect(reload_text)
    send(editor, keys)
    assert called
    if not blocked:
        cursor.endEditBlock()
    assert text_of(editor) == replacement
    assert vim.mode is Mode.NORMAL
    assert qt_errors == []


@pytest.mark.parametrize("keys", ["i", "o", "O"])
def test_insert_stops_inside_an_open_edit_block(editor: QPlainTextEdit, keys: str) -> None:
    vim = start_vim(editor, "abc")
    cursor = QTextCursor(editor.document())
    cursor.movePosition(QTextCursor.MoveOperation.End)
    cursor.beginEditBlock()
    cursor.insertText("d")

    def replace(mode: Mode) -> None:
        if mode is Mode.INSERT:
            cursor.setPosition(1)
            cursor.setPosition(3, QTextCursor.MoveMode.KeepAnchor)
            cursor.insertText("XY")

    vim.mode_changed.connect(replace)
    send(editor, keys)
    cursor.endEditBlock()
    assert text_of(editor) == "aXYd"
    assert vim.mode is Mode.NORMAL


@pytest.mark.parametrize(("keys", "target"), [("Vjjd", Mode.NORMAL), ("3cc", Mode.INSERT)])
def test_change_in_middle_of_target_stops_command(
    editor: QPlainTextEdit, keys: str, target: Mode
) -> None:
    vim = start_vim(editor, "first\nold\nlast")
    cursor = QTextCursor(editor.document().findBlockByNumber(1))
    cursor.beginEditBlock()

    def replace_line(mode: Mode) -> None:
        if mode is target:
            cursor.movePosition(
                QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor
            )
            cursor.insertText("new")

    vim.mode_changed.connect(replace_line)
    send(editor, keys)
    cursor.endEditBlock()
    assert text_of(editor) == "first\nnew\nlast"
    assert vim.mode is Mode.NORMAL


@pytest.mark.parametrize("keys", ["vld", "cw"])
@pytest.mark.parametrize("undo", [False, True])
def test_same_size_edit_stops_the_command(editor: QPlainTextEdit, keys: str, undo: bool) -> None:
    vim = start_vim(editor, "xyz" if undo else "abc")

    def replace_text(text: str) -> None:
        cursor = QTextCursor(editor.document())
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.insertText(text)

    if undo:
        replace_text("abc")

    def replace(mode: Mode) -> None:
        if mode is Mode.VISUAL:
            return
        if undo:
            editor.undo()
        else:
            replace_text("xyz")

    vim.mode_changed.connect(replace)
    send(editor, keys)
    assert text_of(editor) == "xyz"
    assert vim.mode is Mode.NORMAL


def test_undo_steps_stay_with_their_document(editor: QPlainTextEdit) -> None:
    start_vim(editor, "ab")
    send(editor, "xxdd")  # the last step is one only vim has: an empty line to none
    swap_in(editor, "alpha\nb\nc", editor.document().revision())
    before = text_of(editor)
    send(editor, "u")
    assert text_of(editor) != before  # undoes the new document's own last step


def test_j_forgets_the_column_from_another_document(editor: QPlainTextEdit) -> None:
    start_vim(editor, "abcdefghij\nx\nabcdefghij", 0, 9)
    send(editor, "j")  # aims for column 9 on the next j
    position = editor.textCursor().position()
    swap_in(editor, "abcdefghij\nabcdefghij\nabcdefghij", editor.document().revision())
    cursor = editor.textCursor()
    cursor.setPosition(position)  # line 1, column 0
    editor.setTextCursor(cursor)
    send(editor, "j")
    assert cursor_of(editor) == Pos(2, 0)


def test_the_app_can_go_back_to_normal_mode(editor: QPlainTextEdit) -> None:
    vim = start_vim(editor, "abc")
    send(editor, "Afoo<CR>bar")
    vim.normal()  # as Esc: one undo step, the cursor back on the last character
    assert vim.mode is Mode.NORMAL
    assert cursor_of(editor) == Pos(1, 2)
    send(editor, "u")
    assert text_of(editor) == "abc"
    send(editor, "v")
    vim.normal()
    assert vim.mode is Mode.NORMAL
    assert not editor.textCursor().hasSelection()


@pytest.mark.parametrize("shared", [False, True])
@pytest.mark.parametrize("finish", ["normal", "escape", "disable", "detach"])
def test_switching_documents_in_insert_mode(
    editor: QPlainTextEdit, shared: bool, finish: str
) -> None:
    if shared:
        # A tabbed app owns its shared documents independently of the editor.
        document = QTextDocument()
        document.setDocumentLayout(QPlainTextDocumentLayout(document))
        editor.setDocument(document)
    vim = start_vim(editor, "old")
    previous = editor.document()
    send(editor, "3ix")
    replacement = QTextDocument(editor)
    replacement.setDocumentLayout(QPlainTextDocumentLayout(replacement))
    replacement.setPlainText("xold")
    editor.setDocument(replacement)
    cursor = editor.textCursor()
    cursor.setPosition(1)  # the same text and cursor would allow the old count to repeat
    editor.setTextCursor(cursor)
    assert shiboken6.isValid(previous) is shared
    if finish == "normal":
        vim.normal()
        assert vim.mode is Mode.NORMAL
    elif finish == "escape":
        send(editor, "<Esc>")
        assert vim.mode is Mode.NORMAL
    elif finish == "disable":
        vim.set_enabled(False)
    else:
        vim.detach()
    assert text_of(editor) == "xold"
    assert not replacement.isUndoAvailable()
    if finish == "detach":
        vim = VimMode(editor, registers=RegisterStore())
    elif finish == "disable":
        vim.set_enabled(True)
    send(editor, "0cwnew<Esc>")
    assert text_of(editor) == "new"
    assert vim.registers.read() == Register("xold")
    send(editor, "u")
    assert text_of(editor) == "xold"
    assert cursor_of(editor) == Pos(0, 0)
    assert not replacement.isUndoAvailable()
    send(editor, "<C-r>")
    assert text_of(editor) == "new"
    if shared:
        assert previous.toPlainText() == "xold"
        shiboken6.delete(previous)


def test_a_save_in_insert_mode_stays_saved(editor: QPlainTextEdit) -> None:
    vim = start_vim(editor, "original")
    send(editor, "Atext<CR>more")  # more than one Qt undo step needs regrouping
    saved = text_of(editor)
    editor.document().setModified(False)
    vim.normal()
    assert text_of(editor) == saved
    assert not editor.document().isModified()
    send(editor, "u")
    assert text_of(editor) == "original"
    assert editor.document().isModified()
    send(editor, "<C-r>")
    assert text_of(editor) == saved
    assert not editor.document().isModified()
