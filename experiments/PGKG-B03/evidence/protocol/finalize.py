#!/usr/bin/env python3
"""Import raw observations, apply frozen oracles, and append scoped assessments."""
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
from timegraph.adapters.pgkg_b03 import (  # noqa: E402
    assess_predictions, import_observations, verify_evidence,
)
from timegraph.core import TimeGraph  # noqa: E402


def write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--database", type=Path, default=PROJECT / "demo/b03-timegraph.db")
    args = parser.parse_args()
    root = args.root.resolve()
    graph = TimeGraph(args.database)
    prereg = json.loads((root / "preregistration.json").read_text(encoding="utf-8"))
    if graph.store.verify()["head"] != prereg["head"]:
        raise RuntimeError("observations were already imported or graph head differs from preregistration")
    evaluation = evaluate_files(root / "evidence/runs", root / "protocol.json")
    evaluation["protocol_sha256"] = hashlib.sha256((root / "protocol.json").read_bytes()).hexdigest()
    write_json(root / "evaluation.json", evaluation)
    imported = import_observations(graph, root, prereg)
    knowledge = assess_predictions(graph, root, prereg, imported, evaluation)
    store_verification = graph.store.verify()
    evidence_verification = verify_evidence(graph, root)
    protocol = json.loads((root / "protocol.json").read_text(encoding="utf-8"))
    predictions_unchanged = all(
        graph.store.get(identifier)["payload"]["statement"] == protocol["oracles"][name]["statement"]
        and graph.store.get(identifier)["payload"]["preregistered"] is True
        for name, identifier in prereg["predictions"].items()
    )
    prediction_commits = [graph.store.get(identifier)["commit_seq"] for identifier in prereg["predictions"].values()]
    observation_commits = [graph.store.get(item["runtime"])["commit_seq"] for item in imported["observations"].values()]
    assessment_commits = [graph.store.get(identifier)["commit_seq"] for identifier in knowledge["assessments"].values()]
    order_valid = max(prediction_commits) < min(observation_commits) < min(assessment_commits)
    runs = [json.loads((root / "evidence/runs" / item["run_id"] / "run.json").read_text()) for item in protocol["run_order"]]
    report = {
        "schema": "pgkg-b03-report-v1",
        "status": "PASS — evidence and frozen-oracle evaluation verified" if store_verification["valid"] and evidence_verification["valid"] and predictions_unchanged and order_valid else "FAIL",
        "scope": {
            "experiment": "PGKG-B03 / Markov-PRED-01",
            "source_commit": protocol["source"]["commit"],
            "postgresql_version": protocol["source"]["expected_version"],
            "build": prereg["build"],
            "postgresql_server_executed": len(runs) == 8 and all(item["loaded_image"] for item in runs),
            "automatic_open_world_discovery": False,
            "production_storage_backend": False,
            "postgresql_make_check_run": False,
            "generalization": "none beyond exact host/build/config/workload matrix",
        },
        "verification": {
            "store": store_verification, "evidence": evidence_verification,
            "predictions_unchanged": predictions_unchanged,
            "prediction_observation_assessment_order_valid": order_valid,
            "all_runs_valid": all(item["valid"] for item in runs),
        },
        "preregistration": prereg,
        "import": imported,
        "knowledge": knowledge,
        "evaluation": evaluation,
        "runs": runs,
        "summary": graph.store.summary(),
    }
    write_json(root / "finalization.json", {"import": imported, "knowledge": knowledge, "head": store_verification["head"]})
    write_json(root / "verification.json", report["verification"])
    write_json(PROJECT / "demo/b03-report.json", report)
    write_json(PROJECT / "demo/b03-timegraph.json", graph.store.export())
    write_json(PROJECT / "demo/b03-summary.json", graph.store.summary())
    print(json.dumps({
        "status": report["status"], "summary": report["summary"],
        "all_runs_valid": report["verification"]["all_runs_valid"],
        "predictions": {name: value["status"] for name, value in evaluation["predictions"].items()},
    }, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report["status"].startswith("PASS") else 1


if __name__ == "__main__":
    raise SystemExit(main())
