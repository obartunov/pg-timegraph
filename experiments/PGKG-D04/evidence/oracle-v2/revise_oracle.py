#!/usr/bin/env python3
"""Append a corrected D04 assessment without rewriting predictions or k1 history."""
from __future__ import annotations

import copy
import hashlib
import json
import shutil
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT))
sys.path.insert(0, str(ROOT))
from analysis import evaluate_files  # noqa: E402
from timegraph.adapters.pgkg_d04 import _evidence, _load, _write, assess_predictions, verify_evidence  # noqa: E402
from timegraph.core import TimeGraph  # noqa: E402


def main() -> int:
    graph = TimeGraph(PROJECT / "demo/d04-timegraph.db")
    prereg = _load(ROOT / "preregistration.json")
    protocol = _load(ROOT / "protocol.json")
    old_report = _load(PROJECT / "demo/d04-report.json")
    old_final = _load(ROOT / "finalization.json")
    old_evaluation = _load(ROOT / "evaluation.json")
    if graph.store.verify()["head"] != old_report["verification"]["store"]["head"]:
        raise RuntimeError("D04 graph differs from the k1 report")
    if old_report["knowledge"]["knowledge"] != "knowledge:pgkg-d04:k1":
        raise RuntimeError("oracle revision was already applied")
    if old_evaluation["predictions"]["invalidated-semantics"]["status"] != "refuted_in":
        raise RuntimeError("unexpected preceding oracle result")

    v1 = ROOT / "evidence/oracle-v1"
    v2 = ROOT / "evidence/oracle-v2"
    v1.mkdir(exist_ok=True)
    v2.mkdir(exist_ok=True)
    shutil.copyfile(ROOT / "evaluation.derived-v1.json", v1 / "evaluation.json")
    shutil.copyfile(PROJECT / "demo/d04-report.derived-v1.json", v1 / "report.json")
    shutil.copyfile(ROOT / "analysis.py", v2 / "analysis.py")
    shutil.copyfile(ROOT / "revise_oracle.py", v2 / "revise_oracle.py")
    evaluation = evaluate_files(ROOT / "evidence/runs", ROOT / "protocol.json")
    evaluation["protocol_sha256"] = hashlib.sha256((ROOT / "protocol.json").read_bytes()).hexdigest()
    _write(ROOT / "evaluation.json", evaluation)
    _write(v2 / "evaluation.json", evaluation)

    evidence = {}
    for directory in (v1, v2):
        for path in sorted(item for item in directory.iterdir() if item.is_file()):
            relative = path.relative_to(ROOT / "evidence").as_posix()
            evidence[relative] = _evidence(relative, path)
    graph.record(
        list(evidence.values()), metadata={
            "operation": "pgkg_d04_oracle_correction_evidence",
            "reason": "v1 expected final v=1 after predicting an UPDATE RETURNING v=11; v2 aligns the final-row clause with the frozen statement and observed transition.",
            "predictions_modified": False, "observations_modified": False,
        },
    )
    knowledge = assess_predictions(
        graph, ROOT, prereg, old_final["import"], evaluation,
        revision="k2", previous_knowledge=old_report["knowledge"]["knowledge"],
        extra_evidence_ids=[item["id"] for item in evidence.values()],
    )
    store = graph.store.verify()
    evidence_verification = verify_evidence(graph, ROOT)
    prediction_commits = [graph.store.get(identifier)["commit_seq"] for identifier in prereg["predictions"].values()]
    observation_commits = [graph.store.get(item["runtime"])["commit_seq"] for item in old_final["import"]["observations"].values()]
    assessment_commits = [graph.store.get(identifier)["commit_seq"] for identifier in knowledge["assessments"].values()]
    order_valid = max(prediction_commits) < min(observation_commits) < min(assessment_commits)
    predictions_unchanged = all(
        graph.store.get(identifier)["payload"]["statement"] == protocol["predictions"][name]["statement"]
        and graph.store.get(identifier)["payload"]["preregistered"] is True
        for name, identifier in prereg["predictions"].items()
    )
    all_runs_valid = all(run["valid"] for run in old_report["runs"])
    verified = store["valid"] and evidence_verification["valid"] and order_valid and predictions_unchanged
    report = copy.deepcopy(old_report)
    report["status"] = "PASS — evidence and corrected frozen-oracle evaluation verified" if verified else "FAIL"
    report["evaluation"] = evaluation
    report["knowledge"] = knowledge
    report["summary"] = graph.store.summary()
    report["scope"]["oracle_revision"] = "v2: final mutant row is v=11 after the predicted UPDATE RETURNING v=11; v1 incorrectly required v=1"
    report["oracle_correction"] = {
        "reason": "Implementation error in the v1 final-row clause; the frozen natural-language prediction was not changed.",
        "previous_knowledge": old_report["knowledge"]["knowledge"],
        "previous_statuses": {name: value["status"] for name, value in old_evaluation["predictions"].items()},
        "corrected_statuses": {name: value["status"] for name, value in evaluation["predictions"].items()},
        "observations_modified": False, "predictions_modified": False,
        "evidence": {key: item["id"] for key, item in evidence.items()},
    }
    report["verification"].update({
        "store": store, "evidence": evidence_verification,
        "predictions_unchanged": predictions_unchanged,
        "prediction_observation_assessment_order_valid": order_valid,
        "all_runs_valid": all_runs_valid,
    })
    _write(ROOT / "finalization.json", {
        "import": old_final["import"], "knowledge": knowledge, "head": store["head"],
        "previous_knowledge": old_report["knowledge"]["knowledge"],
        "oracle_correction": report["oracle_correction"],
    })
    _write(ROOT / "verification.json", report["verification"])
    _write(PROJECT / "demo/d04-report.json", report)
    _write(PROJECT / "demo/d04-timegraph.json", graph.store.export())
    _write(PROJECT / "demo/d04-summary.json", graph.store.summary())
    print(json.dumps({
        "status": report["status"], "knowledge": knowledge["knowledge"],
        "previous_knowledge": old_report["knowledge"]["knowledge"],
        "statuses": {name: value["status"] for name, value in evaluation["predictions"].items()},
        "store": store, "evidence": evidence_verification,
    }, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if verified else 1


if __name__ == "__main__":
    raise SystemExit(main())
