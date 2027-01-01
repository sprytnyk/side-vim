from side_vim.core.edits import Register
from side_vim.core.motions import (
    first_non_blank,
    line_range,
    move,
    operator_range,
    range_text,
)
from side_vim.core.parser import LINE, Command
from side_vim.editor.cursor import VISUAL_MODES, Cursor
from side_vim.editor.document import EditRange
from side_vim.editor.editing import Edits, can_repeat
from side_vim.editor.registers import RegisterStore
from side_vim.services.modes import ModeService
from side_vim.text import Pos


class OperatorService:
    def __init__(
        self, cursor: Cursor, modes: ModeService, edits: Edits, registers: RegisterStore
    ) -> None:
        self._cursor = cursor
        self._modes = modes
        self._edits = edits
        self.registers = registers
        self.clipboard = False

    def _motion_range(self, command: Command) -> EditRange | None:
        assert command.motion is not None
        name = command.name
        lines = self._cursor.lines()
        pos = self._cursor.pos(lines)
        if command.motion == LINE:
            r = line_range(lines, pos, command.count)
            if r is None:
                return None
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
        return EditRange(lines, r, start)

    def operate(self, command: Command) -> None:
        name = command.name
        visual = self._cursor.mode in VISUAL_MODES
        target = self._modes.leave_visual(command) if visual else self._motion_range(command)
        if target is None:
            return
        empty = self._edits.takes_nothing(target)
        if name == "c":
            self._modes.start_change(target, empty=empty, store=self._store)
        elif name == "y":
            if not self._store(target, yank=True):
                return
            self._cursor.put(target.lines, target.start)
            self._cursor.forget_column()
        elif name == "d":
            if empty and visual:
                self._cursor.put(target.lines, target.start)
            elif not empty and self._store(target):
                self._edits.delete(target)

    def change_each_char(self, command: Command) -> None:
        char = command.key
        if char == "\r":
            return
        target = self._modes.leave_visual(command)
        if target is not None:
            self._edits.change_each_char(target, char)

    def paste(self, command: Command) -> None:
        visual = self._cursor.mode in VISUAL_MODES
        count = command.count or 1
        register = self.registers.read(clipboard=self.clipboard)
        if not can_repeat(register.text, count):
            return
        if visual:
            self._paste_over_selection(command, register, count)
        elif register.text:
            self._edits.paste(register, count, command.name == "p")

    def _paste_over_selection(self, command: Command, register: Register, count: int) -> None:
        """p in Visual mode: the register's text takes the selection's place, and the
        selection goes into the register. Whole lines put in part of a line go on lines
        of their own; part of a line put over whole lines becomes a line."""
        target = self._modes.leave_visual(command)
        if target is None:
            return
        empty = self._edits.takes_nothing(target)
        if not empty and not self._store(target):
            return
        if register.text:
            self._edits.visual_paste(target, register, count)
        elif not empty:
            self._edits.delete(target)

    def _store(self, edit: EditRange, *, yank: bool = False) -> bool:
        value = Register(range_text(edit.lines, edit.span), edit.span.linewise)
        if not self.clipboard:
            self.registers.write(value)
            return True
        mode = self._cursor.mode
        target = self._modes.target(edit.span)
        self.registers.write(value, clipboard=True)
        return self._modes.can_continue(mode, target) and (yank or not self._cursor.read_only())
