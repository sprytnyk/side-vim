"""Search with n and N. The saved cases use Vim 9.1 with a literal pattern
(`\\V`) and the direction set by `v:searchforward`."""

import pytest
from casefiles import search_rows
from PySide6.QtWidgets import QApplication

from side_vim.motions import Pos
from side_vim.search import search
from side_vim.text import split_clusters


@pytest.mark.parametrize(
    ("text", "line", "col", "keys", "pattern", "forward", "expected"),
    search_rows(),
)
def test_vim(
    qapp: QApplication,
    text: str,
    line: int,
    col: int,
    keys: str,
    pattern: str,
    forward: bool,
    expected: tuple[int, int],
) -> None:
    lines = [split_clusters(row) for row in text.split("\n")]
    count = int(keys[:-1]) if len(keys) > 1 else None
    found = search(
        lines,
        Pos(line, col),
        [split_clusters(part) for part in pattern.split("\n")],
        forward=forward == (keys[-1] == "n"),
        count=count,
    )
    assert (found or Pos(line, col)) == Pos(*expected)


def test_no_match_and_no_pattern() -> None:
    assert search(["abc"], Pos(0, 0), ["x"]) is None
    assert search(["abc"], Pos(0, 0), [""]) is None
    assert search(["abc"], Pos(0, 0), []) is None


@pytest.mark.parametrize(("forward", "match"), [(True, 3), (False, 1)])
def test_search_stops_at_the_first_match(forward: bool, match: int) -> None:
    class Rows(list[str]):
        def __getitem__(self, index):
            assert index in (2, match)
            return super().__getitem__(index)

        def __iter__(self):
            raise AssertionError("Search read the whole document")

    rows = Rows(["", "abc", "", "abc", ""])
    assert search(rows, Pos(2, 0), ["bc"], forward) == Pos(match, 1)


def test_count_wraps_over_non_overlapping_matches() -> None:
    assert search(["aaaaa"], Pos(0, 0), ["aa"], count=100_001) == Pos(0, 2)
    assert search(["aaaaa"], Pos(0, 2), ["aa"], forward=False, count=100_001) == Pos(0, 0)


def test_multiline_search_can_end_on_the_last_line_break() -> None:
    lines = ["abc", "", "def"]
    assert search(lines, Pos(0, 0), ["bc", "", "def", ""]) == Pos(0, 1)
    assert search(lines, Pos(0, 0), ["bc", "", "def", "a"]) is None
