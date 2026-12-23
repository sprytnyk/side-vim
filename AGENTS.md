# side-vim development

## What to fix

Prioritize issues in this order.

1. Differences from Vim during everyday editing. Reproduce the same keys in
   Vim and side-vim. Check the text, cursor, register and undo behavior.
2. Data loss, crashes and freezes.
3. Problems in common Qt workflows, such as opening a document, updating
   highlighting or switching editors.
4. Slow editing, search or scrolling in large documents.

Start with a sequence a user can reproduce. Add a regression test for that
sequence. Wait for a real application to need unusual combinations of
callbacks, blocked signals and unfinished edits before supporting them.

Reconsider a fix only if it makes the code harder to maintain, breaks an
existing workflow or causes a measurable slowdown.

## Check performance

Compare the working tree with local `HEAD` or a specific local revision.

```sh
uv --no-cache run --offline --no-sync python -m scripts.dev_report
uv --no-cache run --offline --no-sync python -m scripts.dev_report --base v0.3.0 --samples 11
```

The report runs both versions offscreen with the same Python and Qt.
It shows median times. A positive change means the working tree took
longer. Repeat a suspected slowdown on an idle machine before acting on it.
