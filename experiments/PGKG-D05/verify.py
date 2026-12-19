#!/usr/bin/env python3
"""Independently recompute D05 outcomes and verify graph/raw-evidence identity."""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from analysis import evaluate_files  # noqa: E402
from timegraph.adapters.pgkg_d05 import verify_evidence  # noqa: E402
from timegraph.core import TimeGraph  # noqa: E402

ROOT = Path(__file__).resolve().parent
DATABASE = PROJECT / "demo/d05-timegraph.db"
REPORT = PROJECT / "demo/d05-report.json"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def verify_raw_run(run_dir: Path, planned: dict[str, Any], prereg: dict[str, Any], pool: dict[str, Any]) -> dict[str, Any]:
    run = load(run_dir / "run.json")
    messages = load(run_dir / "frida-messages.json")
    lines = [line.strip() for line in (run_dir / "second-inserter.stdout").read_text(encoding="utf-8").splitlines() if line.strip()]
    stderr = (run_dir / "second-inserter.stderr").read_text(encoding="utf-8")
    match = re.search(r"SQLSTATE:\s*([0-9A-Z]{5})", stderr)
    if match is None:
        match = re.search(r"^ERROR:\s*([0-9A-Z]{5})", stderr, re.MULTILINE)
    if "D05_B_INSERT_END" in lines:
        begin = lines.index("D05_B_INSERT_BEGIN")
        end = lines.index("D05_B_INSERT_END")
        result = {"success": True, "sqlstate": None,
                  "returned_ids": [int(line) for line in lines[begin + 1:end] if line.isdigit()]}
    else:
        result = {"success": False, "sqlstate": match.group(1) if match else None, "returned_ids": []}
    recorded_result = run.get("result") or {}
    entries = [item for item in messages if item.get("kind") == "enter"]
    leaves = [item for item in messages if item.get("kind") == "leave"]
    counts: dict[str, int] = {}
    for item in entries:
        target = item.get("target")
        counts[target] = counts.get(target, 0) + 1
    ready = next((item for item in messages if item.get("kind") == "ready"), {})
    trace = run.get("trace") or {}
    checks = {
        "identity": run.get("run_id") == planned["run_id"] and run.get("workload") == planned["workload"],
        "build": run.get("build", {}).get("sha256") == prereg["build"]["binary_sha256"]
                 and run.get("loaded_image", {}).get("exe_sha256") == prereg["build"]["binary_sha256"],
        "sql_result": all(recorded_result.get(key) == value for key, value in result.items()),
        "final_rows": run.get("final_rows") == load(run_dir / "final-rows.json"),
        "raw_trace_hash": trace.get("raw_messages", {}).get("sha256") == sha256(run_dir / "frida-messages.json"),
        "entry_count": trace.get("entry_count") == len(entries),
        "leave_count": trace.get("leave_count") == len(leaves),
        "target_counts": trace.get("target_entry_counts", {}) == dict(sorted(counts.items())),
        "observer_ready": trace.get("ready") is True and bool(ready),
        "all_targets_attached": ready.get("attached") == pool["target_count"] == ready.get("candidateCount"),
        "bounded_scope": trace.get("whole_system_trace") is False,
    }
    return {"valid": all(checks.values()), "checks": checks}


def main() -> int:
    graph = TimeGraph(DATABASE)
    report = load(REPORT)
    prereg = load(ROOT / "preregistration.json")
    protocol = load(ROOT / "protocol.json")
    pool = load(ROOT / "symbol_pool.json")
    registration_path = ROOT / "collection-registration.json"
    registration = load(registration_path) if registration_path.is_file() else None
    evaluation = evaluate_files(ROOT / "evidence/runs", ROOT / "protocol.json")
    evaluation["protocol_sha256"] = sha256(ROOT / "protocol.json")
    evidence = verify_evidence(graph, ROOT)
    store = graph.store.verify()
    raw_runs = {
        planned["run_id"]: verify_raw_run(ROOT / "evidence/runs" / planned["run_id"], planned, prereg, pool)
        for planned in protocol["run_order"]
    }
    prereg_export = load(PROJECT / "demo/d05-preregistration-export.json")
    preregistration_observation_free = not any(obj["kind"] == "Observation" for obj in prereg_export["objects"])
    registration_commit_valid = registration is None or any(
        item["seq"] == registration["commit_seq"] and item["commit_hash"] == registration["head"]
        for item in graph.store.export()["commits"]
    )
    parser_failures_preserved = registration is None or all(
        graph.store.get(identifier)["payload"].get("valid") is False
        and graph.store.get(identifier)["payload"].get("target_workload_executed") is True
        for identifier in registration["parser_failure_observations"].values()
    )
    checks = {
        "report_pass": report["status"].startswith("PASS"),
        "evaluation_recomputed_exactly": evaluation == report["evaluation"],
        "raw_run_consistency": all(item["valid"] for item in raw_runs.values()),
        "evidence": evidence,
        "store": store,
        "semantic_head_present_in_hash_chain": any(
            item["commit_hash"] == report["verification"]["store"]["head"]
            for item in graph.store.export()["commits"]
        ),
        "protocol_hash_matches": prereg["protocol_sha256"] == sha256(ROOT / "protocol.json"),
        "symbol_pool_hash_matches": prereg["symbol_pool_sha256"] == sha256(ROOT / "symbol_pool.json"),
        "three_runs": len(report["runs"]) == 3 and set(raw_runs) == {item["run_id"] for item in protocol["run_order"]},
        "invalid_runs_produce_unknown": all(run["valid"] for run in report["runs"]) or all(
            value["status"] == "unknown_in" for value in evaluation["predictions"].values()
        ),
        "predictions_preregistered": all(graph.store.get(identifier)["payload"]["preregistered"] for identifier in prereg["predictions"].values()),
        "predictions_unchanged": all(
            graph.store.get(identifier)["payload"]["statement"] == protocol["predictions"][name]["statement"]
            for name, identifier in prereg["predictions"].items()
        ),
        "predictions_do_not_name_mechanism": all(
            graph.store.get(identifier)["payload"].get("mechanism_named") is False
            for identifier in prereg["predictions"].values()
        ),
        "ordering": report["verification"]["prediction_observation_assessment_order_valid"],
        "harness_ordering": report["verification"]["harness_registration_order_valid"],
        "registration_commit_valid": registration_commit_valid,
        "parser_failures_preserved": parser_failures_preserved,
        "no_target_rerun_after_repair": registration is None or registration["target_workloads_rerun"] == 0,
        "preregistration_observation_free": preregistration_observation_free,
        "no_open_world_claim": report["scope"]["automatic_open_world_discovery"] is False,
        "no_new_mechanism_claim": report["scope"]["newly_discovered_postgresql_mechanism"] is False,
        "candidate_not_formulated_at_semantic_stage": report["scope"]["mechanism_candidate_formulated"] is False,
        "synthetic_violation_not_claimed": report["scope"]["synthetic_violation_executed"] is False,
        "bounded_not_whole_system_trace": report["scope"]["whole_system_trace"] is False,
    }
    valid = all(value if isinstance(value, bool) else value["valid"] for value in checks.values())
    output = {"valid": valid, "checks": checks, "raw_runs": raw_runs,
              "statuses": {name: value["status"] for name, value in evaluation["predictions"].items()}}
    text = json.dumps(output, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    (ROOT / "independent-verification.json").write_text(text, encoding="utf-8")
    print(text, end="")
    return 0 if valid else 1


if __name__ == "__main__":
    raise SystemExit(main())
