"""Regenerate the Rust, pydantic and Java types under types/ from the schemas.

    python tools/generate.py          # rewrite the generated files
    python tools/generate.py --check  # exit 1 if any generated file is stale

The generator owns codegen.OWNED_DIRS entirely: files there that it does not produce are deleted
(``--check`` reports them). Caches such as ``__pycache__`` are ignored.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import codegen

ROOT = Path(__file__).resolve().parent.parent


def ignored(path: Path) -> bool:
    return "__pycache__" in path.parts or path.suffix == ".pyc" or path.name == ".DS_Store"


def existing_files(root: Path) -> list[Path]:
    found: list[Path] = []
    for owned in codegen.OWNED_DIRS:
        directory = root / owned
        if directory.exists():
            found += [p.relative_to(root) for p in sorted(directory.rglob("*")) if p.is_file()]
    return [p for p in found if not ignored(p)]


def stale_files(root: Path, expected: dict[Path, str]) -> list[Path]:
    """Files under the owned directories that differ from *expected*, are missing or are extra."""
    stale = [
        path
        for path, content in expected.items()
        if not (root / path).is_file() or (root / path).read_text(encoding="utf-8") != content
    ]
    stale += [path for path in existing_files(root) if path not in expected]
    return stale


def write_files(root: Path, expected: dict[Path, str]) -> None:
    for path in existing_files(root):
        if path not in expected:
            (root / path).unlink()
    for path, content in expected.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.is_file() or target.read_text(encoding="utf-8") != content:
            target.write_text(content, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 if a generated file is stale; change nothing")
    args = parser.parse_args(argv)
    expected = codegen.generate(ROOT)
    stale = stale_files(ROOT, expected)
    if args.check:
        for path in stale:
            print(f"stale: {path}", file=sys.stderr)
        if stale:
            print("generated types are out of date; run `make generate`", file=sys.stderr)
        return 1 if stale else 0
    write_files(ROOT, expected)
    for path in stale:
        print(f"updated: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
