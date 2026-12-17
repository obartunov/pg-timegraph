"""Frozen D05-V1 mutation-scope, SQL-violation and necessity oracles."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

PREDICTIONS = ("mutation-scope", "synthetic-violation")


def load_runs(runs_dir: str | Path, protocol: dict[str, Any]) -> dict[str, dict[str, Any]]:
    root = Path(runs_dir)
    expected = {item["run_id"]: item for item in protocol["run_order"]}
    runs = {}
    for run_id, planned in expected.items():
        run = json.loads((root / run_id / "run.json").read_text(encoding="utf-8"))
        if run["run_id"] != run_id or run["workload"] != planned["workload"] or run["build_name"] != "mutant":
            raise ValueError(f"mutant run identity mismatch: {run_id}")
        runs[run_id] = run
    actual = {path.parent.name for path in root.glob("*/run.json")}
    if actual != set(expected):
        raise ValueError(f"mutant run matrix mismatch: expected={sorted(expected)}, actual={sorted(actual)}")
    return runs


def _ids(run: dict[str, Any]) -> list[int]:
    return [row["id"] for row in (run.get("final_rows") or [])]


def _count(run: dict[str, Any], target: str) -> int:
    return (run.get("trace") or {}).get("target_entry_counts", {}).get(target, 0)


def _result(status: str, reason: str, **values: Any) -> dict[str, Any]:
    return {"status": status, "reason": reason, **values}


def evaluate(runs: dict[str, dict[str, Any]], protocol: dict[str, Any], intact: dict[str, Any], intact_runs: dict[str, dict[str, Any]]) -> dict[str, Any]:
    expected = {item["run_id"] for item in protocol["run_order"]}
    if set(runs) != expected:
        raise ValueError("mutant run matrix mismatch")
    sequential = runs["mutant-sequential-duplicate"]
    unique = runs["mutant-concurrent-unique"]
    distinct = runs["mutant-concurrent-distinct"]
    seq_result = sequential.get("result") or {}
    unique_result = unique.get("result") or {}
    distinct_result = distinct.get("result") or {}
    all_valid = intact.get("all_runs_valid") is True and all(run.get("valid") is True for run in runs.values())
    scope_clauses = {
        "sequential_initial_check": _count(sequential, "_bt_check_unique") == 1,
        "distinct_initial_check": _count(distinct, "_bt_check_unique") == 1,
        "concurrent_only_initial_check": _count(unique, "_bt_check_unique") == 1,
        "concurrent_wait_preserved": _count(unique, "WaitOnLock") == 1 and _count(unique, "ProcSleep") == 1,
        "concurrent_wait_guard": unique["wait_guard"] and unique["first_commit_sent"] and not unique["completed_before_first_commit"],
        "postwait_insertion_reached": _count(unique, "_bt_insertonpg") == 1,
    }
    semantic_clauses = {
        "sequential_still_rejects": seq_result.get("sqlstate") == "23505" and _ids(sequential) == [1],
        "distinct_still_succeeds": distinct_result.get("success") is True and distinct_result.get("returned_ids") == [2] and _ids(distinct) == [1, 2],
        "concurrent_duplicate_incorrectly_succeeds": unique_result.get("success") is True and unique_result.get("returned_ids") == [1],
        "two_committed_duplicate_rows": _ids(unique) == [1, 1],
        "intact_semantics_remain_supported": all(value["status"] == "supported_in" for value in intact.get("predictions", {}).values()),
    }
    if not all_valid:
        scope = _result("unknown_in", "A required intact/mutant run, trace or concurrency guard is invalid.", clauses=scope_clauses)
        semantics = _result("unknown_in", "A required intact/mutant SQL or final-row observation is invalid.", clauses=semantic_clauses)
    else:
        scope = _result("supported_in" if all(scope_clauses.values()) else "refuted_in",
                        "Valid broad traces are compared with the frozen mutation-shape predicates.", clauses=scope_clauses)
        semantics = _result("supported_in" if all(semantic_clauses.values()) else "refuted_in",
                            "Valid SQL outcomes are compared with the frozen synthetic-violation matrix.", clauses=semantic_clauses)
    predictions = {"mutation-scope": scope, "synthetic-violation": semantics}
    necessity_clauses = {
        "mutation_scope_supported": scope["status"] == "supported_in",
        "synthetic_violation_supported": semantics["status"] == "supported_in",
        "exact_postwait_recheck_contrast": _count(intact_runs["intact-concurrent-unique"], "_bt_check_unique") == 2 and _count(unique, "_bt_check_unique") == 1,
    }
    necessity = _result("supported_in" if all_valid and all(necessity_clauses.values()) else
                        ("unknown_in" if not all_valid else "refuted_in"),
                        "Candidate necessity follows only from intact semantics, preserved mutation shape and the synthetic SQL violation.",
                        clauses=necessity_clauses)
    return {
        "schema": "pgkg-d05-violation-assessment-input-v1",
        "predictions": predictions, "candidate_necessity": necessity,
        "run_count": len(runs), "all_runs_valid": all_valid,
        "observed_runs": {
            run_id: {"valid": run["valid"], "result": run["result"], "final_rows": run["final_rows"],
                     "wait_guard": run["wait_guard"], "trace_entries": run["trace"]["entry_count"],
                     "check_unique_entries": _count(run, "_bt_check_unique"),
                     "wait_on_lock_entries": _count(run, "WaitOnLock"),
                     "insertonpg_entries": _count(run, "_bt_insertonpg")}
            for run_id, run in sorted(runs.items())
        },
    }


def evaluate_files(root: str | Path) -> dict[str, Any]:
    root = Path(root)
    protocol = json.loads((root / "violation-protocol.json").read_text(encoding="utf-8"))
    spec = importlib.util.spec_from_file_location("pgkg_d05_semantic_analysis_for_violation", root / "analysis.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    semantic_protocol = module.load_protocol(root / "protocol.json")
    intact_runs = module.load_runs(root / "evidence/runs", semantic_protocol)
    intact = module.evaluate(intact_runs, semantic_protocol)
    return evaluate(load_runs(root / "evidence/violation-runs", protocol), protocol, intact, intact_runs)
