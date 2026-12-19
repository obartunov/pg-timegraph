#!/usr/bin/env python3
"""Independently recompute D01 outcomes and verify graph/evidence identity."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from analysis import evaluate_files  # noqa: E402
from timegraph.adapters.pgkg_d01 import verify_evidence  # noqa: E402
from timegraph.core import TimeGraph  # noqa: E402

ROOT = Path(__file__).resolve().parent
DATABASE = PROJECT / "demo/d01-timegraph.db"
REPORT = PROJECT / "demo/d01-report.json"


def main() -> int:
    graph = TimeGraph(DATABASE)
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    prereg = json.loads((ROOT / "preregistration.json").read_text(encoding="utf-8"))
    protocol = json.loads((ROOT / "protocol.json").read_text(encoding="utf-8"))
    evaluation = evaluate_files(ROOT / "evidence/runs", ROOT / "protocol.json")
    evaluation["protocol_sha256"] = hashlib.sha256((ROOT / "protocol.json").read_bytes()).hexdigest()
    evidence = verify_evidence(graph, ROOT)
    store = graph.store.verify()
    checks = {
        "report_pass": report["status"].startswith("PASS"),
        "evaluation_recomputed_exactly": evaluation == report["evaluation"],
        "evidence": evidence,
        "store": store,
        "final_head_matches": store["head"] == report["verification"]["store"]["head"],
        "protocol_hash_matches": prereg["protocol_sha256"] == hashlib.sha256((ROOT / "protocol.json").read_bytes()).hexdigest(),
        "six_runs": len(report["runs"]) == 6,
        "all_runs_valid": all(run["valid"] for run in report["runs"]),
        "predictions_preregistered": all(graph.store.get(identifier)["payload"]["preregistered"] for identifier in prereg["predictions"].values()),
        "predictions_unchanged": all(
            graph.store.get(identifier)["payload"]["statement"] == protocol["predictions"][name]["statement"]
            for name, identifier in prereg["predictions"].items()
        ),
        "ordering": report["verification"]["prediction_observation_assessment_order_valid"],
        "no_open_world_claim": report["scope"]["automatic_open_world_discovery"] is False,
        "calibration_not_new_mechanism": report["scope"]["newly_discovered_postgresql_mechanism"] is False,
    }
    valid = all(value if isinstance(value, bool) else value["valid"] for value in checks.values())
    output = {"valid": valid, "checks": checks, "statuses": {name: value["status"] for name, value in evaluation["predictions"].items()}}
    text = json.dumps(output, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    (ROOT / "independent-verification.json").write_text(text, encoding="utf-8")
    print(text, end="")
    return 0 if valid else 1


if __name__ == "__main__":
    raise SystemExit(main())
