#!/usr/bin/env python3
"""Independently recheck B03 evidence hashes, configuration, matrix and oracle output."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT))
sys.path.insert(0, str(ROOT))
from analysis import evaluate_files  # noqa: E402
from timegraph.adapters.pgkg_b03 import verify_evidence  # noqa: E402
from timegraph.core import TimeGraph  # noqa: E402


def main() -> int:
    graph = TimeGraph(PROJECT / "demo/b03-timegraph.db")
    report = json.loads((PROJECT / "demo/b03-report.json").read_text(encoding="utf-8"))
    prereg = json.loads((ROOT / "preregistration.json").read_text(encoding="utf-8"))
    protocol = json.loads((ROOT / "protocol.json").read_text(encoding="utf-8"))
    failures = []
    store = graph.store.verify()
    evidence = verify_evidence(graph, ROOT)
    if not evidence["valid"]:
        failures.append("evidence hash verification failed")
    evaluation = evaluate_files(ROOT / "evidence/runs", ROOT / "protocol.json")
    evaluation["protocol_sha256"] = hashlib.sha256((ROOT / "protocol.json").read_bytes()).hexdigest()
    if evaluation != report["evaluation"]:
        failures.append("recomputed frozen-oracle evaluation differs from report")
    base_dataset = json.loads((ROOT / "evidence/base/base-dataset.json").read_text())
    for planned in protocol["run_order"]:
        run_id = planned["run_id"]
        directory = ROOT / "evidence/runs" / run_id
        run = json.loads((directory / "run.json").read_text())
        rows = {row["name"]: row for row in json.loads((directory / "pg_settings-before.json").read_text())}
        settings = {name: row["setting"] for name, row in rows.items()}
        for key, expected in protocol["configurations"][planned["configuration"]].items():
            row = rows[key]
            actual = row["setting"]
            numeric_expected = expected[:-len(row["unit"])] if row.get("unit") and expected.endswith(row["unit"]) else expected
            try:
                matches = float(actual) == float(numeric_expected)
            except ValueError:
                matches = actual == expected
            if not matches:
                failures.append(f"{run_id}: effective {key}={actual!r} {row.get('unit') or ''}, expected {expected!r}")
        for key in ("fsync", "full_page_writes", "synchronous_commit", "autovacuum", "track_io_timing"):
            if settings.get(key) != protocol["fixed_configuration"][key]:
                failures.append(f"{run_id}: fixed GUC mismatch: {key}")
        if run["loaded_image"].get("exe_sha256") != prereg["build"].split(":", 1)[1]:
            failures.append(f"{run_id}: loaded executable mismatch")
        if json.loads((directory / "base-dataset.json").read_text()) != base_dataset:
            failures.append(f"{run_id}: base dataset mismatch")
        if run["workload"] != planned["workload"] or run["configuration"] != planned["configuration"]:
            failures.append(f"{run_id}: matrix identity mismatch")
    for name, identifier in prereg["predictions"].items():
        claim = graph.store.get(identifier)
        if claim["payload"]["statement"] != protocol["oracles"][name]["statement"]:
            failures.append(f"prediction statement changed: {name}")
        first_runtime = min(graph.store.get(item["runtime"])["commit_seq"] for item in report["import"]["observations"].values())
        if claim["commit_seq"] >= first_runtime:
            failures.append(f"prediction was not recorded before observations: {name}")
    result = {
        "schema": "pgkg-b03-independent-verification-v1",
        "valid": not failures, "failures": failures, "store": store, "evidence": evidence,
        "runs_checked": len(protocol["run_order"]), "oracle_recomputed": True,
        "prediction_order_checked": True,
        "limitations": ["This verifies internal evidence integrity and deterministic oracles, not statistical representativeness or production generalization."],
    }
    (ROOT / "independent-verification.json").write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
