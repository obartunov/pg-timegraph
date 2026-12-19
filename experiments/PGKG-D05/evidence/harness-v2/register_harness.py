#!/usr/bin/env python3
"""Register D05 SQLSTATE parser repair without rerunning target workloads."""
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
    protocol = _load(ROOT / "protocol.json")
    if graph.store.verify()["head"] != prereg["head"]:
        raise RuntimeError("harness revision is already registered or graph head differs")
    if (ROOT / "collection-registration.json").exists():
        raise RuntimeError("collection registration already exists")
    if graph.store.objects("Observation"):
        raise RuntimeError("observations must not precede harness registration")
    for name, identifier in prereg["predictions"].items():
        if graph.store.get(identifier)["payload"]["statement"] != protocol["predictions"][name]["statement"]:
            raise RuntimeError(f"prediction changed: {name}")

    harness = ROOT / "evidence/harness-v2"
    repair_log = _load(harness / "sqlstate-repair.json")
    for name in ("collect.py", "analysis.py", "finalize.py", "verify.py",
                 "repair_sqlstate.py", "register_harness.py"):
        shutil.copyfile(ROOT / name, harness / name)
    shutil.copyfile(PROJECT / "timegraph/adapters/pgkg_d05.py", harness / "pgkg_d05_adapter.py")

    evidence = {}
    for path in sorted(item for item in harness.rglob("*") if item.is_file()):
        relative = path.relative_to(ROOT / "evidence").as_posix()
        evidence[relative] = _evidence(relative, path)
    for repair in repair_log["repairs"]:
        prefix = f"runs/{repair['run_id']}/"
        for name in ("run.derived-v1.json", "second-inserter.stdout", "second-inserter.stderr",
                     "frida-messages.json", "final-rows.json"):
            relative = prefix + name
            evidence[relative] = _evidence(relative, ROOT / "evidence" / relative)

    revision_id = "harness:pgkg-d05:sqlstate-parser-v2"
    objects = [*evidence.values(), obj("HarnessRevision", revision_id, {
        "reason": "Collector v1 did not recognize psql verbose 'ERROR:  23505:' as a SQLSTATE result.",
        "observer_scope": "SQLSTATE derivation repaired; raw workloads and broad Frida messages were not rerun or modified.",
        "protocol_modified": False, "predictions_modified": False,
        "raw_target_workloads_executed_before_registration": 3,
        "target_sql_observations_imported_before_registration": 0,
        "target_workloads_rerun": 0,
        "uncontrolled_mechanism_disclosure": "LOCATION: _bt_check_unique in verbose stderr",
        "blinding_executed": False,
    })]
    relations = [
        rel("derived_from", revision_id, evidence["harness-v2/collect.py"]["id"]),
        rel("derived_from", revision_id, evidence["harness-v2/repair_sqlstate.py"]["id"]),
        rel("derived_from", revision_id, evidence["harness-v2/sqlstate-repair.json"]["id"]),
        rel("derived_from", revision_id, prereg["evidence"]["protocol/collect.py"], {"stage": "replaces-result-parser"}),
    ]
    failure_observations = {}
    for repair in repair_log["repairs"]:
        run_id = repair["run_id"]
        prefix = f"runs/{run_id}/"
        original = _load(ROOT / "evidence" / prefix / "run.derived-v1.json")
        if original["valid"] or original["result"]["sqlstate"] is not None:
            raise RuntimeError(f"invalid original parser derivation is not preserved: {run_id}")
        current = _load(ROOT / "evidence" / prefix / "run.json")
        if not current["valid"] or current["result"]["sqlstate"] != "23505":
            raise RuntimeError(f"repaired run does not match raw UNIQUE outcome: {run_id}")
        observation_id = f"observation:pgkg-d05:parser-failure:{run_id}"
        failure_observations[run_id] = observation_id
        objects.append(obj("Observation", observation_id, {
            "projection": "collector-v1-SQLSTATE-derivation-failure",
            "observer": {"kind": "psql verbose stderr parser"},
            "valid": False, "target_workload_executed": True,
            "values": {"derived_sqlstate": None, "raw_sqlstate": "23505", "errors": original["errors"]},
            "limitations": ["The invalid v1 derivation is not used for semantic assessment.",
                            "The target workload did execute; this is not a pre-workload instrumentation failure."],
        }))
        relations.append(rel("observes", observation_id, prereg["build"]["id"]))
        for name in ("run.derived-v1.json", "second-inserter.stdout", "second-inserter.stderr",
                     "frida-messages.json", "final-rows.json"):
            relative = prefix + name
            relations.append(rel("derived_from", observation_id, evidence[relative]["id"], {"artifact": name}))

    result = graph.record(objects, relations, metadata={
        "operation": "pgkg_d05_harness_revision_after_raw_collection",
        "raw_target_workloads_executed": 3, "target_workloads_rerun": 0,
        "predictions_modified": False,
    })
    verification = graph.store.verify()
    registration = {
        "schema": "pgkg-d05-collection-registration-v1",
        "harness_revision": revision_id,
        "parser_failure_observations": failure_observations,
        "head": verification["head"], "commit_seq": verification["commits"],
        "record_result": result, "predictions_modified": False,
        "protocol_sha256": prereg["protocol_sha256"],
        "raw_target_workloads_executed_before_registration": 3,
        "target_sql_observations_imported_before_registration": 0,
        "target_workloads_rerun": 0,
        "evidence": {key: item["id"] for key, item in evidence.items()},
    }
    _write(ROOT / "collection-registration.json", registration)
    print(json.dumps({"head": registration["head"], "commit_seq": registration["commit_seq"],
                      "parser_failures_preserved": len(failure_observations),
                      "target_workloads_rerun": 0, "predictions_modified": False}, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
