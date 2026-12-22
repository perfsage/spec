"""Copy Run Context into the schemas that embed it, so every schema stays self-contained.

Run Context is the source of truth. ``schemas/ingest/0.schema.json`` (the header's ``run``) and
``schemas/loadtest-start/0.schema.json`` (the request body) carry an exact copy in
``$defs.run_context`` plus Run Context's own ``$defs``. Run this after changing Run Context;
``--check`` exits 1 when a copy is stale.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SOURCE = Path("schemas/run-context/1.0.schema.json")
EMBEDDERS = (Path("schemas/ingest/0.schema.json"), Path("schemas/loadtest-start/0.schema.json"))


def load_object(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a JSON object at the top level, got {type(data).__name__}")
    return data


def render(schema: dict[str, Any]) -> str:
    return json.dumps(schema, indent=2, ensure_ascii=False) + "\n"


def embed(run_context: dict[str, Any], schema: dict[str, Any], path: Path) -> dict[str, Any]:
    """*schema* with ``$defs.run_context`` and Run Context's ``$defs`` replaced by fresh copies."""
    defs = schema.get("$defs")
    if not isinstance(defs, dict):
        raise ValueError(f"{path}: an embedding schema needs a $defs object")
    body = {k: v for k, v in run_context.items() if k not in ("$schema", "$id", "$defs")}
    updated = dict(defs)
    updated["run_context"] = body
    for name, definition in run_context["$defs"].items():
        if name in defs and name not in ("date_time", "nullable_date_time", "load_profile"):
            raise ValueError(f"{path}: $defs.{name} would be overwritten by Run Context's definition")
        updated[name] = definition
    return {**schema, "$defs": updated}


def sync(root: Path, check: bool) -> list[Path]:
    """Rewrite (or, with *check*, only compare) every embedding schema; returns the stale ones."""
    run_context = load_object(root / SOURCE)
    stale: list[Path] = []
    for relative in EMBEDDERS:
        path = root / relative
        current = path.read_text(encoding="utf-8")
        expected = render(embed(run_context, load_object(path), relative))
        if current != expected:
            stale.append(relative)
            if not check:
                path.write_text(expected, encoding="utf-8")
    return stale


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 if a copy is stale; change nothing")
    parser.add_argument("--root", type=Path, default=ROOT, help="repository root (default: this checkout)")
    args = parser.parse_args(argv)
    stale = sync(args.root, args.check)
    for path in stale:
        verb = "stale" if args.check else "updated"
        print(f"{verb}: {path}", file=sys.stderr if args.check else sys.stdout)
    return 1 if args.check and stale else 0


if __name__ == "__main__":
    raise SystemExit(main())
