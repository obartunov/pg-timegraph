#!/usr/bin/env python3
"""Create the B03 graph and immutable predictions before any workload."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT))
from timegraph.adapters.pgkg_b03 import preregister  # noqa: E402
from timegraph.core import TimeGraph  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--install", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--database", type=Path, default=PROJECT / "demo/b03-timegraph.db")
    args = parser.parse_args()
    args.root = args.root.resolve()
    if (args.root / "preregistration.json").exists():
        raise RuntimeError("B03 is already preregistered; refusing to replace predictions")
    if args.database.exists():
        raise RuntimeError(f"refusing to overwrite database: {args.database}")
    args.database.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(PROJECT / "demo/b02-timegraph.db", args.database)
    graph = TimeGraph(args.database)
    result = preregister(graph, args.root, args.install, args.source)
    export = graph.store.export()
    (PROJECT / "demo/b03-preregistration-export.json").write_text(
        json.dumps(export, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
