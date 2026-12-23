Run `uv run python scripts/record_vim.py` to record all case files. Pass file paths
to record specific files. The recorder needs Vim with `+eval` and a Unix terminal
for scrolling. Tests read the saved results, so CI does not need Vim.

Each file has a `vim` version and a `cases` list. Optional `defaults` supply fields
shared by every case in the file. Each case has:

- `id`: a unique test name.
- `group`: a category used to select cases for unit tests.
- `text`: the starting text.
- `cursor`: the starting `[line, column]`. Both start at zero. Columns count
  characters, not bytes.
- `keys`: Vim notation, such as `3w` or `ix<Esc>|u`. `|` separates undo steps.
- Optional `search`: literal `text`, `forward`, and `jump`. With `jump: false`,
  setting the pattern does not move the cursor before the keys run.
- Optional `height` and `top`: text rows in the fixed-size terminal and the first
  visible line. The terminal is 80 columns wide, with wrapping off.
- `expected`: the recorded `text`, `cursor`, and `register`. The register is
  `[text, linewise]`. Scrolling cases also record `top`.

The recorder rejects cases where Vim and side-vim split characters differently.
It checks the input, keys, search text and result. Accents, CJK and single emoji
work. Joined emoji and flags have separate Qt tests. Backspace cases also have
separate tests because Vim's default Insert-mode behavior differs.

Qt stops scrolling with the last line at the bottom. Vim can put it at the top.
The editor tests limit the expected top line to Qt's range. Cases that start
beyond that range run only in the scrolling unit tests.

## Vim 9.1 checks with two windows or a mode callback

The single-window recorder skips these checks. The Qt tests use results
from Vim 9.1.

### Undo in two windows

To reproduce `test_shared_undo_matches_vim_9_1` in Vim, follow these steps.

1. Open the four test lines and run `:split` to show the buffer in two windows.
2. In the first window, start in column four of the starting line. Type the
   preparation keys, return to that position and make the edit.
3. In the second window, undo the edit. Move to column one of the target
   line and make the same edit.
4. Return to the first window, undo and press `x`.

In all 120 cases, undo moved the cursor to the first character of the
target line and `x` deleted that character.

### Read-only buffer on leaving Visual mode

To reproduce `test_read_only_callback_allows_cleanup_and_yank`, run
`:autocmd ModeChanged v:n setlocal nomodifiable` in an interactive Vim session.
For each row, start on the first character of a fresh buffer containing
`abc`. Set the unnamed register to `keep`. Type the keys and check that
Vim has set `nomodifiable`. Run `:setlocal modifiable` before the final `x`.

| Keys | Cursor | Unnamed register | Text after `x` |
| --- | --- | --- | --- |
| `vl<Esc>` | `b` | `keep` | `ac` |
| `vly` | `a` | `ab` | `bc` |
