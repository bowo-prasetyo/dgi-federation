"""Check that a refactoring only moved code between modules and classes.

Compares the given files at a base revision with the same files now, as syntax trees (``ast.dump``,
without line numbers). The units compared are the top-level statements and, inside each class, its
methods: a method may move from one class to another. Imports and module docstrings are left out,
since a move changes them (as are ``if TYPE_CHECKING:`` blocks of imports). Every unit before must
appear exactly as it was in one of the files now, and the files now may contain no other unit, except
those named with ``--allow-new``, which are listed for review. Comments and formatting are not compared; a moved
function's code, docstring, decorators and defaults are.

What is left of a class without its methods (its name, bases, docstring and class attributes) is
compared too. A move that changes it, as when methods move into a new class or a class takes a new
base, is listed for review, and passes only with ``--allow-class-changes``.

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
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _label(node: ast.AST, owner: str | None = None) -> str:
    if isinstance(node, (*FUNCTIONS, ast.ClassDef)):
        return f"{owner}.{node.name}" if owner else node.name
    return ast.unparse(node).splitlines()[0][:80]


def _imports_only(node: ast.AST) -> bool:
    """An ``if TYPE_CHECKING:`` block, or any ``if`` whose branches hold only imports."""
    return isinstance(node, ast.If) and all(isinstance(s, (ast.Import, ast.ImportFrom)) for s in node.body + node.orelse)


class _Absolute(ast.NodeTransformer):
    """Rewrites each relative import as the absolute one it resolves to from its file, so that code
    moved to another package compares equal only if its imports still name the same modules."""

    def __init__(self, package: str) -> None:
        self.package = package

    def visit_ImportFrom(self, node: ast.ImportFrom) -> ast.ImportFrom:
        if node.level:
            parts = self.package.split(".")
            base = parts[:len(parts) - (node.level - 1)] if node.level > 1 else parts
            module = ".".join(base + ([node.module] if node.module else []))
            return ast.ImportFrom(module=module, names=node.names, level=0)
        return node


def package_of(path: str) -> str:
    """The package a file's relative imports resolve against: its directory below ``src``."""
    parts = list(Path(path).with_suffix("").parts)
    parts = parts[parts.index("src") + 1:] if "src" in parts else parts
    return ".".join(parts[:-1])  # a module's package; for __init__.py, its own package


def statements(source: str, package: str = "") -> tuple[Counter, Counter]:
    """The units of a file (each top-level statement but imports and the docstring, with each
    class's methods counted on their own) and the shells of its classes (each class without its
    methods), as syntax trees."""
    body = _Absolute(package).visit(ast.parse(source)).body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
            and isinstance(body[0].value.value, str):
        body = body[1:]
    units: Counter = Counter()
    shells: Counter = Counter()
    for node in body:
        if isinstance(node, (ast.Import, ast.ImportFrom)) or _imports_only(node):
            continue
        if isinstance(node, ast.ClassDef):
            for member in node.body:
                if isinstance(member, FUNCTIONS):
                    dump = ast.dump(member)
                    LABELS.setdefault(dump, _label(member, node.name))
                    units[dump] += 1
            shell = ast.ClassDef(name=node.name, bases=node.bases, keywords=node.keywords,
                                 body=[m for m in node.body if not isinstance(m, FUNCTIONS)],
                                 decorator_list=node.decorator_list, type_params=getattr(node, "type_params", []))
            dump = ast.dump(shell)
            LABELS[dump] = f"class {node.name}"
            shells[dump] += 1
            continue
        dump = ast.dump(node)
        LABELS.setdefault(dump, _label(node))
        units[dump] += 1
    return units, shells


def _name(label: str) -> str:
    """The name a unit's label starts with: a function's or class's, or an assignment's target."""
    return label.removeprefix("class ").split(" = ")[0].split(".")[-1]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", required=True, help="the revision before the move, such as origin/main")
    parser.add_argument("--allow-class-changes", action="store_true",
                        help="pass even if a class's name, bases, docstring or class attributes changed")
    parser.add_argument("--allow-new", action="append", default=[], metavar="NAME",
                        help="pass even though a unit of this name is new (listed for review); may be repeated")
    parser.add_argument("files", nargs="+", help="every file code moved from or to")
    args = parser.parse_args(argv)
    before, after, shells_before, shells_after = Counter(), Counter(), Counter(), Counter()
    for f in args.files:
        old = subprocess.run(["git", "show", f"{args.base}:{f}"], capture_output=True, text=True, check=False)
        units, shells = statements(old.stdout if old.returncode == 0 else "", package_of(f))
        before += units
        shells_before += shells
        units, shells = statements(Path(f).read_text(), package_of(f))
        after += units
        shells_after += shells
    lost, added = before - after, after - before
    new = Counter({d: n for d, n in added.items() if _name(LABELS[d]) in args.allow_new})
    added -= new
    for dump in new:
        print(f"for review, new as allowed:  {LABELS[dump]}")
    for dump in lost:
        print(f"changed or removed: {LABELS[dump]}")
    for dump in added:
        print(f"changed or added:   {LABELS[dump]}")
    classes = sorted({LABELS[d] for d in (shells_before - shells_after) + (shells_after - shells_before)})
    for label in classes:
        print(f"for review, the class itself changed (name, bases, docstring or class attributes): {label}")
    moved = not lost and not added
    print(f"{sum(before.values())} units before, {sum(after.values())} after; "
          f"{'only moved' if moved else 'NOT only moved'}"
          + (f"; {len(classes)} class definitions changed" if classes else ""))
    return 0 if moved and (not classes or args.allow_class_changes) else 1


if __name__ == "__main__":
    sys.exit(main())
