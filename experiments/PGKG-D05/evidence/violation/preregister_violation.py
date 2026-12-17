#!/usr/bin/env python3
"""Preregister D05-V1 mutant identity and predictions before mutant SQL."""
from __future__ import annotations

import json
import platform
import shutil
import subprocess
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT))
from timegraph.adapters.pgkg_d05 import _evidence, _load, _write, sha256  # noqa: E402
from timegraph.core import TimeGraph, obj, rel  # noqa: E402

PREDICTIONS = ("mutation-scope", "synthetic-violation")


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--mutant-install", type=Path, required=True)
    parser.add_argument("--mutant-source", type=Path, required=True)
    args = parser.parse_args()
    graph = TimeGraph(PROJECT / "demo/d05-timegraph.db")
    candidate = _load(ROOT / "candidate-registration.json")
    protocol = _load(ROOT / "violation-protocol.json")
    current_head = graph.store.verify()["head"]
    identity_commits = [item for item in graph.store.export()["commits"]
                        if item["metadata"].get("operation") == "pgkg_d05_violation_identity"]
    resumed = current_head != candidate["head"]
    if protocol["candidate_head"] != candidate["head"]:
        raise RuntimeError("violation protocol names a different candidate head")
    if resumed and (not identity_commits or current_head != identity_commits[-1]["commit_hash"]):
        raise RuntimeError("violation stage can resume only from the preserved identity commit")
    if (ROOT / "violation-preregistration.json").exists() or (ROOT / "evidence/violation-runs").exists():
        raise RuntimeError("violation preregistration or mutant observations already exist")
    for run in graph.store.objects("Observation"):
        if str(run["id"]).startswith("observation:pgkg-d05:mutant-"):
            raise RuntimeError("mutant observations must not precede prediction registration")

    evidence_root = ROOT / "evidence"
    harness = evidence_root / "violation"
    harness.mkdir(exist_ok=True)
    for name in ("violation-protocol.json", "skip-postwait-unique-recheck.patch", "collect.py",
                 "collect_violation.py", "analysis_violation.py", "preregister_violation.py",
                 "finalize_violation.py", "verify_violation.py"):
        shutil.copyfile(ROOT / name, harness / name)
    shutil.copyfile(PROJECT / "timegraph/adapters/pgkg_d05_violation.py", harness / "pgkg_d05_violation_adapter.py")
    if resumed:
        _write(harness / "preregistration-failures.json", {
            "schema": "pgkg-d05-violation-preregistration-failure-v1",
            "failure": "sqlite3.OperationalError: disk I/O error on the first prediction-registration attempt",
            "preserved_identity_head": current_head,
            "mutant_sql_executed_before_resume": False,
            "action": "Verify hash chain, preserve identity and append a new registration commit; do not repeat or delete history.",
        })
    packaged = evidence_root / "build/postgres-mutant"
    shutil.copyfile(args.mutant_install / "bin/postgres", packaged)
    mutant_source_relative = "source/mutant/src/backend/access/nbtree/nbtinsert.c"
    mutant_source_target = evidence_root / mutant_source_relative
    mutant_source_target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(args.mutant_source / "src/backend/access/nbtree/nbtinsert.c", mutant_source_target)
    build_document = {
        "schema": "pgkg-d05-mutant-build-v1",
        "version": subprocess.check_output([str(args.mutant_install / "bin/postgres"), "--version"], text=True).strip(),
        "base_source_commit": protocol["source"]["commit"],
        "patch_sha256": sha256(ROOT / "skip-postwait-unique-recheck.patch"),
        "machine": platform.machine(),
        "configure": ["--prefix=/tmp/tg-d05-mutant-install", "--without-readline", "--without-zlib", "--without-icu", "--enable-debug", "--enable-cassert"],
        "cflags": "-O0 -g -fno-omit-frame-pointer -fno-inline",
        "compiler": subprocess.check_output(["gcc", "--version"], text=True).splitlines()[0],
        "binary": {"path": "build/postgres-mutant", "sha256": sha256(packaged), "size": packaged.stat().st_size},
    }
    _write(evidence_root / "build/mutant-build.json", build_document)
    paths = [path for path in harness.rglob("*") if path.is_file()]
    paths += [packaged, evidence_root / "build/mutant-build.json", mutant_source_target]
    evidence = {path.relative_to(evidence_root).as_posix(): _evidence(path.relative_to(evidence_root).as_posix(), path) for path in sorted(paths)}

    build_id = f"build:{build_document['binary']['sha256']}"
    source_id = "source:pgkg-d05:skip-postwait-unique-recheck:v1"
    change_id = "change:pgkg-d05:skip-postwait-unique-recheck:v1"
    objects = [*evidence.values(),
        obj("SourceRevision", source_id, {"base_repository": protocol["source"]["repository"],
            "base_commit": protocol["source"]["commit"], "synthetic": True,
            "mutation": protocol["mutation"], "scope": "Exact synthetic source used for the mutant build."}),
        obj("BuildArtifact", build_id, {**build_document, "scope": "Exact post-wait-recheck mutant executable."}),
        obj("ChangeSet", change_id, {"kind": "synthetic-violation", "mutation": protocol["mutation"],
                                      "patch_sha256": build_document["patch_sha256"]}),
    ]
    relations = [
        rel("built_from", build_id, source_id),
        rel("derived_from", source_id, candidate["evidence"]["source/src/backend/access/nbtree/nbtinsert.c"]),
        rel("derived_from", source_id, evidence["violation/skip-postwait-unique-recheck.patch"]["id"]),
        rel("derived_from", build_id, evidence["build/mutant-build.json"]["id"]),
        rel("derived_from", build_id, evidence["build/postgres-mutant"]["id"]),
        rel("affects", change_id, candidate["mechanism"]),
        rel("derived_from", change_id, evidence["violation/skip-postwait-unique-recheck.patch"]["id"]),
    ]
    graph.record(objects, relations, metadata={
        "operation": "pgkg_d05_violation_identity_resume_after_sqlite_io" if resumed else "pgkg_d05_violation_identity",
        "mutant_sql_executed": False, "resume_after_sqlite_io": resumed,
        "preserved_identity_head": current_head if resumed else None,
    })

    config_id = "config:pgkg-d05:mutant:planned"
    objects = [obj("ConfigurationState", config_id, {"stage": "planned", "adapter": "postgresql",
        "entries": {key: {"value": value, "provenance": {"source": "violation-protocol"}} for key, value in protocol["fixed_configuration"].items()}})]
    relations = []
    planned_workloads = {}
    for name, values in protocol["workloads"].items():
        identifier = f"activity:pgkg-d05:mutant:{name}:planned"
        planned_workloads[name] = identifier
        objects.append(obj("Excitation", identifier, {"stage": "planned", "build": "mutant",
            "kind": "synchronized-concurrent-insert" if values["first_insert_sql"] else "sequential-duplicate-insert",
            "workload": name, **values}))
        relations.append(rel("uses", identifier, config_id))
    prediction_ids = {}
    for name in PREDICTIONS:
        oracle = protocol["predictions"][name]
        identifier = f"claim:pgkg-d05:violation:{name}:v1"
        prediction_ids[name] = identifier
        objects.append(obj("ClaimVersion", identifier, {"statement": oracle["statement"], "prediction": True,
            "preregistered": True, "quantifier": "scoped-synthetic-violation-prediction",
            "oracle": {key: value for key, value in oracle.items() if key != "statement"},
            "intact_observations_used_at_registration": 3, "mutant_observations_used_at_registration": 0,
            "mechanism_named": True}))
        relations.extend([rel("depends_on", identifier, candidate["claim"]), rel("depends_on", identifier, change_id),
                          rel("applies_to", identifier, build_id), rel("derived_from", identifier, evidence["violation/violation-protocol.json"]["id"])])
        for activity in planned_workloads.values():
            relations.append(rel("uses", identifier, activity))
    graph.record(objects, relations, metadata={"operation": "pgkg_d05_violation_preregister_predictions",
                                               "mutant_observations_recorded": 0, "predictions_modified": False})
    verification = graph.store.verify()
    result = {
        "schema": "pgkg-d05-violation-preregistration-v1", "source": source_id,
        "build": {"id": build_id, "binary_sha256": build_document["binary"]["sha256"]},
        "change": change_id, "candidate": candidate["mechanism"], "candidate_claim": candidate["claim"],
        "prior_knowledge": candidate["knowledge"], "planned_configuration": config_id,
        "planned_workloads": planned_workloads, "predictions": prediction_ids,
        "evidence": {key: item["id"] for key, item in evidence.items()},
        "protocol_sha256": sha256(ROOT / "violation-protocol.json"),
        "symbol_pool_sha256": sha256(ROOT / "symbol_pool.json"),
        "head": verification["head"], "commit_seq": verification["commits"],
        "mutant_observations_recorded": 0,
        "preregistration_resumed_after_sqlite_io": resumed,
        "preserved_identity_head": current_head if resumed else None,
    }
    _write(ROOT / "violation-preregistration.json", result)
    _write(PROJECT / "demo/d05-violation-preregistration-export.json", graph.store.export())
    print(json.dumps({"head": result["head"], "commit_seq": result["commit_seq"],
                      "build": result["build"], "predictions": prediction_ids,
                      "mutant_observations_recorded": 0}, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
