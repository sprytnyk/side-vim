from side_vim.core.edits import Register, copy_with_cursor, join_parts, undo_cursor
from side_vim.core.motions import first_non_blank
from side_vim.core.parser import ABOVE, BELOW, LINE_BREAK, Command
from side_vim.editor.cursor import Cursor
from side_vim.editor.document import EditRange
from side_vim.editor.repository import DocumentRepository
from side_vim.text import Pos, utf16_len
from side_vim.text.unicode import switch_case

MAX_REPEAT_CHARS = 1_000_000


def can_repeat(text: str, count: int) -> bool:
    return count == 1 or count * len(text) <= MAX_REPEAT_CHARS


class Edits:
    def __init__(self, cursor: Cursor, document: DocumentRepository) -> None:
        self._cursor = cursor
        self._document = document

    def takes_nothing(self, target: EditRange) -> bool:
        r = target.span
        return self._document.has_no_lines(target.lines) or (not r.linewise and r.start == r.end)

    def undo(self, command: Command) -> None:
        saved, changed = self._document.undo(command.count or 1, redo=command.name == "<C-r>")
        lines = self._cursor.lines()
        if changed:
            first = lines.from_qt(min(start for start, _ in changed)).line
            last = lines.from_qt(max(end for _, end in changed)).line
            self._cursor.put(lines, undo_cursor(lines, saved, first, last))
        else:
            self._cursor.put(lines, self._cursor.pos(lines))

    def delete(self, target: EditRange) -> None:
        r = target.span
        self._document.delete(target)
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
        end = lines.to_qt(Pos(pos.line, pos.col + count))
        self._document.replace(pos, lines.to_qt(pos), end, new)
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
        new = "".join(map(switch_case, text[pos.col : end]))
        self._document.replace(pos, lines.to_qt(pos), lines.to_qt(Pos(pos.line, end)), new)
        self._cursor.put(self._cursor.lines(), Pos(pos.line, end))

    def change_each_char(self, target: EditRange, char: str | None) -> None:
        lines, r, start = target

        changes = []
        for line in range(r.start.line, r.end.line + 1):
            first = 0 if r.linewise or line > r.start.line else r.start.col
            last = len(lines[line]) if r.linewise or line < r.end.line else r.end.col
            if first >= last:
                continue
            if char is None:
                text = "".join(map(switch_case, lines[line][first:last]))
            else:
                text = char * (last - first)
            changes.append((lines.to_qt(Pos(line, first)), lines.to_qt(Pos(line, last)), text))

        self._document.replace_many(start, changes)
        self._cursor.put(self._cursor.lines(), start if char is None else r.start)

    def visual_paste(self, target: EditRange, register: Register, count: int) -> None:
        lines, r, start = target
        body = register.text.removesuffix("\n") if register.linewise else register.text
        begin, end = lines.span(r)
        if r.linewise:
            chunk = "\n".join([body] * count)
            line = r.start.line
        elif register.linewise:
            no_lines = self._document.has_no_lines(lines)
            chunk = "\n" + "\n".join([body] * count) + ("" if no_lines else "\n")
            line = r.start.line + 1
        else:
            chunk = body * count
            line = None
        self._document.replace(start, begin, end, chunk)
        self._after_paste(begin, chunk, line)

    def paste(self, register: Register, count: int, after: bool) -> None:
        lines = self._cursor.lines()
        pos = self._cursor.pos(lines)
        if register.linewise:
            body = register.text.removesuffix("\n")
            begin, end = lines.bounds(pos.line)
            if after:
                at = end
                chunk = ("\n" + body) * count
                line = pos.line + 1
            else:
                at = begin
                chunk = (body + "\n") * count
                line = pos.line
        else:
            col = min(pos.col + 1, len(lines[pos.line])) if after else pos.col
            at = lines.to_qt(Pos(pos.line, col))
            chunk = register.text * count
            line = None
        self._document.replace(pos, at, at, chunk)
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
        at = self._document.join(pos, join_parts(raws))
        lines = self._cursor.lines()
        self._cursor.put(lines, lines.from_qt(at))
