#!/usr/bin/env python3
"""Create the D05 graph and semantic predictions before workload execution."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT))
from timegraph.adapters.pgkg_d05 import preregister  # noqa: E402
from timegraph.core import TimeGraph  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--install", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--database", type=Path, default=PROJECT / "demo/d05-timegraph.db")
    args = parser.parse_args()
    root = args.root.resolve()
    database = args.database.resolve()
    if database.exists() or (root / "preregistration.json").exists():
        raise RuntimeError("D05 preregistration already exists; refusing to overwrite it")
    graph = TimeGraph(database)
    result = preregister(graph, root, args.install, args.source)
    export = graph.store.export()
    (PROJECT / "demo/d05-preregistration-export.json").write_text(
        json.dumps(export, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    summary = graph.store.summary()
    if summary["object_kinds"].get("Observation", 0) != 0:
        raise RuntimeError("preregistration contains runtime observations")
    print(json.dumps({
        "head": result["head"], "commit_seq": result["commit_seq"],
        "protocol_sha256": result["protocol_sha256"],
        "symbol_pool_sha256": result["symbol_pool_sha256"],
        "symbol_targets": json.loads((root / "symbol_pool.json").read_text(encoding="utf-8"))["target_count"],
        "predictions": result["predictions"], "runtime_observations_recorded": 0,
        "mechanism_named": False,
    }, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
