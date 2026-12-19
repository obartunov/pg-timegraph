#!/usr/bin/env python3
"""Create the D01 graph and predictions before any workload execution."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT))
from timegraph.adapters.pgkg_d01 import preregister  # noqa: E402
from timegraph.core import TimeGraph  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--intact-install", type=Path, required=True)
    parser.add_argument("--intact-source", type=Path, required=True)
    parser.add_argument("--mutant-install", type=Path, required=True)
    parser.add_argument("--mutant-source", type=Path, required=True)
    parser.add_argument("--database", type=Path, default=PROJECT / "demo/d01-timegraph.db")
    args = parser.parse_args()
    root = args.root.resolve()
    database = args.database.resolve()
    if database.exists() or (root / "preregistration.json").exists():
        raise RuntimeError("D01 preregistration already exists; refusing to overwrite it")
    graph = TimeGraph(database)
    result = preregister(
        graph, root, args.intact_install, args.intact_source,
        args.mutant_install, args.mutant_source,
    )
    export = graph.store.export()
    (PROJECT / "demo/d01-preregistration-export.json").write_text(
        json.dumps(export, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps({
        "head": result["head"], "commit_seq": result["commit_seq"],
        "protocol_sha256": result["protocol_sha256"], "predictions": result["predictions"],
        "builds": result["builds"], "runtime_observations_recorded": 0,
    }, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
