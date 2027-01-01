from importlib import import_module
from importlib.metadata import version

import pytest

import side_vim
from side_vim.edits import Register
from side_vim.motions import Pos
from side_vim.registers import RegisterStore
from side_vim.text import Pos as TextPos
from side_vim.vim import VimMode


def test_installed_version_is_set() -> None:
    assert side_vim.__doc__
    assert version("side-vim") != "0"


def test_original_imports_share_the_same_types() -> None:
    assert VimMode is side_vim.VimMode
    assert RegisterStore is side_vim.RegisterStore
    assert Register is side_vim.Register
    assert Pos is TextPos


@pytest.mark.parametrize(
    ("package", "names"),
    [
        ("core", "_digraphs edits motions notation parser scroll search"),
        ("editor", "caret command_line focus keys layouts registers undo"),
        ("text", "_unicode_data unicode"),
    ],
)
def test_original_modules_are_aliases(package: str, names: str) -> None:
    for name in names.split():
        module = import_module(f"side_vim.{package}.{name}")
        assert import_module(f"side_vim.{name}") is module
        assert getattr(side_vim, name) is module


@pytest.mark.parametrize("name", ["cursor", "document", "editing", "insert"])
def test_original_editor_modules_are_aliases(name: str) -> None:
    assert import_module(f"side_vim._{name}") is import_module(f"side_vim.editor.{name}")
