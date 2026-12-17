#!/usr/bin/env python3
"""Register mutant-specific symbols and preserve observer-induced failed runs."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT))
from timegraph.adapters.pgkg_d05 import _evidence, _load, _write, sha256  # noqa: E402
from timegraph.core import TimeGraph, obj, rel  # noqa: E402


def main() -> int:
    graph = TimeGraph(PROJECT / "demo/d05-timegraph.db")
    prereg = _load(ROOT / "violation-preregistration.json")
    protocol = _load(ROOT / "violation-protocol.json")
    if graph.store.verify()["head"] != prereg["head"]:
        raise RuntimeError("violation harness is already registered or graph head differs")
    if (ROOT / "violation-collection-registration.json").exists() or (ROOT / "evidence/violation-runs").exists():
        raise RuntimeError("valid violation collection state already exists")
    for name, identifier in prereg["predictions"].items():
        if graph.store.get(identifier)["payload"]["statement"] != protocol["predictions"][name]["statement"]:
            raise RuntimeError(f"prediction changed: {name}")

    harness = ROOT / "evidence/violation-harness-v2"
    harness.mkdir(exist_ok=True)
    for name in ("collect.py", "collect_violation.py", "analysis_violation.py",
                 "finalize_violation.py", "verify_violation.py", "register_violation_harness.py",
                 "symbol_pool_mutant.json"):
        shutil.copyfile(ROOT / name, harness / name)
    shutil.copyfile(PROJECT / "timegraph/adapters/pgkg_d05_violation.py", harness / "pgkg_d05_violation_adapter.py")
    evidence = {}
    for subtree in ("failed-attempts/violation-v1", "violation-harness-v2"):
        for path in sorted(item for item in (ROOT / "evidence" / subtree).rglob("*") if item.is_file()):
            relative = path.relative_to(ROOT / "evidence").as_posix()
            evidence[relative] = _evidence(relative, path)

    revision_id = "harness:pgkg-d05:mutant-elf-pool-v2"
    objects = [*evidence.values(), obj("HarnessRevision", revision_id, {
        "reason": "Collector v1 applied intact RVAs to the mutant. Mutant ELF symbols were re-derived from the exact mutant binary.",
        "intact_symbol_pool_sha256": prereg["symbol_pool_sha256"],
        "mutant_symbol_pool_sha256": sha256(ROOT / "symbol_pool_mutant.json"),
        "protocol_modified": False, "predictions_modified": False,
        "failed_target_workloads_executed": 3,
        "failed_runs_have_sql_semantic_result": False,
        "valid_mutant_observations_imported_before_registration": 0,
    })]
    relations = [
        rel("derived_from", revision_id, evidence["violation-harness-v2/symbol_pool_mutant.json"]["id"]),
        rel("derived_from", revision_id, evidence["violation-harness-v2/collect_violation.py"]["id"]),
        rel("derived_from", revision_id, prereg["evidence"]["violation/collect_violation.py"], {"stage": "replaces-observer-pool"}),
    ]
    failure_observations = {}
    for planned in protocol["run_order"]:
        run_id = planned["run_id"]
        prefix = f"failed-attempts/violation-v1/runs/{run_id}/"
        run = _load(ROOT / "evidence" / prefix / "run.json")
        if run["valid"] or run["trace"]["entry_count"] != 0 or not run["trace"]["agent_errors"]:
            raise RuntimeError(f"failed observer attempt does not match preserved failure shape: {run_id}")
        observation_id = f"observation:pgkg-d05:mutant-observer-failure:{run_id}"
        failure_observations[run_id] = observation_id
        objects.append(obj("Observation", observation_id, {
            "projection": "wrong-binary-symbol-pool-and-backend-crash",
            "observer": {"kind": "Frida attach using intact RVAs on mutant"},
            "valid": False, "target_workload_executed": True, "sql_semantic_result": False,
            "values": {"errors": run["errors"], "attach_errors": len(run["trace"]["agent_errors"]),
                       "attached_count": run["trace"]["attached_count"], "entry_count": run["trace"]["entry_count"]},
            "limitations": ["Observer-induced failure is not a synthetic SQL-semantic violation.",
                            "No necessity or SQL outcome is inferred from this attempt."],
        }))
        relations.append(rel("observes", observation_id, prereg["build"]["id"]))
        for relative, item in evidence.items():
            if relative.startswith(prefix):
                relations.append(rel("derived_from", observation_id, item["id"], {"artifact": relative[len(prefix):]}))
    result = graph.record(objects, relations, metadata={"operation": "pgkg_d05_violation_harness_revision",
                                                       "predictions_modified": False, "failed_attempts": 3})
    verification = graph.store.verify()
    registration = {
        "schema": "pgkg-d05-violation-collection-registration-v1",
        "harness_revision": revision_id, "failed_attempt_observations": failure_observations,
        "symbol_pool_path": "symbol_pool_mutant.json", "symbol_pool_sha256": sha256(ROOT / "symbol_pool_mutant.json"),
        "head": verification["head"], "commit_seq": verification["commits"], "record_result": result,
        "predictions_modified": False, "protocol_sha256": prereg["protocol_sha256"],
        "valid_mutant_observations_imported_before_registration": 0,
        "failed_attempts_preserved": 3,
        "evidence": {key: item["id"] for key, item in evidence.items()},
    }
    _write(ROOT / "violation-collection-registration.json", registration)
    print(json.dumps({"head": registration["head"], "commit_seq": registration["commit_seq"],
                      "failed_attempts_preserved": 3, "predictions_modified": False,
                      "mutant_symbol_pool_sha256": registration["symbol_pool_sha256"]}, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
