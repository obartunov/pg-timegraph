#!/usr/bin/env python3
"""Register bounds-preserving D05-V2 and preserve the V1 assertion failure."""
from __future__ import annotations

import json
import platform
import shutil
import subprocess
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
ROOT = Path(__file__).resolve().parent
PRESERVED = ROOT / "evidence/failed-attempts/postwait-v1/registration"
sys.path.insert(0, str(PROJECT))
from timegraph.adapters.pgkg_d05 import _evidence, _load, _write, sha256  # noqa: E402
from timegraph.core import TimeGraph, obj, rel  # noqa: E402


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--mutant-install", type=Path, required=True)
    parser.add_argument("--mutant-source", type=Path, required=True)
    args = parser.parse_args()
    graph = TimeGraph(PROJECT / "demo/d05-timegraph.db")
    candidate = _load(ROOT / "candidate-registration.json")
    old_prereg = _load(PRESERVED / "violation-preregistration.json")
    old_registration = _load(PRESERVED / "violation-collection-registration.json")
    protocol = _load(ROOT / "violation-protocol.json")
    if protocol["schema"] != "pgkg-d05-violation-protocol-v2":
        raise RuntimeError("V2 protocol is required")
    if graph.store.verify()["head"] != old_registration["head"]:
        raise RuntimeError("V2 must start at the preserved V1 harness head")
    if (ROOT / "violation-preregistration.json").exists() or (ROOT / "violation-collection-registration.json").exists() or (ROOT / "evidence/violation-runs").exists():
        raise RuntimeError("V2 collection state already exists")
    for name, identifier in old_prereg["predictions"].items():
        if graph.store.get(identifier)["payload"]["statement"] != protocol["predictions"][name]["statement"]:
            raise RuntimeError(f"frozen prediction text changed across mutation revision: {name}")

    evidence_root = ROOT / "evidence"
    harness = evidence_root / "violation-v2"
    harness.mkdir(exist_ok=True)
    for name in ("violation-protocol.json", "skip-postwait-unique-recheck.patch", "collect.py",
                 "collect_violation.py", "analysis_violation.py", "finalize_violation.py",
                 "verify_violation.py", "revise_violation.py", "symbol_pool_mutant.json"):
        shutil.copyfile(ROOT / name, harness / name)
    shutil.copyfile(PROJECT / "timegraph/adapters/pgkg_d05_violation.py", harness / "pgkg_d05_violation_adapter.py")
    packaged = evidence_root / "build/postgres-mutant-v2"
    shutil.copyfile(args.mutant_install / "bin/postgres", packaged)
    source_relative = "source/mutant-v2/src/backend/access/nbtree/nbtinsert.c"
    source_target = evidence_root / source_relative
    source_target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(args.mutant_source / "src/backend/access/nbtree/nbtinsert.c", source_target)
    build_document = {
        "schema": "pgkg-d05-mutant-build-v2", "base_source_commit": protocol["source"]["commit"],
        "patch_sha256": sha256(ROOT / "skip-postwait-unique-recheck.patch"), "machine": platform.machine(),
        "configure": ["--prefix=/tmp/tg-d05-mutant-install", "--without-readline", "--without-zlib", "--without-icu", "--enable-debug", "--enable-cassert"],
        "cflags": "-O0 -g -fno-omit-frame-pointer -fno-inline",
        "compiler": subprocess.check_output(["gcc", "--version"], text=True).splitlines()[0],
        "binary": {"path": "build/postgres-mutant-v2", "sha256": sha256(packaged), "size": packaged.stat().st_size},
    }
    _write(evidence_root / "build/mutant-v2-build.json", build_document)
    paths = [path for path in harness.rglob("*") if path.is_file()]
    paths += [path for path in (evidence_root / "failed-attempts/postwait-v1").rglob("*") if path.is_file()]
    paths += [packaged, evidence_root / "build/mutant-v2-build.json", source_target]
    evidence = {path.relative_to(evidence_root).as_posix(): _evidence(path.relative_to(evidence_root).as_posix(), path) for path in sorted(paths)}

    build_id = f"build:{build_document['binary']['sha256']}"
    source_id = "source:pgkg-d05:skip-postwait-unique-recheck:v2"
    change_id = "change:pgkg-d05:skip-postwait-unique-recheck:v2"
    revision_id = "harness:pgkg-d05:bounds-contract-v2"
    crash = _load(evidence_root / "failed-attempts/postwait-v1/runs/mutant-concurrent-unique/run.json")
    if crash["valid"] or crash["result"]["sqlstate"] is not None or crash["trace"]["target_entry_counts"].get("_bt_check_unique") != 1:
        raise RuntimeError("preserved V1 assertion failure does not match its registered shape")
    failure_id = "observation:pgkg-d05:mutant-contract-failure:mutant-concurrent-unique"
    objects = [*evidence.values(),
        obj("SourceRevision", source_id, {"base_commit": protocol["source"]["commit"], "synthetic": True,
            "mutation": protocol["mutation"], "scope": "Exact bounds-preserving V2 source."}),
        obj("BuildArtifact", build_id, {**build_document, "scope": "Exact V2 executable; V1 assertion failure is not reused as SQL evidence."}),
        obj("ChangeSet", change_id, {"kind": "synthetic-violation-v2", "mutation": protocol["mutation"],
                                      "patch_sha256": build_document["patch_sha256"]}),
        obj("HarnessRevision", revision_id, {
            "reason": "V1 skipped _bt_check_unique and lost insertion bounds, causing Assert(insertstate->bounds_valid). V2 preserves bounds via _bt_binsrch_insert.",
            "v1_build": old_prereg["build"], "v2_build": {"id": build_id, "binary_sha256": build_document["binary"]["sha256"]},
            "predictions_modified": False, "new_claim_versions": True,
            "failed_run_is_sql_semantic_result": False,
        }),
        obj("Observation", failure_id, {
            "projection": "V1-postwait-skip-assertion-failure", "observer": {"kind": "server assertion and broad Frida trace"},
            "valid": False, "target_workload_executed": True, "sql_semantic_result": False,
            "values": {"assertion": "insertstate->bounds_valid", "check_unique_entries": 1,
                       "wait_on_lock_entries": crash["trace"]["target_entry_counts"].get("WaitOnLock", 0),
                       "findinsertloc_entries": crash["trace"]["target_entry_counts"].get("_bt_findinsertloc", 0)},
            "limitations": ["Crash is not a SQL-semantic uniqueness violation.", "No necessity inference is made from V1."],
        }),
    ]
    relations = [
        rel("built_from", build_id, source_id),
        rel("derived_from", source_id, candidate["evidence"]["source/src/backend/access/nbtree/nbtinsert.c"]),
        rel("derived_from", source_id, evidence["violation-v2/skip-postwait-unique-recheck.patch"]["id"]),
        rel("derived_from", build_id, evidence["build/mutant-v2-build.json"]["id"]),
        rel("derived_from", build_id, evidence["build/postgres-mutant-v2"]["id"]),
        rel("affects", change_id, candidate["mechanism"]),
        rel("derived_from", revision_id, evidence["violation-v2/skip-postwait-unique-recheck.patch"]["id"]),
        rel("derived_from", revision_id, evidence["violation-v2/symbol_pool_mutant.json"]["id"]),
        rel("observes", failure_id, old_prereg["build"]["id"]),
        rel("derived_from", failure_id, evidence["failed-attempts/postwait-v1/runs/mutant-concurrent-unique/run.json"]["id"]),
        rel("derived_from", failure_id, evidence["failed-attempts/postwait-v1/runs/mutant-concurrent-unique/server.log"]["id"]),
    ]
    identity_result = graph.record(objects, relations, metadata={"operation": "pgkg_d05_violation_v2_identity",
                                                                  "v1_assertion_failure_preserved": True,
                                                                  "predictions_modified": False})

    config_id = "config:pgkg-d05:mutant-v2:planned"
    objects = [obj("ConfigurationState", config_id, {"stage": "planned", "adapter": "postgresql",
        "entries": {key: {"value": value, "provenance": {"source": "violation-protocol-v2"}} for key, value in protocol["fixed_configuration"].items()}})]
    relations = []
    planned = {}
    for name, values in protocol["workloads"].items():
        identifier = f"activity:pgkg-d05:mutant-v2:{name}:planned"
        planned[name] = identifier
        objects.append(obj("Excitation", identifier, {"stage": "planned", "build": "mutant-v2", "workload": name, **values}))
        relations.append(rel("uses", identifier, config_id))
    prediction_ids = {}
    for name in ("mutation-scope", "synthetic-violation"):
        oracle = protocol["predictions"][name]
        identifier = f"claim:pgkg-d05:violation:{name}:v2"
        prediction_ids[name] = identifier
        objects.append(obj("ClaimVersion", identifier, {"statement": oracle["statement"], "prediction": True,
            "preregistered": True, "quantifier": "scoped-synthetic-violation-prediction",
            "oracle": {key: value for key, value in oracle.items() if key != "statement"},
            "intact_observations_used_at_registration": 3, "mutant_observations_used_at_registration": 0,
            "mechanism_named": True, "previous_claim": old_prereg["predictions"][name],
            "revision_reason": "V1 crashed on missing insertion bounds; SQL and trace prediction text is unchanged."}))
        relations.extend([rel("depends_on", identifier, candidate["claim"]), rel("depends_on", identifier, change_id),
                          rel("applies_to", identifier, build_id), rel("derived_from", identifier, evidence["violation-v2/violation-protocol.json"]["id"])])
        for activity in planned.values():
            relations.append(rel("uses", identifier, activity))
    graph.record(objects, relations, metadata={"operation": "pgkg_d05_violation_v2_preregister_predictions",
                                               "mutant_observations_recorded": 0, "predictions_modified": False})
    verification = graph.store.verify()
    prereg = {
        "schema": "pgkg-d05-violation-preregistration-v2", "source": source_id,
        "build": {"id": build_id, "binary_sha256": build_document["binary"]["sha256"]},
        "change": change_id, "candidate": candidate["mechanism"], "candidate_claim": candidate["claim"],
        "prior_knowledge": candidate["knowledge"], "planned_configuration": config_id,
        "planned_workloads": planned, "predictions": prediction_ids,
        "evidence": {key: item["id"] for key, item in evidence.items()},
        "protocol_evidence": "violation-v2/violation-protocol.json",
        "patch_evidence": "violation-v2/skip-postwait-unique-recheck.patch",
        "mutant_source_evidence": source_relative,
        "protocol_sha256": sha256(ROOT / "violation-protocol.json"),
        "symbol_pool_sha256": sha256(ROOT / "symbol_pool_mutant.json"),
        "head": verification["head"], "commit_seq": verification["commits"], "mutant_observations_recorded": 0,
        "previous_preregistration_head": old_prereg["head"], "previous_harness_head": old_registration["head"],
        "previous_failed_attempts": 3, "observer_failure": "intact symbol pool initially applied to mutant RVAs",
        "identity_record_result": identity_result,
    }
    _write(ROOT / "violation-preregistration.json", prereg)
    registration = {
        "schema": "pgkg-d05-violation-collection-registration-v2", "harness_revision": revision_id,
        "failed_attempt_observations": {"mutant-concurrent-unique": failure_id},
        "symbol_pool_path": "symbol_pool_mutant.json", "symbol_pool_sha256": sha256(ROOT / "symbol_pool_mutant.json"),
        "head": prereg["head"], "commit_seq": prereg["commit_seq"], "record_result": identity_result,
        "harness_head": identity_result["commit_hash"], "harness_commit_seq": identity_result["seq"],
        "predictions_modified": False, "protocol_sha256": prereg["protocol_sha256"],
        "valid_mutant_observations_imported_before_registration": 0,
        "evidence": prereg["evidence"],
    }
    _write(ROOT / "violation-collection-registration.json", registration)
    _write(PROJECT / "demo/d05-violation-preregistration-export.json", graph.store.export())
    print(json.dumps({"head": prereg["head"], "commit_seq": prereg["commit_seq"], "build": prereg["build"],
                      "predictions": prediction_ids, "v1_crash_preserved": True,
                      "mutant_observations_recorded": 0}, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
