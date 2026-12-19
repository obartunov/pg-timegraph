#!/usr/bin/env python3
"""Independently verify D05-V1 raw mutant evidence and necessity assessment."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT))
sys.path.insert(0, str(ROOT))
from analysis_violation import evaluate_files  # noqa: E402
from timegraph.adapters.pgkg_d05 import verify_evidence  # noqa: E402
from timegraph.core import TimeGraph  # noqa: E402
from verify import verify_raw_run  # noqa: E402


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    graph = TimeGraph(PROJECT / "demo/d05-timegraph.db")
    report = load(PROJECT / "demo/d05-violation-report.json")
    semantic = load(PROJECT / "demo/d05-report.json")
    prereg = load(ROOT / "violation-preregistration.json")
    protocol = load(ROOT / "violation-protocol.json")
    registration_path = ROOT / "violation-collection-registration.json"
    registration = load(registration_path) if registration_path.is_file() else None
    pool_path = ROOT / (registration["symbol_pool_path"] if registration else "symbol_pool.json")
    pool = load(pool_path)
    evaluation = evaluate_files(ROOT)
    evaluation["protocol_sha256"] = sha256(ROOT / "violation-protocol.json")
    evidence = verify_evidence(graph, ROOT)
    store = graph.store.verify()
    raw_runs = {
        planned["run_id"]: verify_raw_run(ROOT / "evidence/violation-runs" / planned["run_id"], planned, prereg, pool)
        for planned in protocol["run_order"]
    }
    prereg_export = load(PROJECT / "demo/d05-violation-preregistration-export.json")
    no_mutant_observations = not any(
        obj["kind"] == "Observation" and str(obj["id"]).startswith("observation:pgkg-d05:mutant:")
        for obj in prereg_export["objects"]
    )
    registration_commit_valid = registration is None or any(
        item["seq"] == registration["commit_seq"] and item["commit_hash"] == registration["head"]
        for item in graph.store.export()["commits"]
    )
    failed_attempts_preserved = registration is None or all(
        graph.store.get(identifier)["payload"].get("valid") is False
        and graph.store.get(identifier)["payload"].get("target_workload_executed") is True
        and graph.store.get(identifier)["payload"].get("sql_semantic_result") is False
        for identifier in registration["failed_attempt_observations"].values()
    )
    checks = {
        "report_pass": report["status"].startswith("PASS"),
        "evaluation_recomputed_exactly": evaluation == report["evaluation"],
        "raw_mutant_consistency": all(item["valid"] for item in raw_runs.values()),
        "evidence": evidence, "store": store,
        "final_head_matches": store["head"] == report["verification"]["store"]["head"],
        "protocol_hash_matches": prereg["protocol_sha256"] == sha256(ROOT / "violation-protocol.json"),
        "initial_intact_pool_hash_preserved": semantic["preregistration"]["symbol_pool_sha256"] == sha256(ROOT / "symbol_pool.json"),
        "active_mutant_pool_hash_matches": registration is None or registration["symbol_pool_sha256"] == sha256(pool_path),
        "three_mutant_runs": len(report["runs"]) == 3 and set(raw_runs) == {item["run_id"] for item in protocol["run_order"]},
        "invalid_runs_produce_unknown": all(run["valid"] for run in report["runs"]) or all(
            value["status"] == "unknown_in" for value in evaluation["predictions"].values()
        ) and evaluation["candidate_necessity"]["status"] == "unknown_in",
        "predictions_preregistered": all(graph.store.get(identifier)["payload"]["preregistered"] for identifier in prereg["predictions"].values()),
        "predictions_unchanged": all(
            graph.store.get(identifier)["payload"]["statement"] == protocol["predictions"][name]["statement"]
            for name, identifier in prereg["predictions"].items()
        ),
        "candidate_claim_unchanged": graph.store.get(prereg["candidate_claim"])["commit_seq"] < prereg["commit_seq"],
        "ordering": report["verification"]["prediction_observation_assessment_order_valid"],
        "harness_ordering": report["verification"]["harness_registration_order_valid"],
        "registration_commit_valid": registration_commit_valid,
        "failed_attempts_preserved_without_sql_semantics": failed_attempts_preserved,
        "no_mutant_observations_at_prereg": no_mutant_observations and report["verification"]["no_mutant_observations_at_prereg"],
        "intact_semantic_head_preserved": any(item["commit_hash"] == semantic["verification"]["store"]["head"] for item in graph.store.export()["commits"]),
        "candidate_status_matches_oracle": graph.store.get(report["knowledge"]["candidate_assessment"])["payload"]["status"] == evaluation["candidate_necessity"]["status"],
        "no_open_world_claim": report["scope"]["automatic_open_world_discovery"] is False,
        "no_universal_proof_claim": report["scope"]["universal_necessity_proof"] is False,
        "bounded_trace": report["scope"]["whole_system_trace"] is False,
    }
    valid = all(value if isinstance(value, bool) else value["valid"] for value in checks.values())
    output = {"valid": valid, "checks": checks, "raw_runs": raw_runs,
              "statuses": {name: value["status"] for name, value in evaluation["predictions"].items()},
              "candidate_necessity": evaluation["candidate_necessity"]["status"]}
    text = json.dumps(output, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    (ROOT / "violation-independent-verification.json").write_text(text, encoding="utf-8")
    print(text, end="")
    return 0 if valid else 1


if __name__ == "__main__":
    raise SystemExit(main())
