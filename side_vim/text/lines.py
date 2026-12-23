"""The editor's text as vim lines, and positions in Qt's terms.

Uses QtCore only, never the editor. Two things make this more than str.split("\\n"):

- Qt counts positions in UTF-16 code units, so an emoji is 2 positions and a family
  emoji is 8, while Python counts code points. Every position goes through here.
- One character on screen (a grapheme cluster: a family emoji, a flag, a letter plus
  an accent) is one character for vim, so commands never cut one in half. Qt decides
  where clusters end, the same way its own cursor does.

Read the editor's text with document().toRawText(), not toPlainText(): toPlainText()
turns a line separator (U+2028, a soft line break inside a block) into "\\n", so its
lines no longer match Qt's blocks.
"""

from bisect import bisect_right
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from itertools import accumulate
from typing import overload

from PySide6.QtCore import QTextBoundaryFinder

# What separates blocks (vim's lines) in QTextDocument.toRawText().
PARAGRAPH_SEPARATOR = " "


def utf16_len(s: str) -> int:
    """Length in UTF-16 code units, the way Qt counts."""
    if s.isascii():
        return len(s)
    if len(s) == 1:
        return 2 if ord(s) > 0xFFFF else 1
    return len(s.encode("utf-16-le", "surrogatepass")) // 2


def simple_ascii(text: str) -> bool:
    return text.isascii() and "\r\n" not in text


def split_clusters(line: str) -> tuple[str, ...]:
    """Split a line into the characters the user sees, as Qt finds them."""
    if simple_ascii(line):
        return tuple(line)
    finder = QTextBoundaryFinder(QTextBoundaryFinder.BoundaryType.Grapheme, line)
    # the finder speaks UTF-16; map its boundaries back to code point indexes
    boundary = finder.toNextBoundary()
    clusters: list[str] = []
    start = offset = 0
    has_flags = False
    for i, ch in enumerate(line):
        code = ord(ch)
        offset += 2 if code > 0xFFFF else 1
        if 0x1F1E6 <= code <= 0x1F1FF:
            has_flags = True
        if offset == boundary:
            clusters.append(line[start : i + 1])
            start = i + 1
            boundary = finder.toNextBoundary()
    if start < len(line):
        clusters.append(line[start:])
    if has_flags:
        clusters = _pair_flags(clusters)
    return tuple(clusters)


def _is_flag_cluster(cluster: str) -> bool:
    return bool(cluster) and all(0x1F1E6 <= ord(ch) <= 0x1F1FF for ch in cluster)


def _pair_flags(clusters: list[str]) -> list[str]:
    """Pair regional indicators (the two halves of a flag) from the start of each run.

    Qt 6.12 gets this wrong after an emoji: it splits "😀🇺🇦" into 😀, 🇺, 🇦, and its
    own cursor does the same, so a plain QPlainTextEdit can break a flag. Unicode
    pairs them from the start of the run, so vim commands always take a flag whole.
    """
    out: list[str] = []
    run: list[str] = []
    for cluster in [*clusters, ""]:
        if _is_flag_cluster(cluster):
            run.extend(cluster)
            continue
        if run:
            out.extend("".join(run[i : i + 2]) for i in range(0, len(run), 2))
            run.clear()
        if cluster:
            out.append(cluster)
    return out


@dataclass(frozen=True, order=True)
class Pos:
    line: int
    col: int


class Lines(Sequence[tuple[str, ...]]):
    """The document's lines, each split into clusters when first used.

    raw: QTextDocument.toRawText(), with blocks separated by U+2029. Or the lines'
    texts as a sequence that reads them when asked, so that a long document isn't
    copied for every key. Such a sequence must not change while this is in use.
    """

    def __init__(self, raw: str | Sequence[str]) -> None:
        self._raw: Sequence[str] = raw.split(PARAGRAPH_SEPARATOR) if isinstance(raw, str) else raw
        self._split: dict[int, tuple[str, ...]] = {}
        self._offsets: dict[int, range | list[int]] = {}

    def __len__(self) -> int:
        return len(self._raw)

    @overload
    def __getitem__(self, index: int) -> tuple[str, ...]: ...
    @overload
    def __getitem__(self, index: slice) -> list[tuple[str, ...]]: ...
    def __getitem__(self, index: int | slice) -> tuple[str, ...] | list[tuple[str, ...]]:
        if isinstance(index, slice):
            return [self[i] for i in range(*index.indices(len(self)))]
        if index < 0:
            index += len(self)
        if not 0 <= index < len(self._raw):
            raise IndexError(index)
        line = self._split.get(index)
        if line is None:
            line = self._split[index] = split_clusters(self._raw[index])
        return line

    def __iter__(self) -> Iterator[tuple[str, ...]]:
        return (self[i] for i in range(len(self)))

    def raw(self, index: int) -> str:
        """A line as plain text."""
        return self._raw[index]

    def _boundaries(self, line: int) -> range | list[int]:
        offsets = self._offsets.get(line)
        if offsets is None:
            raw = self._raw[line]
            if simple_ascii(raw):
                offsets = range(len(raw) + 1)
            else:
                offsets = list(accumulate(map(utf16_len, self[line]), initial=0))
            self._offsets[line] = offsets
        return offsets

    def offset(self, pos: Pos) -> int:
        """A column as a UTF-16 offset in its line. Past the line end means the end."""
        if pos.col == 0:
            return 0
        offsets = self._boundaries(pos.line)
        last = len(offsets) - 1
        col = pos.col if pos.col >= 0 else max(last + pos.col, 0)
        return offsets[min(col, last)]

    def col_at(self, line: int, offset: int) -> int:
        """The column at a UTF-16 offset in a line. Inside a cluster (which Qt's own
        cursor never does, but an app could) means the start of that cluster."""
        if offset <= 0:
            return 0
        offsets = self._boundaries(line)
        if isinstance(offsets, range):
            return min(offset, len(offsets) - 1)
        return bisect_right(offsets, offset) - 1

    def to_qt(self, pos: Pos) -> int:
        """A position as a Qt document position. A column past the line end means the
        line end. The editor asks the document where lines start instead, which is
        faster in long texts."""
        start = sum(utf16_len(line) + 1 for line in self._raw[: pos.line])
        return start + self.offset(pos)

    def from_qt(self, position: int) -> Pos:
        """A Qt document position as a position. Past the end of the document means its
        end."""
        for index, raw in enumerate(self._raw):
            length = utf16_len(raw)
            if position <= length:
                return Pos(index, self.col_at(index, position))
            position -= length + 1
        last = len(self._raw) - 1
        return Pos(last, len(self[last]))
