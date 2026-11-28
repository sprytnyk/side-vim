# Changelog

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
