from collections.abc import Iterator
from contextlib import contextmanager

from PySide6.QtGui import QTextCursor

from side_vim.core.edits import Register, copy_with_cursor, join_parts, undo_cursor
from side_vim.core.motions import Range, first_non_blank, line_range, move, operator_range
from side_vim.core.parser import ABOVE, BELOW, LINE, LINE_BREAK, Command
from side_vim.editor.cursor import Cursor
from side_vim.editor.document import KEEP_ANCHOR, DocumentLines
from side_vim.editor.undo import UndoHistory, UndoStep
from side_vim.text import Pos, utf16_len
from side_vim.text.unicode import switch_case

MAX_REPEAT_CHARS = 1_000_000


def can_repeat(text: str, count: int) -> bool:
    return count == 1 or count * len(text) <= MAX_REPEAT_CHARS


def takes_nothing(r: Range, no_lines: bool) -> bool:
    """An empty character range or a buffer with no lines has nothing to delete.

    A line emptied by `x` still has a line break that `dd` can delete.
    """
    return no_lines or (not r.linewise and r.start == r.end)


class Edits:
    def __init__(self, cursor: Cursor, history: UndoHistory) -> None:
        self._cursor = cursor
        self._editor = cursor.editor
        self._history = history

    @contextmanager
    def _change(self, saved: Pos) -> Iterator[QTextCursor]:
        with (
            self._cursor.suspend_tracking(),
            self._history.change(self._editor.document(), saved) as edit,
        ):
            yield edit

    def undo(self, command: Command) -> None:
        with self._cursor.suspend_tracking():
            saved, changed = self._history.apply(
                self._editor.document(), command.count or 1, redo=command.name == "<C-r>"
            )
        lines = self._cursor.lines()
        if changed:
            first = lines.from_qt(min(start for start, _ in changed)).line
            last = lines.from_qt(max(end for _, end in changed)).line
            self._cursor.put(lines, undo_cursor(lines, saved, first, last))
        else:
            self._cursor.put(lines, self._cursor.pos(lines))

    def motion_range(self, command: Command) -> tuple[DocumentLines, Range, Pos] | None:
        assert command.motion is not None
        name = command.name
        lines = self._cursor.lines()
        pos = self._cursor.pos(lines)
        if command.motion == LINE:
            r = line_range(lines, pos, command.count)
            if r is None:
                return None
            # dd and cc go to the first non-blank of the last line first; vim's undo
            # remembers whichever of the two comes first
            end = Pos(r.end.line, first_non_blank(lines[r.end.line]))
            start = pos if name == "y" else min(pos, end)
        else:
            moved = move(
                lines,
                pos,
                command.motion,
                command.count,
                want=self._cursor.wanted(),
                op=name,
                tabstop=self._cursor.tabstop(),
            )
            if moved is None:
                return None
            r = operator_range(lines, pos, moved, name)
            start = min(pos, moved.pos)
        return lines, r, start

    def delete(self, lines: DocumentLines, r: Range, start: Pos) -> None:
        begin, end = lines.span(r)
        if r.linewise:
            if r.end.line < len(lines) - 1:
                end += 1
            else:
                begin = max(begin - 1, 0)
        every_line = r.linewise and r.start.line == 0 and r.end.line == len(lines) - 1
        document = self._editor.document()
        steps = document.availableUndoSteps()
        with self._change(start) as edit:
            edit.setPosition(begin)
            edit.setPosition(end, KEEP_ANCHOR)
            edit.removeSelectedText()
        if every_line:
            if document.availableUndoSteps() == steps:
                self._history.record(UndoStep(start, self._history.no_lines, in_qt=False))
            self._history.no_lines = True
        lines = self._cursor.lines()
        if r.linewise:
            line = min(r.start.line, len(lines) - 1)
            self._cursor.put(lines, Pos(line, first_non_blank(lines[line])))
        else:
            self._cursor.put(lines, r.start)

    def replace(self, command: Command) -> None:
        """r: count characters from the cursor become the character typed, and the
        cursor goes to the last one. A line break takes their place only once. With
        fewer characters left on the line, nothing happens. Otherwise it's an undo step,
        as in vim, even if the text stays the same."""
        char = command.key
        assert char is not None
        count = command.count or 1
        lines = self._cursor.lines()
        pos = self._cursor.pos(lines)
        # Qt turns a carriage return into a line break, so it can't go in
        if pos.col + count > len(lines[pos.line]) or char == "\r":
            return
        if char == LINE_BREAK:
            new = "\n"
            cursor = Pos(pos.line + 1, 0)
        elif char in (BELOW, ABOVE):
            line = pos.line + (1 if char == BELOW else -1)
            other = lines[line] if 0 <= line < len(lines) else ()
            copied, col = copy_with_cursor(
                lines[pos.line], pos.col, count, other, self._cursor.tabstop()
            )
            new = "".join(copied)
            cursor = Pos(pos.line, col)
        else:
            new = char * count
            cursor = Pos(pos.line, pos.col + count - 1)
        with self._change(pos) as edit:
            edit.setPosition(lines.to_qt(pos))
            edit.setPosition(lines.to_qt(Pos(pos.line, pos.col + count)), KEEP_ANCHOR)
            edit.insertText(new)
        self._cursor.put(self._cursor.lines(), cursor)

    def switch_case(self, command: Command) -> None:
        """~: count characters from the cursor switch case, up to the line end, and the
        cursor goes to the one after them. On an empty line nothing happens. Otherwise
        it's an undo step, as in vim, even if no character has a case."""
        lines = self._cursor.lines()
        pos = self._cursor.pos(lines)
        text = lines[pos.line]
        if not text:
            return
        end = min(pos.col + (command.count or 1), len(text))
        with self._change(pos) as edit:
            edit.setPosition(lines.to_qt(pos))
            edit.setPosition(lines.to_qt(Pos(pos.line, end)), KEEP_ANCHOR)
            edit.insertText("".join(map(switch_case, text[pos.col : end])))
        self._cursor.put(self._cursor.lines(), Pos(pos.line, end))

    def change_each_char(
        self, lines: DocumentLines, r: Range, start: Pos, char: str | None
    ) -> None:
        with self._change(start) as edit:
            for line in range(r.start.line, r.end.line + 1):
                first = 0 if r.linewise or line > r.start.line else r.start.col
                last = len(lines[line]) if r.linewise or line < r.end.line else r.end.col
                if first >= last:
                    continue
                edit.setPosition(lines.to_qt(Pos(line, first)))
                edit.setPosition(lines.to_qt(Pos(line, last)), KEEP_ANCHOR)
                if char is None:
                    edit.insertText("".join(map(switch_case, lines[line][first:last])))
                else:
                    edit.insertText(char * (last - first))
        self._cursor.put(self._cursor.lines(), start if char is None else r.start)

    def visual_paste(
        self,
        lines: DocumentLines,
        r: Range,
        start: Pos,
        register: Register,
        count: int,
        no_lines: bool,
    ) -> None:
        body = register.text.removesuffix("\n") if register.linewise else register.text
        begin, end = lines.span(r)
        with self._change(start) as edit:
            edit.setPosition(begin)
            edit.setPosition(end, KEEP_ANCHOR)
            if r.linewise:
                chunk = "\n".join([body] * count)
                line = r.start.line
            elif register.linewise:
                chunk = "\n" + "\n".join([body] * count) + ("" if no_lines else "\n")
                line = r.start.line + 1
            else:
                chunk = body * count
                line = None
            edit.insertText(chunk)
        self._after_paste(begin, chunk, line)

    def paste(self, register: Register, count: int, after: bool) -> None:
        lines = self._cursor.lines()
        pos = self._cursor.pos(lines)
        if register.linewise:
            body = register.text.removesuffix("\n")
            block = lines.document.findBlockByNumber(pos.line)
            if after:
                at = block.position() + block.length() - 1
                chunk = ("\n" + body) * count
                line = pos.line + 1
            else:
                at = block.position()
                chunk = (body + "\n") * count
                line = pos.line
        else:
            col = min(pos.col + 1, len(lines[pos.line])) if after else pos.col
            at = lines.to_qt(Pos(pos.line, col))
            chunk = register.text * count
            line = None
        with self._change(pos) as edit:
            edit.setPosition(at)
            edit.insertText(chunk)
        self._after_paste(at, chunk, line)

    def _after_paste(self, at: int, chunk: str, line: int | None) -> None:
        lines = self._cursor.lines()
        if line is not None:
            self._cursor.put(lines, Pos(line, first_non_blank(lines[line])))
        # on the last character pasted, or on the first if it was more than one line
        elif "\n" in chunk:
            self._cursor.put(lines, lines.from_qt(at))
        else:
            self._cursor.put(lines, lines.from_qt(at + utf16_len(chunk) - 1))

    def join(self, command: Command) -> None:
        lines = self._cursor.lines()
        pos = self._cursor.pos(lines)
        count = max(command.count or 2, 2)
        if pos.line + count > len(lines):
            if count == 2:
                return  # on the last line: nothing to join
            count = len(lines) - pos.line
            if count < 2:
                # vim "joins" the one line, which only moves the cursor
                self._cursor.put(lines, Pos(pos.line, 0))
                return
        raws = [lines.raw(i) for i in range(pos.line, pos.line + count)]
        parts = join_parts(raws)
        document = self._editor.document()
        last_break = document.findBlockByNumber(pos.line + count - 1).position() - 1
        removed = sum(1 + blanks - len(space) for blanks, space in parts[:-1])
        with self._change(pos) as edit:
            # from the last line up, so the lines above keep their positions
            for i in range(len(parts), 0, -1):
                blanks, space = parts[i - 1]
                block = document.findBlockByNumber(pos.line + i)
                edit.setPosition(block.position() - 1)
                edit.setPosition(block.position() + blanks, KEEP_ANCHOR)
                edit.removeSelectedText()
                if space:
                    edit.insertText(space)
        lines = self._cursor.lines()
        self._cursor.put(lines, lines.from_qt(last_break - removed))
