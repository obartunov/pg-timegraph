"""Frozen D05 semantic oracles and descriptive runtime contrast."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

PREDICTIONS = ("unique-semantics", "unique-wait-and-negative-control")


def load_protocol(path: str | Path) -> dict[str, Any]:
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if value.get("schema") != "pgkg-d05-protocol-v1":
        raise ValueError("unsupported D05 protocol")
    return value


def load_runs(runs_dir: str | Path, protocol: dict[str, Any]) -> dict[str, dict[str, Any]]:
    root = Path(runs_dir)
    expected = {item["run_id"]: item for item in protocol["run_order"]}
    runs = {}
    for run_id, planned in expected.items():
        run = json.loads((root / run_id / "run.json").read_text(encoding="utf-8"))
        if run["run_id"] != run_id or run["workload"] != planned["workload"]:
            raise ValueError(f"run identity mismatch: {run_id}")
        runs[run_id] = run
    actual = {path.parent.name for path in root.glob("*/run.json")}
    if actual != set(expected):
        raise ValueError(f"run matrix mismatch: expected={sorted(expected)}, actual={sorted(actual)}")
    return runs


def _ids(run: dict[str, Any]) -> list[int]:
    return [row["id"] for row in (run.get("final_rows") or [])]


def _result(status: str, reason: str, **values: Any) -> dict[str, Any]:
    return {"status": status, "reason": reason, **values}


def evaluate(runs: dict[str, dict[str, Any]], protocol: dict[str, Any]) -> dict[str, Any]:
    expected = {item["run_id"] for item in protocol["run_order"]}
    if set(runs) != expected:
        raise ValueError("run matrix mismatch")
    sequential = runs["intact-sequential-duplicate"]
    unique = runs["intact-concurrent-unique"]
    distinct = runs["intact-concurrent-distinct"]
    all_valid = all(run.get("valid") is True for run in runs.values())
    sequential_result = sequential.get("result") or {}
    unique_result = unique.get("result") or {}
    distinct_result = distinct.get("result") or {}
    semantic_clauses = {
        "sequential_duplicate_sqlstate": sequential_result.get("sqlstate") == "23505",
        "concurrent_duplicate_sqlstate": unique_result.get("sqlstate") == "23505",
        "sequential_retains_one": _ids(sequential) == [1],
        "concurrent_retains_one": _ids(unique) == [1],
        "distinct_succeeds": distinct_result.get("success") is True and distinct_result.get("returned_ids") == [2],
        "distinct_retains_both": _ids(distinct) == [1, 2],
    }
    ordering_clauses = {
        "duplicate_wait_before_commit": unique["wait_guard"] and unique["first_commit_sent"] and not unique["completed_before_first_commit"],
        "distinct_completed_before_commit": distinct["completed_before_first_commit"] and distinct["first_commit_sent"],
    }
    if not all_valid:
        semantics = _result("unknown_in", "A required run or SQL/final-row observation is invalid.", clauses=semantic_clauses)
        ordering = _result("unknown_in", "A required run or causal-order observation is invalid.", clauses=ordering_clauses)
    else:
        semantics = _result("supported_in" if all(semantic_clauses.values()) else "refuted_in",
                            "Valid SQL outcomes are compared with constraint semantics.", clauses=semantic_clauses)
        ordering = _result("supported_in" if all(ordering_clauses.values()) else "refuted_in",
                           "Valid lock-wait and completion ordering is compared with the frozen predicates.", clauses=ordering_clauses)
    counts = {
        run_id: (run.get("trace") or {}).get("target_entry_counts", {})
        for run_id, run in sorted(runs.items())
    }
    all_targets = sorted({target for values in counts.values() for target in values})
    contrast = []
    for target in all_targets:
        row = {run_id: counts[run_id].get(target, 0) for run_id in counts}
        if len(set(row.values())) > 1:
            contrast.append({"target": target, "entries_by_run": row})
    contrast.sort(key=lambda item: (-sum(item["entries_by_run"].values()), item["target"]))
    return {
        "schema": "pgkg-d05-assessment-input-v1",
        "predictions": {"unique-semantics": semantics, "unique-wait-and-negative-control": ordering},
        "run_count": len(runs), "all_runs_valid": all_valid,
        "runtime_contrast": {
            "note": "Descriptive activation contrast only; no target is promoted to necessity from these counts.",
            "targets_with_different_activation": contrast,
        },
        "observed_runs": {
            run_id: {
                "valid": run["valid"], "result": run["result"], "final_rows": run["final_rows"],
                "wait_guard": run["wait_guard"], "completed_before_first_commit": run["completed_before_first_commit"],
                "trace_entries": run["trace"]["entry_count"], "active_targets": len(run["trace"].get("target_entry_counts", {})),
            } for run_id, run in sorted(runs.items())
        },
    }


def evaluate_files(runs_dir: str | Path, protocol_path: str | Path) -> dict[str, Any]:
    protocol = load_protocol(protocol_path)
    return evaluate(load_runs(runs_dir, protocol), protocol)
