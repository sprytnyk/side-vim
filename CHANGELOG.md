# Changelog

## 0.4.3 - 2027-01-01

### Fixes

- Each editor gets its own copy of the default Ukrainian key map. Changing
  a binding in one editor no longer affects other editors, including ones
  opened later.
- `vim.detach()` disconnects the caret from editor updates. Qt deletes the
  caret and controller on the next pass through the event loop.

### Changes

- Separate Vim commands from Qt document edits. Move the distinction
  between an empty buffer and a single empty line into the undo history.
- Add a script to compare each keypress, undo and redo across revisions.
  The README explains how to run it and check editing performance.

## 0.4.2 - 2026-12-24

### Changes

- Split `VimMode` into smaller parts and group the code into `core`, `editor`
  and `text` packages. Existing imports and Vim key bindings stay the same.
- Mark `side_vim` as a first-party package in Ruff.

## 0.4.0 - 2026-12-23

### Features

- To share the unnamed register between selected editors, pass the same
  `RegisterStore` to each `VimMode(editor, registers=store)`. By default, all
  editors in the same process still share one register. Apps can read and
  write `Register` values directly.

### Fixes

- The clipboard now keeps the selection type even if another editor pastes
  immediately. A character selection can end in a newline without turning
  into a whole-line paste.
- Undo and redo now track edits from other editors that share the document.
  Updating syntax highlighting keeps the undo history and cursor position.
- Stop an edit if a Qt callback replaces the document, changes the text to
  edit or makes the editor read-only. Formatting alone no longer stops the edit.
- After `r Ctrl+E` or `r Ctrl+Y` copies past the end of a shorter line, the
  cursor now lands on the same character as in Vim.

### Changes

- Skip a repeated paste if the total would exceed 1,000,000 characters.
  If a repeated insert would exceed that limit, insert the text only once.
  The limit does not apply to single pastes.
- Search and scrolling now read only the lines they need. Entering Visual
  mode and starting an insert no longer require a copy of the whole document.

## 0.3.0 - 2026-11-29

### Features

- Add `CommandLine`, a widget the app puts in its layout. It passes each command
  to a callback the app registers and emits `unknown_command` for a name it
  doesn't know. Enter or Esc gives the focus back to the widget that opened it.
- In Normal mode, `:` calls a new `command_hook`, so the app can open its command
  line.
- Export `split_clusters`, `utf16_len` and `char_class`, so the app can split
  text into characters and words the same way the Vim keys do.
- The demo (`make run`) has a command line. `:set ro` and `:set noro` switch
  read-only mode, and `:q` closes the demo.

### Fixes

- Replacing the text with `setPlainText` during a Visual selection no longer loops
  until Python's recursion limit. Vim ends in Normal mode at the start of the new
  text.
- An input method can commit several characters at once. If a hook moves the
  focus partway through, the rest now goes to the new focus instead of running as
  Vim keys.

## 0.2.1 - 2026-11-15

### Fixes

- In Normal and Visual modes, Alt keys go to the app's shortcuts first, so
  `Alt+H` can open a Help menu, as in gvim with `winaltkeys=menu`. An Alt key
  that no shortcut uses still does nothing, and after `r` or `Ctrl+W` the next
  key is still side-vim's.

## 0.2.0 - 2026-11-15

### Highlights

- Add `r` to replace characters in Normal and Visual mode. After `r`, Enter,
  `Ctrl+E`, `Ctrl+Y`, `Ctrl+V` and `Ctrl+K` digraphs work as in Vim.
- Add `~` to switch case in Normal and Visual mode, with Vim's case rules.
- Pass `Ctrl+W` and the next key to a new `window_hook`, so an app can move the
  focus between its panels.
- Pass `z=`, `]s`, `[s`, `zg` and `zG` to a new `spell_hook`.

### Fixes

- Drop pending keys when the focus moves to another widget, so a click elsewhere
  no longer leaves an `r` or `2d` waiting.

## 0.1.1 - 2026-11-15

### Fixes

- Show the character on the Normal mode block cursor in the background colour, as
  Vim does, so dim text like comments stays readable.

### Changes

- Outside Insert mode the editor is in overwrite mode, so a click lands on the
  character under the mouse. The editor's own setting comes back in Insert mode
  and when Vim is off.
- Sign PEP 740 attestations for the files uploaded to PyPI.
- Attach the PyPI wheel to GitHub releases with signed checksums.

## 0.1.0 - 2026-11-15

### Highlights

- Add Normal, Insert, Visual and Visual Line modes to an existing `QPlainTextEdit`.
- Support motions, counts, editing, yank and paste, undo and redo, and scrolling.
- Provide search and Esc hooks, mode and pending-key signals, and `normal()`.
- Keep emoji and accented characters whole, support Ukrainian keyboard layouts,
  and allow movement, selection and yank in read-only editors.
- Include a demo app and tests against saved Vim results.

### Fixes

- Leave Insert mode safely after the app switches documents.
- Keep a document marked as saved when leaving Insert mode after a save.

### Changes

- Include a release skill for signed releases and PyPI publishing.
