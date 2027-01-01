"""Compare side-vim performance in the working tree and a local commit."""

import argparse
import io
import json
import subprocess
import sys
import tarfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parent.parent


def snapshot(revision: str, target: Path) -> str:
    commit = subprocess.check_output(
        ["git", "rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}"],
        cwd=ROOT,
        text=True,
    ).strip()
    data = subprocess.check_output(
        ["git", "archive", commit, "side_vim", "tests/qtkeys.py"], cwd=ROOT
    )
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        archive.extractall(target, filter="data")
    return commit[:10]


def measure(samples: int) -> dict[str, list[float]]:
    source = Path.cwd()
    sys.path[:0] = [str(source), str(source / "tests")]

    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QTextCharFormat, QTextCursor
    from PySide6.QtWidgets import QApplication, QPlainTextEdit
    from qtkeys import send

    import side_vim
    from side_vim import Mode, VimMode, split_clusters
    from side_vim.edits import copy_chars
    from side_vim.motions import Pos
    from side_vim.text import Lines

    if Path(side_vim.__file__).parent != source / "side_vim":
        raise RuntimeError(f"Failed to load side_vim from {source}")

    app = QApplication([])
    results = {}

    def time_case(
        name: str,
        action: Callable[[], object],
        *,
        prepare: Callable[[], None] | None = None,
        batch: int = 1,
    ) -> None:
        times = []
        for _ in range(samples + 1):
            if prepare:
                prepare()
            start = perf_counter_ns()
            for _ in range(batch):
                action()
            times.append((perf_counter_ns() - start) / batch)
        results[name] = times[1:]

    @contextmanager
    def editor(text: str, *, show: bool = True) -> Iterator[tuple[QPlainTextEdit, VimMode]]:
        widget = QPlainTextEdit()
        widget.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        widget.setPlainText(text)
        vim = VimMode(widget)
        if show:
            widget.show()
            app.processEvents()
        try:
            yield widget, vim
        finally:
            widget.close()
            widget.deleteLater()
            app.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    text = "text line\n" * 20_000
    with editor(text) as (e, vim):
        for keys, label in (
            ("ix<Esc>u", "Insert and undo"),
            ("3ix<Esc>u", "Counted insert and undo"),
            ("xu", "Delete and undo"),
        ):
            time_case(f"{label}, 20k lines", partial(send, e, keys))
            assert e.toPlainText() == text and vim.mode == Mode.NORMAL
        go_to_top = partial(send, e, "gg")
        time_case("Ctrl+D, 20k lines", partial(send, e, "<C-d>"), prepare=go_to_top)
        assert e.textCursor().blockNumber() > 0
        time_case("Select all, 20k lines", partial(send, e, "VG<Esc>"), prepare=go_to_top)
        assert vim.mode == Mode.NORMAL

    with editor(("abcdefghij" * 4 + "\n") * 10_000) as (e, vim):
        go_to_top = partial(send, e, "gg")
        find_next = partial(send, e, "n")
        for pattern, label, position in (("def", "Nearby match", 3), ("xyz", "No match", 0)):
            vim.set_search(pattern)
            time_case(f"{label}, 10k lines", find_next, prepare=go_to_top)
            assert e.textCursor().position() == position

    for count in (100, 50_000, 125_000):
        with editor(("0123456789" * 8 + "\n") * count) as (e, vim):
            time_case(f"Enter and exit Visual mode, {count:,} lines", partial(send, e, "v<Esc>"))
            assert vim.mode == Mode.NORMAL

    with editor(text, show=False) as (e, vim):
        cursor = QTextCursor(e.document())
        cursor.select(QTextCursor.SelectionType.Document)
        fmt = QTextCharFormat()

        def toggle_underline() -> None:
            fmt.setFontUnderline(not fmt.fontUnderline())

        time_case("Format 20k lines", lambda: cursor.mergeCharFormat(fmt), prepare=toggle_underline)

    with editor("abcdef", show=False) as (e, vim):
        cursor = QTextCursor(e.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)

        def small_edits() -> None:
            for _ in range(500):
                cursor.insertText("Z")
                cursor.deletePreviousChar()

        time_case("1,000 Qt edits", small_edits)
        assert e.toPlainText() == "abcdef"

    dest = tuple("z" * 500)
    other = tuple("abcdefghij" * 50)
    assert copy_chars(dest, 0, 500, other) == list(other)
    time_case("Copy 500 characters from adjacent line", lambda: copy_chars(dest, 0, 500, other))
    ascii_line = "0123456789" * 1_000
    time_case("Split 10k ASCII characters", lambda: split_clusters(ascii_line), batch=5)
    lines = Lines(["a😀e\u0301日" * 1_250])
    pos = Pos(0, 4_500)
    time_case("Cached UTF-16 round trip", lambda: lines.col_at(0, lines.offset(pos)), batch=10)
    return results


def run_worker(source: Path, script: str, *args: str) -> bytes:
    with TemporaryDirectory() as home:
        return subprocess.check_output(
            [sys.executable, "-I", "-B", script, "--worker", *args],
            cwd=source,
            env={
                "HOME": home,
                "XDG_RUNTIME_DIR": home,
                "XDG_CONFIG_HOME": home,
                "XDG_CACHE_HOME": home,
                "XDG_DATA_HOME": home,
                "QT_QPA_PLATFORM": "offscreen",
            },
        )


def run(source: Path, samples: int) -> dict[str, list[float]]:
    return json.loads(run_worker(source, __file__, "--samples", str(samples)))


def duration(ns: float) -> str:
    if ns < 1_000_000:
        return f"{ns / 1_000:.3f} µs"
    return f"{ns / 1_000_000:.3f} ms"


def compare(base: Path, commit: str, samples: int) -> None:
    second = samples // 2
    first = samples - second
    committed = run(base, first)
    working = run(ROOT, first)
    if second:
        for source, timings in ((ROOT, working), (base, committed)):
            for name, values in run(source, second).items():
                timings[name].extend(values)

    print(f"| Operation | {commit} | Working tree | Time change |")
    print("|---|---:|---:|---:|")
    for name, values in committed.items():
        before = median(values)
        after = median(working[name])
        change = (after - before) / before
        print(f"| {name} | {duration(before)} | {duration(after)} | {change:+.2%} |")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="HEAD", help="local revision to compare against (HEAD)")
    parser.add_argument("--samples", type=int, default=7, help="samples per case and revision (7)")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("--samples must be positive")
    if args.worker:
        print(json.dumps(measure(args.samples)))
        return
    try:
        with TemporaryDirectory(prefix="side-vim-report-") as directory:
            base = Path(directory)
            commit = snapshot(args.base, base)
            compare(base, commit, args.samples)
    except (OSError, subprocess.CalledProcessError, tarfile.TarError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
