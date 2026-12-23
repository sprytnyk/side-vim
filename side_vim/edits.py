"""Edits vim makes that are worked out on plain text: joining lines, copying from the
next line for r, and where the cursor goes after undo, redo and Visual mode
operators. No Qt here.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from side_vim.motions import BLANKS, Line, Pos, first_non_blank, screen_col, screen_index, width_at


@dataclass(frozen=True)
class Register:
    """What yank, delete and change saved. linewise: whole lines (`yy`, `dd`), and the
    text ends with a newline. Otherwise part of a line (`yw`, `x`)."""

    text: str = ""
    linewise: bool = False


def join_parts(lines: Sequence[str]) -> list[tuple[int, str]]:
    """How vim's J (with 'nojoinspaces') joins lines: for each line after the first,
    how many leading blanks it loses, and what goes before it ("" or one space).

    No space goes in when the line so far is empty or ends in a blank, or when the
    next line is empty (or all blanks) or starts with ")".
    """
    parts: list[tuple[int, str]] = []
    empty = not lines[0]
    previous = lines[0]
    for line in lines[1:]:
        rest = line.lstrip("".join(BLANKS))
        space = bool(rest) and not rest.startswith(")") and not empty
        space = space and not previous.endswith(BLANKS)
        parts.append((len(line) - len(rest), " " if space else ""))
        empty = empty and not rest
        previous = rest
    return parts


def join(lines: Sequence[str]) -> tuple[str, int]:
    """The line vim's J makes of these lines, and the index in it (in code points)
    where the cursor goes: where the last join happened."""
    out = lines[0]
    cursor = 0
    for line, (blanks, space) in zip(lines[1:], join_parts(lines), strict=True):
        cursor = len(out)
        out += space + line[blanks:]
    return out, cursor


def copy_chars(line: Line, col: int, count: int, other: Line, tabstop: int = 8) -> list[str]:
    return copy_with_cursor(line, col, count, other, tabstop)[0]


def copy_with_cursor(
    line: Line, col: int, count: int, other: Line, tabstop: int = 8
) -> tuple[list[str], int]:
    """Return the replacement text and cursor column for r Ctrl+E and r Ctrl+Y.

    If the cursor starts on a tab, Vim uses its last cell for the first copy.
    Each subsequent copy uses the first cell of the next character after the
    previous replacement. Once the other line ends, Vim leaves the text alone
    and advances one UTF-8 byte per remaining replacement.
    """
    chars = list(line[col : col + count])
    dest_start = screen_col(line[:col], col, tabstop) if other else 0
    source_col = source_start = 0
    for i, ch in enumerate(chars):
        target = dest_start
        if i == 0 and ch == "\t":
            target += width_at(ch, dest_start, tabstop) - 1
        if target < source_start:
            source_col = source_start = 0
        source_col, source_start = screen_index(other, target, tabstop, source_col, source_start)
        if source_col == len(other):
            bytes_left = len(chars) - i
            for index in range(i, len(chars)):
                bytes_left -= len(chars[index].encode("utf-8", "surrogatepass"))
                if bytes_left <= 0:
                    return chars, col + index
            break
        chars[i] = other[source_col]
        dest_start += width_at(chars[i], dest_start, tabstop)
    return chars, col + len(chars) - 1


def undo_cursor(lines: Sequence[Line], saved: Pos | None, first: int, last: int) -> Pos:
    """Where vim puts the cursor after an undo or redo (u_undoredo in vim's undo.c).

    saved: the cursor when the change was made, or None if unknown. first and last:
    the lines the undo or redo changed, as they are now. If the saved cursor is in or
    next to those lines, it goes back there. Otherwise it goes to the first changed
    line, on its first non-blank.
    """
    last_line = len(lines) - 1
    if saved is not None and first - 1 <= saved.line <= last + 1:
        line = saved.line
    else:
        line = first
        if saved is not None and saved.line + 1 == line and line > 0:
            # off by one line: back where the change was made (undoing an `o`)
            line = saved.line
    line = min(max(line, 0), last_line)
    text = lines[line]
    col = saved.col if saved is not None and saved.line == line else first_non_blank(text)
    return Pos(line, min(col, max(len(text) - 1, 0)))


def visual_start(anchor: Pos, cursor: Pos, linewise: bool) -> Pos:
    """Where an operator on a Visual selection starts: the cursor goes there after `y`,
    and `u` puts it back there.

    Part of a line: the start of the selection. Whole lines: the cursor if it's on a
    line above the other end, otherwise column 0 of the first line, like vim.
    """
    if not linewise:
        return min(anchor, cursor)
    if cursor.line < anchor.line:
        return cursor
    return Pos(anchor.line, 0)
