#!/usr/bin/env python3
"""Import D05 observations, evaluate frozen oracles and append assessments."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from analysis import evaluate_files  # noqa: E402
from timegraph.adapters.pgkg_d05 import assess_predictions, import_observations, verify_evidence  # noqa: E402
from timegraph.core import TimeGraph  # noqa: E402


def write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--database", type=Path, default=PROJECT / "demo/d05-timegraph.db")
    args = parser.parse_args()
    root = args.root.resolve()
    graph = TimeGraph(args.database)
    prereg = json.loads((root / "preregistration.json").read_text(encoding="utf-8"))
    registration_path = root / "collection-registration.json"
    registration = json.loads(registration_path.read_text(encoding="utf-8")) if registration_path.is_file() else None
    expected_head = registration["head"] if registration else prereg["head"]
    if graph.store.verify()["head"] != expected_head:
        raise RuntimeError("observations were already imported or graph head differs from the registered harness state")
    evaluation = evaluate_files(root / "evidence/runs", root / "protocol.json")
    evaluation["protocol_sha256"] = hashlib.sha256((root / "protocol.json").read_bytes()).hexdigest()
    write_json(root / "evaluation.json", evaluation)
    imported = import_observations(graph, root, prereg)
    knowledge = assess_predictions(graph, root, prereg, imported, evaluation)
    store_verification = graph.store.verify()
    evidence_verification = verify_evidence(graph, root)
    protocol = json.loads((root / "protocol.json").read_text(encoding="utf-8"))
    predictions_unchanged = all(
        graph.store.get(identifier)["payload"]["statement"] == protocol["predictions"][name]["statement"]
        and graph.store.get(identifier)["payload"]["preregistered"] is True
        and graph.store.get(identifier)["payload"]["mechanism_named"] is False
        for name, identifier in prereg["predictions"].items()
    )
    prediction_commits = [graph.store.get(identifier)["commit_seq"] for identifier in prereg["predictions"].values()]
    observation_commits = [graph.store.get(item["runtime"])["commit_seq"] for item in imported["observations"].values()]
    assessment_commits = [graph.store.get(identifier)["commit_seq"] for identifier in knowledge["assessments"].values()]
    order_valid = max(prediction_commits) < min(observation_commits) < min(assessment_commits)
    harness_order_valid = registration is None or max(prediction_commits) < registration["commit_seq"] < min(observation_commits)
    prereg_export = json.loads((PROJECT / "demo/d05-preregistration-export.json").read_text(encoding="utf-8"))
    preregistration_observation_free = not any(
        obj["kind"] == "Observation" for obj in prereg_export["objects"]
    )
    runs = [json.loads((root / "evidence/runs" / item["run_id"] / "run.json").read_text(encoding="utf-8")) for item in protocol["run_order"]]
    all_runs_valid = all(item["valid"] for item in runs)
    verified = store_verification["valid"] and evidence_verification["valid"] and predictions_unchanged and order_valid and harness_order_valid and preregistration_observation_free
    report = {
        "schema": "pgkg-d05-report-v1",
        "status": "PASS — evidence and frozen-oracle evaluation verified" if verified else "FAIL",
        "scope": {
            "experiment": "PGKG-D05 / semantic-first UNIQUE obligation exploration",
            "source_commit": protocol["source"]["commit"],
            "postgresql_version": protocol["source"]["version"],
            "build": prereg["build"],
            "postgresql_server_executed": len(runs) == 3 and all(item["loaded_image"] for item in runs),
            "automatic_open_world_discovery": False,
            "blinding_executed": protocol["blinding_executed"],
            "newly_discovered_postgresql_mechanism": False,
            "mechanism_candidate_formulated": False,
            "synthetic_violation_executed": False,
            "whole_system_trace": False,
            "failed_parser_derivations": len(registration["parser_failure_observations"]) if registration else 0,
            "derived_sqlstate_recomputed_runs": sum("validity_derivation" in item for item in runs),
            "target_workloads_rerun_after_parser_repair": 0,
            "uncontrolled_mechanism_disclosure_in_verbose_stderr": True,
            "generalization": "none beyond exact build, host, configuration and three registered workloads",
        },
        "verification": {
            "store": store_verification, "evidence": evidence_verification,
            "predictions_unchanged": predictions_unchanged,
            "prediction_observation_assessment_order_valid": order_valid,
            "harness_registration_order_valid": harness_order_valid,
            "preregistration_observation_free": preregistration_observation_free,
            "all_runs_valid": all_runs_valid,
        },
        "preregistration": prereg, "harness_registration": registration,
        "import": imported, "knowledge": knowledge,
        "evaluation": evaluation, "runs": runs, "summary": graph.store.summary(),
    }
    write_json(root / "finalization.json", {"import": imported, "knowledge": knowledge, "head": store_verification["head"]})
    write_json(root / "verification.json", report["verification"])
    write_json(PROJECT / "demo/d05-report.json", report)
    write_json(PROJECT / "demo/d05-timegraph.json", graph.store.export())
    write_json(PROJECT / "demo/d05-summary.json", graph.store.summary())
    print(json.dumps({
        "status": report["status"], "summary": report["summary"],
        "all_runs_valid": all_runs_valid,
        "predictions": {name: value["status"] for name, value in evaluation["predictions"].items()},
        "mechanism_candidate_formulated": False,
    }, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if verified else 1


if __name__ == "__main__":
    raise SystemExit(main())
