import argparse
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def _trace_case(case: dict) -> list[dict]:
    from qtkeys import case_editor, press

    from side_vim.notation import tokens

    with case_editor(case) as (editor, vim):
        signals = []
        vim.mode_changed.connect(lambda mode: signals.append(("mode", mode.value)))
        vim.pending_changed.connect(lambda keys: signals.append(("pending", keys)))
        steps = []
        for key in [None, *tokens(case["keys"].replace("|", "")), "u", "<C-r>"]:
            signals.clear()
            if key is not None:
                press(editor, key)
            cursor = editor.textCursor()
            document = editor.document()
            register = vim.registers.read()
            steps.append(
                {
                    "key": key,
                    "text": document.toRawText(),
                    "cursor": cursor.position(),
                    "anchor": cursor.anchor(),
                    "top": editor.firstVisibleBlock().blockNumber(),
                    "mode": vim.mode.value,
                    "signals": signals.copy(),
                    "register": (register.text, register.linewise),
                    "undo": document.availableUndoSteps(),
                    "redo": document.availableRedoSteps(),
                    "modified": document.isModified(),
                }
            )
        return steps


def replay() -> dict[str, list[dict]]:
    source = Path.cwd()
    tests = Path(__file__).resolve().parent.parent / "tests"
    sys.path[:0] = [str(source), str(tests)]

    from casefiles import load_cases
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication

    import side_vim

    if Path(side_vim.__file__).parent != source / "side_vim":
        raise RuntimeError(f"Failed to load side_vim from {source}")

    app = QApplication([])
    traces = {}
    errors = []
    sys.excepthook = lambda kind, error, trace: errors.append(error)
    try:
        for case in load_cases():
            traces[case["id"]] = _trace_case(case)
            app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            if errors:
                raise RuntimeError(case["id"]) from errors[0]
    finally:
        sys.excepthook = sys.__excepthook__
    return traces


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="HEAD")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(replay()))
        return

    from scripts.dev_report import ROOT, run_worker, snapshot

    with TemporaryDirectory() as directory:
        base = Path(directory)
        commit = snapshot(args.base, base)
        before = json.loads(run_worker(base, __file__))
        after = json.loads(run_worker(ROOT, __file__))
    if not before or before.keys() != after.keys():
        raise SystemExit("Missing or mismatched case IDs")
    failures = 0
    for name, steps in before.items():
        for index, (old, new) in enumerate(zip(steps, after[name], strict=True)):
            if old != new:
                fields = [key for key in old if old[key] != new[key]]
                where = f"key {index} ({old['key']})" if index else "initial state"
                print(f"{name}, {where}, changed {', '.join(fields)}")
                failures += 1
                break
    if failures:
        raise SystemExit(f"{failures} cases differed from {commit}")
    count = sum(len(steps) - 1 for steps in before.values())
    print(f"Matched {commit} across {len(before)} cases and {count} key presses.")


if __name__ == "__main__":
    main()
