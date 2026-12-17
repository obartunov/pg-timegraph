#!/usr/bin/env python3
"""Formulate a scoped post-wait UNIQUE recheck candidate after runtime contrast."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT))
from timegraph.adapters.pgkg_d05 import _evidence, _load, _write  # noqa: E402
from timegraph.core import TimeGraph, obj, rel  # noqa: E402


def main() -> int:
    graph = TimeGraph(PROJECT / "demo/d05-timegraph.db")
    prereg = _load(ROOT / "preregistration.json")
    report = _load(PROJECT / "demo/d05-report.json")
    if graph.store.verify()["head"] != report["verification"]["store"]["head"]:
        raise RuntimeError("candidate stage must start at the verified semantic head")
    if not report["status"].startswith("PASS") or not report["verification"]["all_runs_valid"]:
        raise RuntimeError("valid semantic evidence is required before candidate formulation")
    runs = {run["run_id"]: run for run in report["runs"]}
    sequential = runs["intact-sequential-duplicate"]["trace"]["target_entry_counts"]
    unique = runs["intact-concurrent-unique"]["trace"]["target_entry_counts"]
    distinct = runs["intact-concurrent-distinct"]["trace"]["target_entry_counts"]
    if not (sequential.get("_bt_check_unique") == 1 and unique.get("_bt_check_unique") == 2
            and distinct.get("_bt_check_unique") == 1 and unique.get("WaitOnLock") == 1
            and unique.get("ProcSleep") == 1 and distinct.get("_bt_insertonpg") == 1
            and unique.get("_bt_insertonpg", 0) == 0):
        raise RuntimeError("registered runtime contrast does not match the candidate predicates")

    evidence_root = ROOT / "evidence"
    source_relative = "source/src/backend/access/nbtree/nbtinsert.c"
    source_target = evidence_root / source_relative
    source_target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(Path("/tmp/tg-pg-src") / "src/backend/access/nbtree/nbtinsert.c", source_target)
    contrast = {
        "schema": "pgkg-d05-runtime-contrast-derivation-v1",
        "source_report": "demo/d05-report.json",
        "semantic_head": report["verification"]["store"]["head"],
        "activation_not_necessity": True,
        "entries": {
            "sequential-duplicate": {key: sequential.get(key, 0) for key in ("_bt_check_unique", "_bt_search_insert", "WaitOnLock", "_bt_insertonpg")},
            "concurrent-unique": {key: unique.get(key, 0) for key in ("_bt_check_unique", "_bt_search_insert", "WaitOnLock", "ProcSleep", "_bt_insertonpg")},
            "concurrent-distinct": {key: distinct.get(key, 0) for key in ("_bt_check_unique", "_bt_search_insert", "WaitOnLock", "_bt_insertonpg")},
        },
        "evaluation": report["evaluation"]["runtime_contrast"],
    }
    _write(evidence_root / "candidate/runtime-contrast.json", contrast)
    candidate_payload = {
        "candidate_id": "CAND-UNIQUE-POSTWAIT-RECHECK-001",
        "symbol": "_bt_doinsert / post-wait _bt_check_unique",
        "mechanism": "After waiting for the first inserter, a new insert search and uniqueness recheck detect the now-committed conflicting key before index insertion.",
        "scope": "Exact D05 build, integer PRIMARY KEY, READ COMMITTED and three registered workloads.",
        "runtime_basis": "Concurrent duplicate has two uniqueness checks around one lock wait; sequential and distinct have one, and only distinct proceeds to page insertion.",
        "source_basis": "nbtinsert.c lines 201-235: release buffer, wait, then goto search; lines 208-214 perform uniqueness checking on each search.",
        "activation_alone_is_necessity": False,
        "status_before_synthetic_violation": "candidate-only",
        "runtime_contrast_read_before_source": True,
        "blinding_executed": False,
        "uncontrolled_mechanism_disclosure": "psql verbose LOCATION disclosed _bt_check_unique before candidate formulation",
    }
    _write(evidence_root / "candidate/candidate.json", candidate_payload)
    paths = [source_target, evidence_root / "candidate/runtime-contrast.json", evidence_root / "candidate/candidate.json"]
    evidence = {path.relative_to(evidence_root).as_posix(): _evidence(path.relative_to(evidence_root).as_posix(), path) for path in paths}
    mechanism_id = "mechanism:pgkg-d05:postwait-unique-recheck:v1"
    claim_id = "claim:pgkg-d05:postwait-unique-recheck:v1"
    objects = [*evidence.values(),
        obj("MechanismCandidate", mechanism_id, candidate_payload),
        obj("ClaimVersion", claim_id, {
            "statement": "Within the exact D05 scope, post-wait uniqueness recheck is necessary to reject a concurrent duplicate after the first transaction commits.",
            "prediction": False, "preregistered": False, "quantifier": "scoped-candidate-awaiting-synthetic-violation",
            "mechanism_named": True, "observations_used_at_formulation": 3,
        }),
    ]
    relations = [
        rel("applies_to", mechanism_id, prereg["build"]["id"]),
        rel("applies_to", mechanism_id, prereg["source"]),
        rel("depends_on", mechanism_id, prereg["model"]),
        rel("depends_on", mechanism_id, prereg["obligation"]),
        rel("applies_to", claim_id, prereg["build"]["id"]),
        rel("depends_on", claim_id, mechanism_id),
    ]
    for item in evidence.values():
        relations.append(rel("derived_from", mechanism_id, item["id"]))
        relations.append(rel("derived_from", claim_id, item["id"]))
    graph.record(objects, relations, metadata={"operation": "pgkg_d05_candidate_after_runtime_contrast",
                                               "predictions_modified": False, "blinding_executed": False})
    runtime_evidence = [item["runtime"] for item in report["import"]["observations"].values()]
    assessment_id = "assessment:pgkg-d05:postwait-unique-recheck:k2"
    graph.assess(assessment_id, claim_id, status="unknown_in",
                 scope={"build": prereg["build"], "matrix": [run["run_id"] for run in report["runs"]],
                        "generalization": "none; synthetic violation not yet executed"},
                 evidence_ids=[*runtime_evidence, *[item["id"] for item in evidence.values()]],
                 model={"activation_is_not_necessity": True, "candidate_only": True,
                        "blinding_executed": False, "verbose_location_disclosed": True})
    prior = [report["preregistration"]["knowledge_assessment"], *report["knowledge"]["assessments"].values()]
    knowledge = "knowledge:pgkg-d05:k2"
    graph.new_knowledge_version(knowledge, [*prior, assessment_id], previous_id=report["knowledge"]["knowledge"],
                                reason="Post-wait UNIQUE recheck formulated from runtime contrast and source; necessity remains unknown before synthetic violation.")
    verification = graph.store.verify()
    registration = {"schema": "pgkg-d05-candidate-registration-v1", "mechanism": mechanism_id,
                    "claim": claim_id, "assessment": assessment_id, "knowledge": knowledge,
                    "head": verification["head"], "commit_seq": verification["commits"],
                    "evidence": {key: item["id"] for key, item in evidence.items()},
                    "necessity_status": "unknown_in", "blinding_executed": False}
    _write(ROOT / "candidate-registration.json", registration)
    _write(PROJECT / "demo/d05-candidate.json", {**registration, "candidate": candidate_payload, "contrast": contrast})
    print(json.dumps(registration, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
