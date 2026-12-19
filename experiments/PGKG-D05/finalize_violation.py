#!/usr/bin/env python3
"""Import D05-V1 mutant observations and assess the registered candidate."""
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
from timegraph.adapters.pgkg_d05_violation import assess_predictions, import_observations  # noqa: E402
from timegraph.core import TimeGraph  # noqa: E402


def write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main() -> int:
    graph = TimeGraph(PROJECT / "demo/d05-timegraph.db")
    prereg = json.loads((ROOT / "violation-preregistration.json").read_text(encoding="utf-8"))
    semantic = json.loads((PROJECT / "demo/d05-report.json").read_text(encoding="utf-8"))
    protocol = json.loads((ROOT / "violation-protocol.json").read_text(encoding="utf-8"))
    registration_path = ROOT / "violation-collection-registration.json"
    registration = json.loads(registration_path.read_text(encoding="utf-8")) if registration_path.is_file() else None
    expected_head = registration["head"] if registration else prereg["head"]
    if graph.store.verify()["head"] != expected_head:
        raise RuntimeError("mutant observations were already imported or graph head differs from violation/harness preregistration")
    evaluation = evaluate_files(ROOT)
    evaluation["protocol_sha256"] = hashlib.sha256((ROOT / "violation-protocol.json").read_bytes()).hexdigest()
    write_json(ROOT / "violation-evaluation.json", evaluation)
    imported = import_observations(graph, ROOT, prereg)
    knowledge = assess_predictions(graph, ROOT, prereg, imported, evaluation, semantic)
    store = graph.store.verify()
    evidence = verify_evidence(graph, ROOT)
    predictions_unchanged = all(
        graph.store.get(identifier)["payload"]["statement"] == protocol["predictions"][name]["statement"]
        and graph.store.get(identifier)["payload"]["preregistered"] is True
        for name, identifier in prereg["predictions"].items()
    )
    prediction_commits = [graph.store.get(identifier)["commit_seq"] for identifier in prereg["predictions"].values()]
    observation_commits = [graph.store.get(item["runtime"])["commit_seq"] for item in imported["observations"].values()]
    assessment_ids = [*knowledge["assessments"].values(), knowledge["candidate_assessment"]]
    assessment_commits = [graph.store.get(identifier)["commit_seq"] for identifier in assessment_ids]
    order_valid = max(prediction_commits) < min(observation_commits) < min(assessment_commits)
    if registration is None:
        harness_order_valid = True
    elif "harness_commit_seq" in registration:
        harness_order_valid = registration["harness_commit_seq"] < max(prediction_commits) < min(observation_commits)
    else:
        harness_order_valid = max(prediction_commits) < registration["commit_seq"] < min(observation_commits)
    prereg_export = json.loads((PROJECT / "demo/d05-violation-preregistration-export.json").read_text(encoding="utf-8"))
    no_mutant_observations_at_prereg = not any(
        obj["kind"] == "Observation" and str(obj["id"]).startswith("observation:pgkg-d05:mutant:")
        for obj in prereg_export["objects"]
    )
    runs = [json.loads((ROOT / "evidence/violation-runs" / item["run_id"] / "run.json").read_text(encoding="utf-8")) for item in protocol["run_order"]]
    all_runs_valid = all(run["valid"] for run in runs)
    verified = store["valid"] and evidence["valid"] and predictions_unchanged and order_valid and harness_order_valid and no_mutant_observations_at_prereg
    report = {
        "schema": "pgkg-d05-violation-report-v1",
        "status": "PASS — mutant evidence and frozen-oracle evaluation verified" if verified else "FAIL",
        "scope": {
            "experiment": protocol["experiment"], "base_source_commit": protocol["source"]["commit"],
            "intact_semantic_head": protocol["intact_semantic_head"], "candidate_head": protocol["candidate_head"],
            "mutant_build": prereg["build"], "automatic_open_world_discovery": False,
            "blinding_executed": False, "newly_discovered_postgresql_mechanism": False,
            "whole_system_trace": False, "mutant_sql_executed": len(runs) == 3 and all(run["loaded_image"] for run in runs),
            "synthetic_violation_executed": len(runs) == 3,
            "failed_attempts_before_valid_matrix": (len(registration["failed_attempt_observations"]) if registration else 0) + prereg.get("previous_failed_attempts", 0),
            "contract_failures_preserved": len(registration["failed_attempt_observations"]) if registration else 0,
            "failed_attempts_are_not_sql_semantic_violations": True,
            "observer_failure": prereg.get("observer_failure"),
            "universal_necessity_proof": False,
            "generalization": "none beyond exact intact/mutant builds, host, configuration and registered workloads",
        },
        "verification": {"store": store, "evidence": evidence, "predictions_unchanged": predictions_unchanged,
                         "prediction_observation_assessment_order_valid": order_valid,
                         "harness_registration_order_valid": harness_order_valid,
                         "no_mutant_observations_at_prereg": no_mutant_observations_at_prereg,
                         "all_runs_valid": all_runs_valid},
        "preregistration": prereg, "harness_registration": registration,
        "import": imported, "knowledge": knowledge,
        "evaluation": evaluation, "runs": runs, "summary": graph.store.summary(),
    }
    write_json(ROOT / "violation-finalization.json", {"import": imported, "knowledge": knowledge, "head": store["head"]})
    write_json(ROOT / "violation-verification.json", report["verification"])
    write_json(PROJECT / "demo/d05-violation-report.json", report)
    write_json(PROJECT / "demo/d05-timegraph.json", graph.store.export())
    write_json(PROJECT / "demo/d05-summary.json", graph.store.summary())
    print(json.dumps({"status": report["status"], "all_runs_valid": all_runs_valid,
                      "predictions": {name: value["status"] for name, value in evaluation["predictions"].items()},
                      "candidate_necessity": evaluation["candidate_necessity"]["status"],
                      "summary": report["summary"]}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if verified else 1


if __name__ == "__main__":
    raise SystemExit(main())
