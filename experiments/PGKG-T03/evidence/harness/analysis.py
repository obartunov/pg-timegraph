#!/usr/bin/env python3
"""Evaluate the frozen PGKG-T03 oracles without changing their statements."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parents[1]
KNOWN = "obligation:pgkg-t02:callback-context:gin_trgm_triconsistent:v1"
WRAPPER = "obligation:pgkg-t02:callback-context:shimTriConsistentFn:v1"


def sha256(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def dump(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def evaluate_files(root: Path = ROOT) -> dict:
    protocol = json.loads((root / "protocol.json").read_text(encoding="utf-8"))
    results = json.loads((root / "evidence/runs/gin-contexts/results.json").read_text(encoding="utf-8"))
    rows = [json.loads(line) for line in (root / "evidence/runs/gin-contexts/trace.enriched.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    run = json.loads((root / "evidence/runs/gin-contexts/run.json").read_text(encoding="utf-8"))
    prereg = json.loads((root / "preregistration.json").read_text(encoding="utf-8"))

    def events(name: str, tag: str, phase: str = "enter", context: str | None = None) -> list[dict]:
        return [row for row in rows if row.get("name") == name and row.get("tag") == tag and row.get("phase") == phase and (context is None or row["data"].get("phase") == context)]

    def identifier(row: dict, workload: str) -> int | None:
        tid = row["data"].get("tid")
        if not tid:
            return None
        return results[workload]["ctid_to_id"].get(tid["ctid"])

    def pairs(name: str, tag: str, context: str) -> list[tuple[dict, dict]]:
        leaves = {(row["name"], row["data"].get("call_id")): row for row in rows if row.get("tag") == tag and row.get("phase") == "leave"}
        return [(enter, leaves[(name, enter["data"]["call_id"])]) for enter in events(name, tag, "enter", context) if (name, enter["data"]["call_id"]) in leaves]

    predictions: dict[str, dict] = {}
    details: dict[str, dict] = {}

    tag = "pending-direct-gin"
    pending = pairs("gin_trgm_consistent", tag, "pending_heap_row")
    by_id = {identifier(enter, "pending-direct"): (enter, leave) for enter, leave in pending}
    prefilter_false = {identifier(row, "pending-direct") for row in events("collectMatchesForHeapRow", tag, "leave") if row["data"]["result_code"] == 0}
    main_candidates = {identifier(row, "pending-direct") for row in events("gin_trgm_triconsistent", tag, "enter", "candidate_exact_or_page")}
    pending_direct = (
        set(by_id) == {1, 2} and all(enter["data"]["check_domain"] == "boolean" and set(enter["data"]["check_codes"]) <= {0, 1} for enter, _ in pending)
        and all(enter["data"]["caller"].get("resolved_function") == "scanPendingInsert" and enter["data"]["wrapper_path"] == ["directBoolConsistentFn"] for enter, _ in pending)
        and by_id.get(1, ({}, {}))[1].get("data", {}).get("result_code") == 1 and by_id.get(2, ({}, {}))[1].get("data", {}).get("result_code") == 0
        and 3 in prefilter_false and 3 not in by_id and 0 in main_candidates
    )
    predictions["pending-direct-bool-context"] = {"status": "supported_in" if pending_direct else "refuted_in"}
    details["pending-direct"] = {"callback_results": {str(key): value[1]["data"]["result_code"] for key, value in by_id.items()}, "prefilter_false_ids": sorted(prefilter_false), "main_candidate_ids": sorted(main_candidates)}

    tag = "pending-tri-only-gin"
    pending = pairs("gin_trgm_triconsistent", tag, "pending_heap_row")
    wrappers = {row["data"]["call_id"]: row for row in events("shimBoolConsistentFn", tag, "leave", "pending_heap_row")}
    by_id = {identifier(enter, "pending-tri-only"): (enter, leave) for enter, leave in pending}
    def shim_result(enter: dict) -> dict | None:
        wrapper = wrappers.get(enter["data"].get("parent_wrapper_id"))
        return None if wrapper is None else wrapper["data"]
    shim_one = shim_result(by_id[1][0]) if 1 in by_id else None
    shim_two = shim_result(by_id[2][0]) if 2 in by_id else None
    pending_shim = (
        set(by_id) == {1, 2} and all(enter["data"]["caller"].get("resolved_function") == "scanPendingInsert" and enter["data"]["wrapper_path"] == ["shimBoolConsistentFn"] for enter, _ in pending)
        and by_id.get(1, ({}, {}))[1].get("data", {}).get("result_code") == 2 and shim_one is not None and shim_one["result_code"] == 1 and shim_one["recheck_cur_item_code"] == 1
        and by_id.get(2, ({}, {}))[1].get("data", {}).get("result_code") == 0 and shim_two is not None and shim_two["result_code"] == 0
    )
    predictions["pending-shim-bool-maybe"] = {"status": "supported_in" if pending_shim else "refuted_in"}
    details["pending-tri-only"] = {"callback_results": {str(key): value[1]["data"]["result_code"] for key, value in by_id.items()}, "shim_results": {str(key): shim_result(value[0]) for key, value in by_id.items()}}

    tag = "main-bool-only-shim-gin"
    shim_enters = events("shimTriConsistentFn", tag)
    organization = [row for row in shim_enters if row["data"].get("phase") == "scan_organization" and row["data"].get("tid") is None and 2 in row["data"]["check_codes"]]
    exact = [row for row in shim_enters if row["data"].get("phase") == "candidate_exact_or_page" and row["data"].get("tid", {}).get("exact")]
    inner = events("gin_trgm_consistent", tag)
    parent_counts = Counter(row["data"].get("parent_wrapper_id") for row in inner)
    inner_valid = bool(inner) and all(set(row["data"]["check_codes"]) <= {0, 1} and row["data"]["check_domain"] == "boolean" and row["data"]["wrapper_path"][:2] == ["shimTriConsistentFn", "directBoolConsistentFn"] and row["data"]["caller"].get("resolved_function") in {"startScanKey", "keyGetItem"} for row in inner)
    shim_main = bool(organization and exact) and inner_valid and any(count >= 2 for parent, count in parent_counts.items() if parent is not None)
    predictions["main-shim-tri-preserves-two-level-evidence"] = {"status": "supported_in" if shim_main else "refuted_in"}
    details["main-bool-only-shim"] = {"shim_scan_organization": len(organization), "shim_exact_candidates": len(exact), "inner_calls_per_wrapper": dict(parent_counts)}

    tag = "lossy-tsvector-gin"
    prechecks = events("gin_tsquery_triconsistent", tag, "enter", "candidate_lossy_precheck")
    precheck_pairs = pairs("gin_tsquery_triconsistent", tag, "candidate_lossy_precheck")
    lossy_returns = []
    for index, row in enumerate(rows):
        if row.get("tag") != tag or row.get("name") != "keyGetItem" or row.get("phase") != "leave":
            continue
        data = row["data"]
        if data.get("current_item", {}).get("lossy_page") and data.get("cur_item_matches_code") == 1 and data.get("recheck_cur_item_code") == 1:
            lossy_returns.append(row)
    lossy_ok = (
        bool(prechecks and lossy_returns) and all(row["data"]["caller"].get("source_location", "").endswith(":1201") and 2 in row["data"]["check_codes"] and row["data"]["tid"]["lossy_page"] and row["data"]["tid"]["offset"] == 65535 and not row["data"]["tid"]["exact"] for row in prechecks)
        and any(leave["data"]["result_code"] in {1, 2} for _, leave in precheck_pairs)
        and results["lossy-tsvector"]["seq_count"] == 20000 and results["lossy-tsvector"]["gin_count"] == 20000
    )
    predictions["lossy-precheck-is-page-context"] = {"status": "supported_in" if lossy_ok else "refuted_in"}
    details["lossy-tsvector"] = {"precheck_events": len(prechecks), "lossy_recheck_returns": len(lossy_returns), "sample_prechecks": [{"check_codes": row["data"]["check_codes"], "tid": row["data"]["tid"], "caller": row["data"]["caller"]} for row in prechecks[:3]]}

    standard_tags = {"pending-direct-gin", "composite-gin"}
    starts = [row for row in rows if row.get("tag") in standard_tags and row.get("name") == "startScanKey" and row.get("phase") == "leave"]
    entries = [entry for row in starts for entry in row["data"]["partition"]["scan_entries"]]
    lossy_standard = [row for row in rows if row.get("tag") in standard_tags and row["data"].get("phase") == "candidate_lossy_precheck"]
    exact_control = bool(entries) and all(not entry["is_partial_match"] for entry in entries) and not lossy_standard
    predictions["exact-trgm-does-not-activate-lossy-precheck"] = {"status": "supported_in" if exact_control else "refuted_in", "scope": "observed exact-entry mechanism only"}
    details["exact-trgm-control"] = {"entries": len(entries), "all_exact": all(not entry["is_partial_match"] for entry in entries), "lossy_events": len(lossy_standard)}

    tag = "composite-gin"
    start_keys = {row["data"]["key"] for row in events("startScanKey", tag, "leave")}
    candidate_keys = {row["data"]["key"] for row in events("gin_trgm_triconsistent", tag) if str(row["data"].get("phase", "")).startswith("candidate_")}
    final_ids = {results["composite"]["ctid_to_id"].get(row["data"]["item"]["ctid"]) for row in events("scanGetItem", tag, "leave") if row["data"].get("found") and row["data"].get("item", {}).get("exact")}
    composite_ok = len(start_keys) == 2 and len(candidate_keys) == 2 and final_ids == {0} and results["composite"]["seq"] == [0] and results["composite"]["gin"] == [0]
    predictions["composite-keys-remain-distinct"] = {"status": "supported_in" if composite_ok else "refuted_in"}
    details["composite"] = {"start_keys": sorted(start_keys), "candidate_keys": sorted(candidate_keys), "final_ids": sorted(final_ids)}

    t03_extraction_path = root / "evidence/extraction/t03-context.json"
    t01_extraction_path = root / "evidence/extraction/t01-additional.json"
    extraction_completed = t03_extraction_path.is_file() and t01_extraction_path.is_file()
    extraction_ok = False
    candidate_ids = []
    if extraction_completed:
        t03 = json.loads(t03_extraction_path.read_text(encoding="utf-8"))
        t01 = json.loads(t01_extraction_path.read_text(encoding="utf-8"))
        candidate_ids = sorted(item["id"] for item in t03["candidates"])
        extraction_ok = candidate_ids == sorted([KNOWN, WRAPPER]) and t01["status"] == "insufficient_evidence" and not t01["candidates"] and sha256(root / "extract_obligation.py") == prereg["extractor_sha256"] == sha256(PROJECT / "experiments/PGKG-T02/extract_obligation.py") and all(item["id"] in prereg["preextraction_candidates_absent"] for item in t03["candidates"])
    predictions["frozen-extractor-transfers-and-finds-wrapper-context"] = {"status": "supported_in" if extraction_ok else ("refuted_in" if extraction_completed else "unknown_in")}
    details["extraction"] = {"candidate_ids": candidate_ids, "known_transfer": KNOWN in candidate_ids, "new_wrapper_obligation": WRAPPER in candidate_ids, "extractor_sha256": sha256(root / "extract_obligation.py"), "unchanged_from_t02": sha256(root / "extract_obligation.py") == sha256(PROJECT / "experiments/PGKG-T02/extract_obligation.py")}

    sql_valid = bool(run["sql_valid"])
    evaluation = {
        "schema": "pgkg-t03-evaluation-v1", "valid": sql_valid and extraction_completed,
        "sql_valid": sql_valid, "all_predictions_supported": all(item["status"] == "supported_in" for item in predictions.values()),
        "predictions": predictions, "contexts": details, "events": len(rows),
        "event_counts": dict(Counter(row.get("name", "") for row in rows)),
        "extractor_modified_after_observation": sha256(root / "extract_obligation.py") != prereg["extractor_sha256"],
        "protocol_sha256": sha256(root / "protocol.json"),
    }
    return evaluation


def main() -> int:
    evaluation = evaluate_files(ROOT)
    dump(ROOT / "evaluation.json", evaluation)
    dump(ROOT / "workload-analysis.json", evaluation["contexts"])
    print(json.dumps(evaluation, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if evaluation["valid"] and evaluation["all_predictions_supported"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
