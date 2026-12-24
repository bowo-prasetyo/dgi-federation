"""Check that a refactoring only moved code between modules.

Compares the top-level statements of the given files at a base revision with the same files now,
as syntax trees (``ast.dump``, without line numbers). Imports and module docstrings are left out,
since a move changes them. Every other statement before must appear exactly as it was in one of
the files now, and the files now may contain no other statement. Comments and formatting are not
compared; a moved function's code, docstring, decorators and defaults are.

    python scripts/check_move.py --base origin/main src/dgi/registry.py src/dgi/state.py src/dgi/operations.py

A file missing at the base revision counts as empty. Exits 0 if the code only moved, 1 if not.
"""

from __future__ import annotations

import argparse
import ast
import subprocess
import sys
from collections import Counter
from pathlib import Path

LABELS: dict[str, str] = {}


def statements(source: str) -> Counter:
    """Each top-level statement that is not an import or the docstring, as its syntax tree."""
    body = ast.parse(source).body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
            and isinstance(body[0].value.value, str):
        body = body[1:]
    out: Counter = Counter()
    for node in body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        dump = ast.dump(node)
        named = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        LABELS[dump] = node.name if named else ast.unparse(node).splitlines()[0][:80]
        out[dump] += 1
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", required=True, help="the revision before the move, such as origin/main")
    parser.add_argument("files", nargs="+", help="every file code moved from or to")
    args = parser.parse_args(argv)
    before, after = Counter(), Counter()
    for f in args.files:
        old = subprocess.run(["git", "show", f"{args.base}:{f}"], capture_output=True, text=True, check=False)
        before += statements(old.stdout if old.returncode == 0 else "")
        after += statements(Path(f).read_text())
    lost, added = before - after, after - before
    for dump in lost:
        print(f"changed or removed: {LABELS[dump]}")
    for dump in added:
        print(f"changed or added:   {LABELS[dump]}")
    print(f"{sum(before.values())} statements before, {sum(after.values())} after; "
          f"{'only moved' if not lost and not added else 'NOT only moved'}")
    return 0 if not lost and not added else 1


if __name__ == "__main__":
    sys.exit(main())
