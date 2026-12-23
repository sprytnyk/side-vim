"""Search for literal text with Vim's n and N commands.

Search compares whole grapheme clusters, so "e" alone cannot match an accented
"e". Every line ends in a line break, including the last one.

Search wraps at either end of the document. Matches on each line start at the
left and never overlap. In "aaaa", searching for "aa" finds columns 0 and 2.
"""

from collections.abc import Iterator, Sequence
from itertools import islice

from side_vim.core.motions import Line
from side_vim.text import Pos

type Pattern = tuple[tuple[str, ...], ...]


def _line_matches(row: tuple[str, ...], pattern: tuple[str, ...]) -> Iterator[int]:
    col = 0
    size = len(pattern)
    while col + size <= len(row):
        try:
            col = row.index(pattern[0], col)
        except ValueError:
            return
        if row[col : col + size] == pattern:
            yield col
            col += size
        else:
            col += 1


def _matches(lines: Sequence[Line], line: int, parts: Pattern) -> Iterator[int]:
    row = tuple(lines[line])
    if len(parts) == 1:
        yield from _line_matches(row, parts[0])
        return

    start = len(row) - len(parts[0])
    last = line + len(parts) - 1
    if start < 0 or row[start:] != parts[0] or last > len(lines):
        return
    for offset in range(1, len(parts) - 1):
        if tuple(lines[line + offset]) != parts[offset]:
            return
    tail = parts[-1]
    if not tail or (last < len(lines) and tuple(lines[last][: len(tail)]) == tail):
        yield start


def _search_order(lines: Sequence[Line], pos: Pos, parts: Pattern, forward: bool) -> Iterator[Pos]:
    step = 1 if forward else -1
    line_count = len(lines)
    for distance in range(line_count + 1):
        line = (pos.line + distance * step) % line_count
        matches = _matches(lines, line, parts)
        if not forward:
            matches = reversed(list(matches))
        for col in matches:
            cursor = col if parts[0] else max(col - 1, 0)
            if line == pos.line:
                ahead = cursor > pos.col if forward else col < pos.col
                if distance == 0 and not ahead:
                    continue
                if distance == line_count and ahead:
                    break
            yield Pos(line, cursor)


def search(
    lines: Sequence[Line],
    pos: Pos,
    pattern: Sequence[Line],
    forward: bool = True,
    count: int | None = None,
) -> Pos | None:
    """Return the requested match from pos, or None for an empty or missing pattern."""
    parts = tuple(map(tuple, pattern))
    if not lines or not parts or (len(parts) == 1 and not parts[0]):
        return None
    wanted = count or 1
    seen = 0
    for seen, found in enumerate(_search_order(lines, pos, parts, forward), 1):
        if seen == wanted:
            return found
    if not seen:
        return None
    skip = (wanted - 1) % seen
    return next(islice(_search_order(lines, pos, parts, forward), skip, None))
