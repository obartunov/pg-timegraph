#!/usr/bin/env python3
"""Collect exactly three mutant D05-V1 workloads after violation preregistration."""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT))
from timegraph.core import TimeGraph  # noqa: E402

_spec = importlib.util.spec_from_file_location("pgkg_d05_collector_for_violation", ROOT / "collect.py")
_collector = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_collector)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--install", type=Path, required=True)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--database", type=Path, default=PROJECT / "demo/d05-timegraph.db")
    parser.add_argument("--port", type=int, default=55440)
    args = parser.parse_args()
    args.root = ROOT
    args.runs_dir = ROOT / "evidence/violation-runs"
    args.install = args.install.resolve()
    args.workdir = args.workdir.resolve()
    args.workdir.mkdir(parents=True, exist_ok=True)
    protocol = json.loads((ROOT / "violation-protocol.json").read_text(encoding="utf-8"))
    prereg = json.loads((ROOT / "violation-preregistration.json").read_text(encoding="utf-8"))
    registration_path = ROOT / "violation-collection-registration.json"
    registration = json.loads(registration_path.read_text(encoding="utf-8")) if registration_path.is_file() else None
    expected = registration or prereg
    pool_path = ROOT / (registration["symbol_pool_path"] if registration else "symbol_pool.json")
    pool = json.loads(pool_path.read_text(encoding="utf-8"))
    if registration and registration["symbol_pool_sha256"] != _collector.sha256(pool_path):
        raise RuntimeError("mutant symbol pool differs from harness registration")
    if prereg["protocol_sha256"] != _collector.sha256(ROOT / "violation-protocol.json"): 
        raise RuntimeError("violation protocol differs from preregistration")
    if _collector.sha256(args.install / "bin/postgres") != prereg["build"]["binary_sha256"]:
        raise RuntimeError("mutant binary differs from violation preregistration")
    graph = TimeGraph(args.database)
    verification = graph.store.verify()
    if verification["head"] != expected["head"] or verification["commits"] != expected["commit_seq"]:
        raise RuntimeError("graph head differs from violation/harness preregistration; refusing mutant workloads")
    results = [_collector.collect_run(args, protocol, planned, pool) for planned in protocol["run_order"]]
    _collector.write_json(args.workdir / "last-violation-collection.json", results)
    return 0 if all(item["valid"] for item in results) else 2


if __name__ == "__main__":
    raise SystemExit(main())
