"""Deterministic B03 oracle evaluation; no raw-result rewriting."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

PREDICTIONS = (
    "hot-reuse-write-amplification",
    "high-churn-mechanism",
    "high-churn-foreground",
    "maxwritten-diagnostic",
)


def load_protocol(path: str | Path) -> dict[str, Any]:
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if value.get("schema") != "pgkg-b03-protocol-v1":
        raise ValueError("unsupported B03 protocol")
    return value


def _ratio(numerator: float, denominator: float) -> float | None:
    if denominator == 0:
        return None
    return numerator / denominator


def _mean(values: list[float]) -> float:
    if not values or not all(math.isfinite(item) for item in values):
        raise ValueError("a finite non-empty ratio set is required")
    return sum(values) / len(values)


def make_pairs(runs: list[dict[str, Any]], protocol: dict[str, Any]) -> list[dict[str, Any]]:
    by_key = {(item["repetition"], item["workload"], item["configuration"]): item for item in runs}
    pairs = []
    for repetition in (1, 2):
        for workload in ("hot-reuse", "high-churn"):
            default = by_key.get((repetition, workload, "default"))
            aggressive = by_key.get((repetition, workload, "aggressive"))
            pair = {
                "pair_id": f"r{repetition}-{workload}",
                "repetition": repetition,
                "workload": workload,
                "default_run": default["run_id"] if default else None,
                "aggressive_run": aggressive["run_id"] if aggressive else None,
                "valid": bool(default and aggressive and default.get("valid") and aggressive.get("valid")),
            }
            if pair["valid"]:
                d = default["metrics"]
                a = aggressive["metrics"]
                pair.update({
                    "total_write_ratio": _ratio(a["total_relation_normal_writes"], d["total_relation_normal_writes"]),
                    "buffers_clean_ratio": _ratio(a["bgwriter_buffers_clean"], d["bgwriter_buffers_clean"]),
                    "backend_write_ratio": _ratio(a["client_backend_writes"], d["client_backend_writes"]),
                    "p95_ratio": _ratio(a["p95_us"], d["p95_us"]),
                    "default_total_writes": d["total_relation_normal_writes"],
                    "default_backend_writes": d["client_backend_writes"],
                    "default_maxwritten_clean": d["maxwritten_clean"],
                    "aggressive_maxwritten_clean": a["maxwritten_clean"],
                    "default_disk_utilization": d["disk_utilization"],
                    "aggressive_disk_utilization": a["disk_utilization"],
                    "disk_guard": max(d["disk_utilization"], a["disk_utilization"]) < 0.90,
                    "metrics": {"default": d, "aggressive": a},
                })
            pairs.append(pair)
    expected = {(item["repetition"], item["workload"], item["configuration"]) for item in protocol["run_order"]}
    if set(by_key) != expected:
        missing = sorted(expected - set(by_key))
        extra = sorted(set(by_key) - expected)
        raise ValueError(f"run matrix mismatch; missing={missing}, extra={extra}")
    return pairs


def _result(status: str, reason: str, **values: Any) -> dict[str, Any]:
    return {"status": status, "reason": reason, **values}


def evaluate(runs: list[dict[str, Any]], protocol: dict[str, Any]) -> dict[str, Any]:
    pairs = make_pairs(runs, protocol)
    hot = [item for item in pairs if item["workload"] == "hot-reuse"]
    churn = [item for item in pairs if item["workload"] == "high-churn"]
    results: dict[str, dict[str, Any]] = {}

    applicable = all(item["valid"] and item["default_total_writes"] > 0 and item["total_write_ratio"] is not None for item in hot)
    if not applicable:
        results[PREDICTIONS[0]] = _result("unknown_in", "Hot-reuse applicability guard failed.", pairs=hot)
    else:
        write_ratio = _mean([item["total_write_ratio"] for item in hot])
        p95_ratio = _mean([item["p95_ratio"] for item in hot])
        clauses = {"write_amplification": write_ratio >= 1.25, "no_10pct_p95_benefit": p95_ratio >= 0.90}
        status = "supported_in" if all(clauses.values()) else "refuted_in"
        results[PREDICTIONS[0]] = _result(
            status, "Both hot-reuse pairs are evaluated against the frozen conjunction.",
            mean_total_write_ratio=write_ratio, mean_p95_ratio=p95_ratio, clauses=clauses, pairs=hot,
        )

    applicable = all(item["valid"] and item["default_backend_writes"] > 0 and item["backend_write_ratio"] is not None for item in churn)
    mechanism_supported = False
    if not applicable:
        results[PREDICTIONS[1]] = _result("unknown_in", "High-churn mechanism applicability guard failed.", pairs=churn)
    else:
        clean_ratio = _mean([item["buffers_clean_ratio"] for item in churn])
        backend_ratio = _mean([item["backend_write_ratio"] for item in churn])
        clauses = {"buffers_clean_doubled": clean_ratio >= 2.0, "backend_writes_reduced_25pct": backend_ratio <= 0.75}
        mechanism_supported = all(clauses.values())
        status = "supported_in" if mechanism_supported else "refuted_in"
        results[PREDICTIONS[1]] = _result(
            status, "Both high-churn pairs are evaluated against the frozen mechanism conjunction.",
            mean_buffers_clean_ratio=clean_ratio, mean_backend_write_ratio=backend_ratio,
            clauses=clauses, pairs=churn,
        )

    if not mechanism_supported or not all(item["valid"] and item["disk_guard"] for item in churn):
        results[PREDICTIONS[2]] = _result(
            "unknown_in", "Conditional antecedent or disk-saturation guard is not established.",
            mechanism_supported=mechanism_supported, pairs=churn,
        )
    else:
        p95_ratio = _mean([item["p95_ratio"] for item in churn])
        status = "supported_in" if p95_ratio <= 0.90 else "refuted_in"
        results[PREDICTIONS[2]] = _result(
            status, "The mechanism and storage guards hold; p95 is evaluated against the frozen threshold.",
            mean_p95_ratio=p95_ratio, pairs=churn,
        )

    candidates = [
        item for item in pairs
        if item["valid"] and item["aggressive_maxwritten_clean"] > item["default_maxwritten_clean"]
    ]
    if not candidates:
        results[PREDICTIONS[3]] = _result("unknown_in", "No pair exhibits the registered maxwritten_clean pattern.", pairs=pairs)
    else:
        witnesses = [item["pair_id"] for item in candidates if item["p95_ratio"] >= 0.90]
        status = "supported_in" if witnesses else "refuted_in"
        results[PREDICTIONS[3]] = _result(
            status, "The existential diagnostic is evaluated only inside the completed matrix.",
            witnesses=witnesses, candidate_pairs=[item["pair_id"] for item in candidates], pairs=pairs,
        )

    return {
        "schema": "pgkg-b03-assessment-input-v1",
        "protocol_sha256": protocol.get("sha256"),
        "predictions": results,
        "run_count": len(runs),
        "all_runs_valid": all(item.get("valid") for item in runs),
    }


def evaluate_files(runs_dir: str | Path, protocol_path: str | Path) -> dict[str, Any]:
    protocol = load_protocol(protocol_path)
    runs = [json.loads((Path(runs_dir) / item["run_id"] / "run.json").read_text(encoding="utf-8")) for item in protocol["run_order"]]
    return evaluate(runs, protocol)
