from side_vim.core.motions import column_for, first_non_blank, move, screen_col
from side_vim.core.parser import Command
from side_vim.core.scroll import scroll
from side_vim.core.search import Pattern, search
from side_vim.editor.cursor import VISUAL_MODES, Cursor
from side_vim.editor.viewport import Viewport
from side_vim.mode import Mode
from side_vim.text import PARAGRAPH_SEPARATOR, Pos, split_clusters


class NavigationService:
    def __init__(self, cursor: Cursor, viewport: Viewport) -> None:
        self._cursor = cursor
        self._viewport = viewport
        self._search: tuple[Pattern, bool] | None = None
        self._scroll_amount: int | None = None

    def set_search(self, text: str, forward: bool) -> None:
        text = text.replace("\r\n", "\n").replace(PARAGRAPH_SEPARATOR, "\n")
        pattern = tuple(split_clusters(part) for part in text.split("\n"))
        self._search = (pattern, forward) if text else None
        if self._cursor.enabled and self._cursor.mode is not Mode.INSERT:
            self.search_next(Command("n"))

    def move(self, command: Command) -> None:
        assert command.motion is not None
        lines = self._cursor.lines()
        moved = move(
            lines,
            self._cursor.pos(lines),
            command.motion,
            command.count,
            want=self._cursor.wanted(),
            visual=self._cursor.mode in VISUAL_MODES,
            tabstop=self._cursor.tabstop(),
        )
        if moved is None:
            return
        self._cursor.go(lines, moved.pos)
        self._cursor.remember_column(moved.want)

    def search_next(self, command: Command) -> None:
        if self._search is None:
            return
        pattern, forward = self._search
        lines = self._cursor.lines()
        if command.name == "N":
            forward = not forward
        found = search(lines, self._cursor.pos(lines), pattern, forward, command.count)
        if found is None:
            return
        self._cursor.go(lines, found)
        self._cursor.forget_column()

    def scroll(self, command: Command) -> None:
        lines = self._cursor.lines()
        pos = self._cursor.pos(lines)
        top, height, max_top = self._viewport.view()
        scrolled = scroll(
            command.name,
            command.count,
            top=top,
            line=pos.line,
            height=height,
            lines=len(lines),
            max_top=max_top,
            amount=self._scroll_amount,
        )
        if scrolled is None:
            return
        self._scroll_amount = scrolled.amount
        want = self._cursor.wanted()
        self._viewport.scroll_to(scrolled.top)
        first, last, _ = self._viewport.visible()
        line = min(max(scrolled.line, first), last)
        visual = self._cursor.mode in VISUAL_MODES
        text = lines[line]
        if not scrolled.keep_column:
            self._cursor.go(lines, Pos(line, first_non_blank(text)))
            self._cursor.forget_column()
        elif line != pos.line:
            tabstop = self._cursor.tabstop()
            if want is None:
                want = screen_col(lines[pos.line], pos.col, tabstop)
            col = column_for(text, want, visual, tabstop)
            self._cursor.go(lines, Pos(line, col))
            self._cursor.remember_column(want)
