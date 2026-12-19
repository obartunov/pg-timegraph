#!/usr/bin/env python3
"""Independently recompute D04 outcomes and verify graph/evidence identity."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from analysis import evaluate_files  # noqa: E402
from timegraph.adapters.pgkg_d04 import verify_evidence  # noqa: E402
from timegraph.core import TimeGraph  # noqa: E402

ROOT = Path(__file__).resolve().parent
DATABASE = PROJECT / "demo/d04-timegraph.db"
REPORT = PROJECT / "demo/d04-report.json"


def main() -> int:
    graph = TimeGraph(DATABASE)
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    prereg = json.loads((ROOT / "preregistration.json").read_text(encoding="utf-8"))
    protocol = json.loads((ROOT / "protocol.json").read_text(encoding="utf-8"))
    registration_path = ROOT / "collection-registration.json"
    registration = json.loads(registration_path.read_text(encoding="utf-8")) if registration_path.is_file() else None
    evaluation = evaluate_files(ROOT / "evidence/runs", ROOT / "protocol.json")
    evaluation["protocol_sha256"] = hashlib.sha256((ROOT / "protocol.json").read_bytes()).hexdigest()
    evidence = verify_evidence(graph, ROOT)
    store = graph.store.verify()
    commits = graph.store.export()["commits"]
    registration_commit_valid = registration is None or any(
        item["seq"] == registration["commit_seq"] and item["commit_hash"] == registration["head"]
        for item in commits
    )
    failed_attempts_valid = registration is None or all(
        graph.store.get(identifier)["payload"].get("target_workload_executed") is False
        for identifier in registration["failed_attempt_observations"].values()
    )
    checks = {
        "report_pass": report["status"].startswith("PASS"),
        "evaluation_recomputed_exactly": evaluation == report["evaluation"],
        "evidence": evidence,
        "store": store,
        "final_head_matches": store["head"] == report["verification"]["store"]["head"],
        "protocol_hash_matches": prereg["protocol_sha256"] == hashlib.sha256((ROOT / "protocol.json").read_bytes()).hexdigest(),
        "six_runs": len(report["runs"]) == 6,
        "invalid_runs_produce_unknown": all(run["valid"] for run in report["runs"]) or all(
            evaluation["predictions"][name]["status"] == "unknown_in"
            for name in ("retained-control", "invalidated-semantics", "obligation-candidate")
        ),
        "predictions_preregistered": all(graph.store.get(identifier)["payload"]["preregistered"] for identifier in prereg["predictions"].values()),
        "predictions_unchanged": all(
            graph.store.get(identifier)["payload"]["statement"] == protocol["predictions"][name]["statement"]
            for name, identifier in prereg["predictions"].items()
        ),
        "ordering": report["verification"]["prediction_observation_assessment_order_valid"],
        "harness_ordering": report["verification"]["harness_registration_order_valid"],
        "registration_commit_valid": registration_commit_valid,
        "failed_attempts_preserved_without_target_results": failed_attempts_valid,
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
