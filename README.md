<p align="center">
  <img src="https://raw.githubusercontent.com/sprytnyk/side-vim/main/docs/keycap.svg" width="80" height="80" alt="">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/sprytnyk/side-vim/main/docs/wordmark-dark.svg">
    <img src="https://raw.githubusercontent.com/sprytnyk/side-vim/main/docs/wordmark.svg" height="80" alt="side-vim">
  </picture>
</p>

<h1 align="center">Add Vim keys to PySide6 editors</h1>

<p align="center">
  <a href="https://pypi.org/project/side-vim/"><img src="https://img.shields.io/pypi/v/side-vim?color=007ec6" alt="Latest version on PyPI"></a>
  <a href="#install"><img src="https://img.shields.io/badge/python-3.12%2B-6a737d" alt="Python 3.12+"></a>
  <a href="https://github.com/sprytnyk/side-vim/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-MIT-6a737d" alt="License: MIT"></a>
  <img src="https://img.shields.io/badge/AI-assisted-8250df" alt="AI-assisted">
  <img src="https://img.shields.io/badge/made_in-Ukraine-ffd700.svg?labelColor=0057b7" alt="Made in Ukraine">
  <br>
  <a href="https://github.com/sprytnyk/side-vim/actions/workflows/coverage.yml"><img src="https://img.shields.io/github/actions/workflow/status/sprytnyk/side-vim/coverage.yml?branch=main&amp;label=tests" alt="Test status"></a>
  <a href="https://github.com/sprytnyk/side-vim/actions/workflows/release.yml"><img src="https://img.shields.io/github/actions/workflow/status/sprytnyk/side-vim/release.yml?event=push&amp;label=PyPI%20release" alt="PyPI release status"></a>
  <a href="https://codecov.io/gh/sprytnyk/side-vim"><img src="https://codecov.io/gh/sprytnyk/side-vim/branch/main/graph/badge.svg" alt="Linux test coverage"></a>
</p>

Vim keys for PySide6's `QPlainTextEdit`. Attach `VimMode` to an existing editor
to add Normal, Insert, Visual and Visual Line modes.

![The demo in Visual mode, with text selected and the mode in the status bar](https://raw.githubusercontent.com/sprytnyk/side-vim/main/docs/demo.png)

## Install

Requires Python 3.12+ and PySide6 6.8+. The package installs PySide6-Essentials.

```sh
uv add side-vim
```

You can also download the wheel from the
[latest GitHub release](https://github.com/sprytnyk/side-vim/releases/latest).

<details>
<summary>Verify a download</summary>

Save `SHA256SUMS` and `SHA256SUMS.asc` from the same release beside the
wheel. With the signing key in your GnuPG keyring, run this command in
that directory using GNU `sha256sum`.

```sh
gpg --verify SHA256SUMS.asc SHA256SUMS && sha256sum --ignore-missing -c SHA256SUMS
```

</details>

To install the wheel, run `uv add /path/to/side_vim-X.Y.Z-py3-none-any.whl`
in your project directory. Use the actual path and version.

## Usage

```python
import sys

from PySide6.QtWidgets import QApplication, QPlainTextEdit

from side_vim import VimMode

app = QApplication(sys.argv)
editor = QPlainTextEdit("Try w, i, Esc, v and y.")
vim = VimMode(editor)
editor.setWindowTitle(vim.mode.value)
vim.mode_changed.connect(lambda mode: editor.setWindowTitle(mode.value))
editor.show()
sys.exit(app.exec())
```

Attach one `VimMode` per editor. It starts in Normal mode. Qt deletes it with
the editor. Run `python -m side_vim` to try the
[demo](https://github.com/sprytnyk/side-vim/blob/main/side_vim/__main__.py).

## Supported keys

| Action | Keys |
| --- | --- |
| Move | `h j k l`, `w b e`, `W B E`, `0 ^ $`, `gg G` |
| Insert | `i a I A o O` |
| Delete, change, yank | `d c y` with a motion, `dd cc yy`, `x D C` |
| Paste, join | `p P`, `J` |
| Replace a character | `r` followed by the new character |
| Switch case | `~` |
| Undo, redo | `u`, `Ctrl+R` |
| Select | `v` for characters, `V` for lines. Motions extend the selection. |
| Edit a selection | `d c y x p r ~`. Use `o` to switch ends. |
| Search | `/ ?` open the app's search. `n` repeats it and `N` reverses it. |
| Scroll a line | `Ctrl+E`, `Ctrl+Y` |
| Scroll half a screen | `Ctrl+D`, `Ctrl+U` |
| Scroll a screen | `Ctrl+F`, `Ctrl+B` |
| Return to Normal | `Esc`, `Ctrl+[` |
| Command line | `:` |
| Window command | `Ctrl+W` followed by a key |
| Spelling | `z=`, `]s [s`, `zg zG` |

Counts work with motions and edits. For example, `3w` moves three words,
`2dd` deletes two lines and `3ix<Esc>` inserts `xxx`.

If a count would produce more than 1,000,000 characters, side-vim skips
the repeated paste or inserts what you typed just once.

After `r`, press Enter for a line break, `Ctrl+E` to copy from below or
`Ctrl+Y` to copy from above. Use `Ctrl+V` for a literal key or a character
code such as `u20ac`. Use `Ctrl+K` for a
[digraph](https://vimhelp.org/digraph.txt.html), such as `e:` for ë. Esc cancels.

The app handles command line, window and spelling commands in Normal mode.
side-vim has no repeat (`.`), text objects, macros, marks, named registers or
block selection.

## App integration

Import `Mode` from `side_vim` to compare `vim.mode` with `Mode.NORMAL`,
`Mode.INSERT`, `Mode.VISUAL` or `Mode.VISUAL_LINE`.

| API | Behavior |
| --- | --- |
| `vim.mode_changed.connect(callback)` | Calls `callback(mode)` when the mode changes. |
| `vim.pending_changed.connect(callback)` | Calls `callback(text)` with pending keys such as `2d`, or `""` when done. |
| `vim.escape_hook = callback` | Calls `callback()` before handling Esc. Return `True` if the app handled the key. |
| `vim.search_hook = callback` | `/` calls `callback(True)`. `?` calls `callback(False)`. |
| `vim.command_hook = callback` | `:` calls `callback()`. |
| `vim.window_hook = callback` | `Ctrl+W` calls `callback(key)` with the next key. `h`, `Ctrl+H` and Left all give `"h"`. |
| `vim.spell_hook = callback` | Calls `callback(command, count)`, for example `("z=", None)` or `("]s", 2)`. |
| `vim.normal()` | Leave Insert or Visual mode as with Esc. |
| `vim.set_enabled(False)` | Restore the plain editor. Pass `True` to resume in Normal mode. Read the state with `vim.enabled`. |
| `vim.detach()` | Disconnect Vim permanently. Qt deletes the controller and caret on the next event loop pass. |

If a `mode_changed` callback switches documents, reloads the text or changes
the lines being edited, side-vim cancels the edit.

Moving focus to another widget clears pending keys. Opening a menu or switching
apps keeps them. Move focus before a hook returns so the new widget receives
any remaining text from the input method.

### Search

Use `search_hook` to open your search box. Call `vim.set_search("rent", forward=True)`
to jump to the next match. Search is literal, case-sensitive and wraps around.
Each editor saves its own search. Pass `""` to clear it.

In Insert mode or while disabled, `set_search` saves the search without moving
the cursor. To leave Insert mode and jump to a match, call `vim.normal()` first.

### Command line

Add `CommandLine` to your app's layout. Each callback gets the text after
the command name. The app handles saving, closing and errors.

```python
from side_vim import CommandLine

line = CommandLine()
layout.addWidget(line)
line.register("w", lambda args: save_current_sheet())
line.register("q", lambda args: window.close())
vim.command_hook = lambda: line.open(editor)
```

`open(origin)` clears the field. Enter and Esc return focus to `origin`.
An empty command does nothing. Unknown commands emit `line.unknown_command`
with the entered text. Registering a name again replaces its callback.
`line.unregister(name)` removes it. Vim ranges, abbreviations and command
history are unsupported.

### Sharing the unnamed register

By default, you can yank in one editor and paste in another in the same
process. To limit sharing to a group, give those editors the same store.

```python
from side_vim import Register, RegisterStore, VimMode

registers = RegisterStore()
left = VimMode(left_editor, registers=registers)
right = VimMode(right_editor, registers=registers)

left.registers.write(Register("one\n", linewise=True))
saved = right.registers.read()
assert saved.text == "one\n" and saved.linewise
```

By default, side-vim uses only the register. Set `vim.clipboard = True` on
an editor to write yanks, deletes and changes to both the register and the
system clipboard. Paste then reads the clipboard, even across separate stores.
Editors in the same app keep the selection type. For plain text copied
from another app, a final newline means whole lines.

Direct calls to `read()` and `write()` use the clipboard only if you pass
`clipboard=True` to the method.

## Differences from Vim

These differences apply to Vim 9.1 with its default settings.

- In Insert mode, Qt handles every key except Esc and `Ctrl+[`. Vim and
  the app share Qt's undo history.
- In Normal and Visual modes, supported Ctrl keys take priority over app
  shortcuts. Other Ctrl keys, PageUp, PageDown and function keys go to Qt.
  Cut, paste, `Ctrl+Backspace` and `Ctrl+Delete` do nothing.
- App shortcuts get Alt keys first, except after `r` or `Ctrl+W`. On macOS,
  Ctrl means physical Control. Command shortcuts stay with the app.
- In Normal mode, Esc goes to the app when no keys are pending. Unmapped
  keys never type text. A mouse drag starts Visual mode.
- Read-only editors allow movement, scrolling, selection, yank and search.
  They ignore edits, including `z=`.
- Outside Insert mode, Ukrainian letters work as the Latin keys in the same
  positions. For example, `ц` acts as `w`. Punctuation, `ґ` and the character
  after `r` stay as typed. Use the English layout for `/`. Set `vim.layout_map`
  to your own dictionary or use `None` to disable mapping. Each editor starts
  with a separate copy. To reset it, import `UKRAINIAN` from `side_vim` and
  set `vim.layout_map = UKRAINIAN.copy()`.
- Joined emoji and flags count as one character. `r Ctrl+E` and `r Ctrl+Y`
  copy combining accents with their letters. Apps can use `split_clusters`,
  `utf16_len` and `char_class` from `side_vim` for the same text handling.
- Qt cannot insert a literal carriage return. `r Ctrl+V Enter` and Visual
  `r Enter` leave the text and selection unchanged. An arrow key ends a
  partial `Ctrl+V` code without running the arrow command.
- `J` puts one space after a period. `j` and `k` keep the screen column
  across tabs and wide characters. They count a wrapped line once and use
  the editor's tab width.
- Qt stops scrolling when the last line reaches the bottom of the editor.
  `Ctrl+F` and `Ctrl+E` still move the cursor to the line Vim would choose.

## Develop

### Where to make a change

| Task | Start in `side_vim/` |
| --- | --- |
| Handle Qt events and app hooks | `vim.py` |
| Recognize commands and calculate motion ranges | `core/parser.py`, `core/motions.py` |
| Count characters and convert Qt positions | `text/lines.py` |
| Move, search or scroll | `services/navigation.py`, `editor/viewport.py` |
| Switch modes or run an operator | `services/modes.py`, `services/operators.py` |
| Plan and apply edits | `editor/editing.py`, `editor/repository.py` |
| Group typing and track undo steps | `editor/insert.py`, `editor/undo.py` |

### Check a change

```sh
uv --no-cache run --offline --no-sync python -m scripts.compare_behavior --base HEAD
uv --no-cache run --offline --no-sync python -m scripts.dev_report --samples 11
```

The first command replays the saved cases against both versions in offscreen
Qt. It compares the starting state and each key, then tries undo and redo.
For scroll cases that start beyond Qt's last full page, both versions start
on that last page. The scrolling unit tests check Vim's full range.
The second compares median timings for common operations.

### Other commands

```sh
uv sync --locked
make run       # Demo window
make check     # Ruff and pytest
make format    # Format Python
make record    # Record expected results using local Vim
make unicode   # Regenerate Vim character classes and widths
make digraphs  # Regenerate Vim digraphs
make mac-keys  # Key checks on a Mac
```

Tests run Qt offscreen and replay saved
[Vim cases](https://github.com/sprytnyk/side-vim/tree/main/tests/cases).
`make record` needs a local Vim. Recording scroll cases also requires a Unix
terminal.

On macOS, `make mac-keys` sends keystrokes to the demo. Install Ukrainian-PC,
start with the English (ABC) layout and avoid typing during the check.

See the [changelog](https://github.com/sprytnyk/side-vim/blob/main/CHANGELOG.md)
for changes in each version.
