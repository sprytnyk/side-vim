"""Check the editor against saved Vim results without running Vim."""

import pytest
from casefiles import CASE_DIR, load_cases
from PySide6.QtWidgets import QApplication
from qtkeys import case_editor, cursor_of, send, text_of

from side_vim import Mode, Register
from side_vim.motions import Pos

# Qt can't scroll past the last full page, so scroll cases that start lower run
# only in test_scroll.
CASES = [
    c
    for c in load_cases()
    if "height" not in c or c["top"] <= len(c["text"].split("\n")) - c["height"]
]


def test_comparison_captures_search_before_undo(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(CASE_DIR.parent.parent)
    from scripts.compare_behavior import _trace_case

    case = {
        "text": "one two one",
        "cursor": [0, 0],
        "keys": "",
        "search": {"text": "one", "forward": True, "jump": True},
    }
    initial, undo, redo = _trace_case(case)
    assert initial["key"] is None
    assert initial["cursor"] == 8
    assert [undo["key"], redo["key"]] == ["u", "<C-r>"]


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_parity(qapp: QApplication, case: dict) -> None:
    with case_editor(case) as (editor, vim):
        send(editor, case["keys"].replace("|", ""))
        expected = case["expected"]
        assert text_of(editor) == expected["text"]
        assert cursor_of(editor) == Pos(*expected["cursor"])
        assert vim.registers.read() == Register(*expected["register"])
        assert vim.mode is Mode.NORMAL
        if "top" in expected:
            # Qt stops with the last line at the bottom; vim can put it at the top.
            max_top = len(case["text"].split("\n")) - case["height"]
            assert editor.firstVisibleBlock().blockNumber() == min(expected["top"], max_top)
