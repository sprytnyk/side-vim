"""A vim mode for PySide6's QPlainTextEdit."""

import sys

from side_vim.core import _digraphs, edits, motions, notation, parser, scroll, search
from side_vim.core.edits import Register
from side_vim.editor import caret, command_line, focus, keys, layouts, registers, undo
from side_vim.editor import cursor as _cursor
from side_vim.editor import document as _document
from side_vim.editor import editing as _editing
from side_vim.editor import insert as _insert
from side_vim.editor.command_line import CommandLine
from side_vim.editor.layouts import UKRAINIAN
from side_vim.editor.registers import RegisterStore
from side_vim.mode import Mode
from side_vim.text import _unicode_data, split_clusters, unicode, utf16_len
from side_vim.text.unicode import char_class
from side_vim.vim import VimMode

__all__ = [
    "UKRAINIAN",
    "CommandLine",
    "Mode",
    "Register",
    "RegisterStore",
    "VimMode",
    "char_class",
    "split_clusters",
    "utf16_len",
]

sys.modules.update(
    {
        "side_vim._cursor": _cursor,
        "side_vim._digraphs": _digraphs,
        "side_vim._document": _document,
        "side_vim._editing": _editing,
        "side_vim._insert": _insert,
        "side_vim._unicode_data": _unicode_data,
        "side_vim.caret": caret,
        "side_vim.command_line": command_line,
        "side_vim.edits": edits,
        "side_vim.focus": focus,
        "side_vim.keys": keys,
        "side_vim.layouts": layouts,
        "side_vim.motions": motions,
        "side_vim.notation": notation,
        "side_vim.parser": parser,
        "side_vim.registers": registers,
        "side_vim.scroll": scroll,
        "side_vim.search": search,
        "side_vim.undo": undo,
        "side_vim.unicode": unicode,
    }
)
