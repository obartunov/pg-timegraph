#!/usr/bin/env python3
"""Register the repaired D01 observer and preserved pre-workload failures."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT))
from timegraph.adapters.pgkg_d01 import _evidence, _load, _write  # noqa: E402
from timegraph.core import TimeGraph, obj, rel  # noqa: E402


def main() -> int:
    database = PROJECT / "demo/d01-timegraph.db"
    graph = TimeGraph(database)
    prereg = _load(ROOT / "preregistration.json")
    protocol = _load(ROOT / "protocol.json")
    if graph.store.verify()["head"] != prereg["head"]:
        raise RuntimeError("harness revision is already registered or graph head differs")
    if (ROOT / "collection-registration.json").exists() or (ROOT / "evidence/runs").exists():
        raise RuntimeError("refusing to register over an existing collection state")
    if graph.store.objects("Observation"):
        raise RuntimeError("target observations must not precede harness registration")
    for name, statement in ((name, graph.store.get(identifier)["payload"]["statement"]) for name, identifier in prereg["predictions"].items()):
        if statement != protocol["predictions"][name]["statement"]:
            raise RuntimeError(f"prediction changed: {name}")

    harness = ROOT / "evidence/harness-v2"
    harness.mkdir(exist_ok=True)
    for name in ("collect.py", "frida_agent.js", "analysis.py", "finalize.py", "verify.py", "register_harness.py"):
        shutil.copyfile(ROOT / name, harness / name)
    shutil.copyfile(PROJECT / "timegraph/adapters/pgkg_d01.py", harness / "pgkg_d01_adapter.py")

    evidence = {}
    for subtree in ("failed-attempts/frida-v1", "harness-v2"):
        for path in sorted(item for item in (ROOT / "evidence" / subtree).rglob("*") if item.is_file()):
            relative = path.relative_to(ROOT / "evidence").as_posix()
            evidence[relative] = _evidence(relative, path)
    revision_id = "harness:pgkg-d01:frida-agent-v2"
    objects = [*evidence.values(), obj("HarnessRevision", revision_id, {
        "reason": "Frida 17.31.1 rejected Module.findBaseAddress; Process.getModuleByName(...).base was validated before any D01 UPDATE.",
        "observer_scope": "EvalPlanQual entry/exit in the second updater backend only",
        "readiness_debug": "harness-v2/agent-readiness-debug.log",
        "protocol_modified": False, "predictions_modified": False,
        "target_workload_observations_before_registration": 0,
    })]
    relations = [
        rel("derived_from", revision_id, evidence["harness-v2/frida_agent.js"]["id"]),
        rel("derived_from", revision_id, evidence["harness-v2/collect.py"]["id"]),
        rel("derived_from", revision_id, evidence["harness-v2/agent-readiness-debug.log"]["id"]),
        rel("derived_from", revision_id, prereg["evidence"]["protocol/frida_agent.js"], {"stage": "replaces-observer-api"}),
    ]
    failed_observations = {}
    for planned in protocol["run_order"]:
        run_id = planned["run_id"]
        prefix = f"failed-attempts/frida-v1/runs/{run_id}/"
        run = _load(ROOT / "evidence" / prefix / "run.json")
        stdout = (ROOT / "evidence" / prefix / "second-updater.stdout").read_text(encoding="utf-8")
        if run["result"] is not None or "D01_B_UPDATE_BEGIN" in stdout:
            raise RuntimeError(f"failed attempt contains a target workload result: {run_id}")
        observation_id = f"observation:pgkg-d01:harness-failure:{run_id}"
        failed_observations[run_id] = observation_id
        objects.append(obj("Observation", observation_id, {
            "projection": "observer-readiness-failure-before-target-workload",
            "observer": {"kind": "Frida agent readiness guard"},
            "valid": False, "target_workload_executed": False,
            "values": {"errors": run["errors"], "epq_entries": run["trace"]["entry_count"]},
            "limitations": ["No activation, SQL-semantics or necessity inference is available from this failed attempt."],
        }))
        relations.append(rel("observes", observation_id, prereg["builds"][planned["build"]]["id"]))
        for relative, item in evidence.items():
            if relative.startswith(prefix):
                relations.append(rel("derived_from", observation_id, item["id"], {"artifact": relative[len(prefix):]}))
    result = graph.record(objects, relations, metadata={
        "operation": "pgkg_d01_harness_revision_before_workloads",
        "target_workload_observations": 0, "predictions_modified": False,
    })
    verification = graph.store.verify()
    registration = {
        "schema": "pgkg-d01-collection-registration-v1",
        "harness_revision": revision_id, "failed_attempt_observations": failed_observations,
        "head": verification["head"], "commit_seq": verification["commits"],
        "record_result": result, "predictions_modified": False,
        "protocol_sha256": prereg["protocol_sha256"],
        "target_workload_observations_before_registration": 0,
        "evidence": {key: item["id"] for key, item in evidence.items()},
    }
    _write(ROOT / "collection-registration.json", registration)
    print(json.dumps({
        "head": registration["head"], "commit_seq": registration["commit_seq"],
        "failed_attempts": len(failed_observations), "target_workload_observations": 0,
        "predictions_modified": False,
    }, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
