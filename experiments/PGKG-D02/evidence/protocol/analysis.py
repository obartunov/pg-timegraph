"""Deterministic D02 oracle evaluation over immutable run observations."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

PREDICTIONS = (
    "activation-conditions",
    "retained-control",
    "invalidated-semantics",
    "obligation-candidate",
)


def load_protocol(path: str | Path) -> dict[str, Any]:
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if value.get("schema") != "pgkg-d02-protocol-v1":
        raise ValueError("unsupported D02 protocol")
    return value


def load_runs(runs_dir: str | Path, protocol: dict[str, Any]) -> dict[str, dict[str, Any]]:
    root = Path(runs_dir)
    expected = {item["run_id"]: item for item in protocol["run_order"]}
    runs = {}
    for run_id, planned in expected.items():
        run = json.loads((root / run_id / "run.json").read_text(encoding="utf-8"))
        if run["run_id"] != run_id or run["build_name"] != planned["build"] or run["workload"] != planned["workload"]:
            raise ValueError(f"run identity mismatch: {run_id}")
        runs[run_id] = run
    actual = {path.parent.name for path in root.glob("*/run.json")}
    if actual != set(expected):
        raise ValueError(f"run matrix mismatch: expected={sorted(expected)}, actual={sorted(actual)}")
    return runs


def _result(status: str, reason: str, **values: Any) -> dict[str, Any]:
    return {"status": status, "reason": reason, **values}


def _returned(run: dict[str, Any]) -> list[int]:
    return (run.get("result") or {}).get("returned_v", [])


def _final(run: dict[str, Any]) -> dict[str, Any]:
    return run.get("final_row") or {}


def _entries(run: dict[str, Any]) -> int:
    return (run.get("trace") or {}).get("entry_count", 0)


def _documented_result(run: dict[str, Any]) -> bool:
    workload = run["workload"]
    final = _final(run)
    if workload == "sequential":
        return _returned(run) == [10] and final == {"id": 1, "eligible": True, "v": 10}
    if workload == "concurrent-retained":
        return _returned(run) == [11] and final == {"id": 1, "eligible": True, "v": 11}
    if workload == "concurrent-invalidated":
        return _returned(run) == [] and final == {"id": 1, "eligible": False, "v": 1}
    raise ValueError(f"unknown workload: {workload}")


def evaluate(runs: dict[str, dict[str, Any]], protocol: dict[str, Any]) -> dict[str, Any]:
    expected = {item["run_id"] for item in protocol["run_order"]}
    if set(runs) != expected:
        raise ValueError("run matrix mismatch")
    intact = {name: runs[f"intact-{name}"] for name in protocol["workloads"]}
    mutant = {name: runs[f"mutant-{name}"] for name in protocol["workloads"]}
    results: dict[str, dict[str, Any]] = {}

    intact_valid = all(run["valid"] for run in intact.values())
    activation_clauses = {
        "sequential_has_no_epq": _entries(intact["sequential"]) == 0,
        "retained_activates_epq": _entries(intact["concurrent-retained"]) >= 1,
        "invalidated_activates_epq": _entries(intact["concurrent-invalidated"]) >= 1,
        "concurrency_guards_hold": all(intact[name]["wait_guard"] for name in ("concurrent-retained", "concurrent-invalidated")),
    }
    if not intact_valid:
        results["activation-conditions"] = _result(
            "unknown_in", "A required intact run or concurrency observation is invalid.",
            clauses=activation_clauses,
        )
    else:
        results["activation-conditions"] = _result(
            "supported_in" if all(activation_clauses.values()) else "refuted_in",
            "Valid intact traces are evaluated against the frozen activation conjunction.",
            clauses=activation_clauses,
        )
    activation_supported = results["activation-conditions"]["status"] == "supported_in"

    retained_runs = [intact["concurrent-retained"], mutant["concurrent-retained"]]
    retained_clauses = {
        "both_builds_return_v11": all(_returned(run) == [11] for run in retained_runs),
        "both_builds_finish_v11": all(_final(run) == {"id": 1, "eligible": True, "v": 11} for run in retained_runs),
        "intact_activation_observed": _entries(intact["concurrent-retained"]) >= 1,
        "wait_guards_hold": all(run["wait_guard"] for run in retained_runs),
    }
    if not all(run["valid"] for run in retained_runs):
        results["retained-control"] = _result(
            "unknown_in", "A retained run or its concurrency guard is invalid.", clauses=retained_clauses,
        )
    else:
        results["retained-control"] = _result(
            "supported_in" if all(retained_clauses.values()) else "refuted_in",
            "The retained control tests whether concurrency alone distinguishes necessity.",
            clauses=retained_clauses,
        )

    all_valid = all(run["valid"] for run in runs.values())
    intact_semantics = all(_documented_result(run) for run in intact.values())
    mutant_controls = all(_documented_result(mutant[name]) for name in ("sequential", "concurrent-retained"))
    controls = {
        "all_runs_valid": all_valid,
        "intact_activation_supported": activation_supported,
        "intact_documented_semantics": intact_semantics,
        "mutant_sequential_and_retained_controls": mutant_controls,
    }
    mutant_invalidated = mutant["concurrent-invalidated"]
    violation_clauses = {
        "mutant_returns_v11": _returned(mutant_invalidated) == [11],
        "mutant_preserves_ineligible_v1": _final(mutant_invalidated) == {"id": 1, "eligible": False, "v": 1},
    }
    if not all(controls.values()):
        results["invalidated-semantics"] = _result(
            "unknown_in", "A required validity, activation or semantic control is not established.",
            controls=controls, violation_clauses=violation_clauses,
        )
    else:
        results["invalidated-semantics"] = _result(
            "supported_in" if all(violation_clauses.values()) else "refuted_in",
            "All controls hold; only the synthetic-violation outcome decides this prediction.",
            controls=controls, violation_clauses=violation_clauses,
        )

    obligation_clauses = {
        "activation_supported": activation_supported,
        "retained_control_supported": results["retained-control"]["status"] == "supported_in",
        "invalidated_semantics_supported": results["invalidated-semantics"]["status"] == "supported_in",
        "mutant_invalidated_has_no_epq_entry": _entries(mutant_invalidated) == 0,
        "intact_and_mutant_have_distinct_outcomes": _documented_result(intact["concurrent-invalidated"]) and not _documented_result(mutant_invalidated),
    }
    if results["invalidated-semantics"]["status"] == "refuted_in" and all_valid and intact_semantics and mutant_controls:
        status = "refuted_in"
        reason = "Applicable controls show that the synthetic skip did not produce the predicted semantic violation."
    elif all(obligation_clauses.values()):
        status = "supported_in"
        reason = "The scoped synthetic-violation witness separates activation from necessity; no universal proof is claimed."
    else:
        status = "unknown_in"
        reason = "Activation, skip or semantic-control evidence is insufficient for the obligation candidate."
    results["obligation-candidate"] = _result(status, reason, clauses=obligation_clauses)

    return {
        "schema": "pgkg-d02-assessment-input-v1",
        "predictions": results,
        "run_count": len(runs),
        "all_runs_valid": all_valid,
        "observed_runs": {
            run_id: {
                "valid": run["valid"], "returned_v": _returned(run),
                "final_row": _final(run), "epq_entries": _entries(run),
                "wait_guard": run["wait_guard"],
            } for run_id, run in sorted(runs.items())
        },
    }


def evaluate_files(runs_dir: str | Path, protocol_path: str | Path) -> dict[str, Any]:
    protocol = load_protocol(protocol_path)
    return evaluate(load_runs(runs_dir, protocol), protocol)
