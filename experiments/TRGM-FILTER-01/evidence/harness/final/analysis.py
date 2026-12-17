#!/usr/bin/env python3
"""Evaluate frozen TRGM-FILTER-01 oracles without editing predictions."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUN = ROOT / "evidence/runs/old-index"
ALL_ROWS = list(range(8))
COVERED = ("ascii-like", "greek-like", "mixed-like", "greek-regex", "turkish-ilike", "nondet-equality")
LIKES = ("ascii-like", "greek-like", "mixed-like")
MODES = ("baseline", "base", "fallback", "safe_ascii")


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
    prereg = json.loads((root / "preregistration.json").read_text(encoding="utf-8"))
    run_dir = root / "evidence/runs/old-index"
    results = json.loads((run_dir / "results.json").read_text(encoding="utf-8"))
    run = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    identity = json.loads((run_dir / "index-identity.json").read_text(encoding="utf-8"))
    rows = [json.loads(line) for line in (run_dir / "trace.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]

    specs = {**protocol["queries"], **protocol["additional_covered_cases"]}

    def events(name: str, tag: str, phase: str = "leave") -> list[dict]:
        return [row for row in rows if row.get("name") == name and row.get("tag") == tag and row.get("phase") == phase]

    def extraction(mode: str, workload: str) -> tuple[dict | None, list[dict]]:
        tag = f"{mode}:{workload}:gin:explain"
        found = events("gin_extract_query_trgm", tag)
        return (found[-1]["data"] if found else None), found

    def candidates(mode: str, workload: str, method: str = "gin") -> tuple[list[int], dict]:
        result = results[mode][workload][method]
        found = events("scanGetItem", result["explain_tag"])
        exact = [row for row in found if row["data"].get("found") and row["data"].get("item", {}).get("exact")]
        ids = sorted({result["ctid_to_id"][row["data"]["item"]["ctid"]] for row in exact})
        return ids, {
            "ids": ids,
            "scan_events": len(found),
            "exact_events": len(exact),
            "lossy_events": sum(1 for row in found if (row["data"].get("item") or {}).get("lossy_page")),
            "observed": bool(found),
        }

    def recheck_detail(mode: str, workload: str, method: str = "gin") -> dict:
        result = results[mode][workload][method]
        ids, candidate_detail = candidates(mode, workload, method)
        removed = sorted(set(ids) - set(result["ids"]))
        return {
            "candidates": candidate_detail,
            "returned_ids": result["ids"],
            "removed_ids": removed,
            "plan_rows_removed_by_index_recheck": result["rows_removed_by_index_recheck"],
            "removal_count_matches_plan": len(removed) == result["rows_removed_by_index_recheck"],
        }

    predictions: dict[str, dict] = {}
    details: dict[str, object] = {}

    def register(name: str, ok: bool, complete: bool = True) -> None:
        status = "unknown_in" if not run.get("valid") or not complete else ("supported_in" if ok else "refuted_in")
        predictions[name] = {"status": status, "evidence_complete": complete and bool(run.get("valid"))}

    baseline_base = True
    baseline_detail = {}
    for name in LIKES:
        spec = specs[name]
        baseline_detail[name] = {}
        for method in ("gin", "gist"):
            baseline = results["baseline"][name][method]
            base = results["base"][name][method]
            expected = spec[f"baseline_{method}"]
            ok = baseline["seq"] == spec["seq"] and base["seq"] == spec["seq"] and baseline["ids"] == expected and base["ids"] == expected
            baseline_base &= ok
            baseline_detail[name][method] = {"baseline": baseline["ids"], "base": base["ids"], "expected": expected, "seq": baseline["seq"], "ok": ok}
    register("baseline-and-base-mode-preserve-known-results", baseline_base)
    details["baseline-and-base"] = baseline_detail

    fallback_ok = True
    fallback_detail = {}
    for name in COVERED:
        fallback_detail[name] = {}
        for method in ("gin", "gist"):
            item = results["fallback"][name][method]
            ok = item["seq"] == specs[name]["seq"] and item["ids"] == specs[name]["seq"]
            fallback_ok &= ok
            fallback_detail[name][method] = {"ids": item["ids"], "seq": item["seq"], "ok": ok}
            if name in LIKES or name in COVERED:
                gist_events = events("gtrgm_consistent", f"fallback:{name}:gist:explain")
                projection_ok = bool(gist_events) and all(row["data"]["result_code"] == 1 and row["data"]["recheck_code"] == 1 for row in gist_events)
                fallback_ok &= projection_ok
                fallback_detail[name][method]["gist_recheck_only"] = projection_ok if method == "gist" else None
    fallback_ok &= identity["unchanged"] and not identity["reindex_executed"]
    register("fallback-repairs-covered-strategies-without-reindex", fallback_ok)
    details["fallback-covered"] = fallback_detail

    safe_ok = True
    safe_complete = True
    safe_detail = {}
    for name in LIKES:
        spec = specs[name]
        extract, extract_events = extraction("safe_ascii", name)
        recheck = recheck_detail("safe_ascii", name)
        expected_nentries = spec["safe_nentries"]
        expected_candidates = spec["safe_candidates"] if "safe_candidates" in spec else spec["fallback_candidates"]
        expected_removed = spec.get("safe_removed", spec["fallback_removed"])
        complete = bool(extract_events) and recheck["candidates"]["observed"]
        safe_complete &= complete
        ok = bool(extract) and extract["nentries"] == expected_nentries and len(extract["keys_uint32_le"]) == expected_nentries
        if expected_nentries == 0:
            ok &= extract["search_mode_name"] == "GIN_SEARCH_MODE_ALL"
        ok &= recheck["candidates"]["ids"] == expected_candidates and recheck["removed_ids"] == expected_removed and recheck["removal_count_matches_plan"]
        for method in ("gin", "gist"):
            item = results["safe_ascii"][name][method]
            ok &= item["ids"] == spec["seq"] and item["seq"] == spec["seq"]
        safe_ok &= ok
        safe_detail[name] = {"extract": extract, "recheck": recheck, "expected_candidates": expected_candidates, "expected_removed": expected_removed, "ok": ok}
    register("safe-ascii-is-correct-and-selective", safe_ok, safe_complete)
    details["safe-ascii"] = safe_detail

    cost_ok = True
    cost_complete = True
    cost_detail = {}
    for name in LIKES:
        spec = specs[name]
        extract, extract_events = extraction("fallback", name)
        recheck = recheck_detail("fallback", name)
        complete = bool(extract_events) and recheck["candidates"]["observed"]
        cost_complete &= complete
        ok = bool(extract) and extract["nentries"] == 0 and extract["search_mode_name"] == "GIN_SEARCH_MODE_ALL"
        ok &= recheck["candidates"]["ids"] == ALL_ROWS and recheck["removed_ids"] == spec["fallback_removed"] and recheck["removal_count_matches_plan"]
        cost_ok &= ok
        cost_detail[name] = {"extract": extract, "recheck": recheck, "ok": ok}
    register("fallback-cost-is-complete-candidate-stream", cost_ok, cost_complete)
    details["fallback-cost"] = cost_detail

    syntax_ok = True
    syntax_complete = True
    syntax_detail = {}
    for name in ("syntax-uppercase", "syntax-underscore", "syntax-escape"):
        extract, found = extraction("safe_ascii", name)
        syntax_complete &= bool(found)
        ok = bool(extract) and extract["nentries"] == 0 and extract["search_mode_name"] == "GIN_SEARCH_MODE_ALL"
        syntax_ok &= ok
        syntax_detail[name] = {"extract": extract, "ok": ok}
    register("uncertified-syntax-falls-back", syntax_ok, syntax_complete)
    details["syntax"] = syntax_detail

    witness_spec = protocol["boolean_witness"]
    witness = results["base"]["boolean-witness"]["gin"]
    witness_candidates, witness_candidate_detail = candidates("base", "boolean-witness")
    witness_ok = witness["ids"] == witness_spec["expected_ids"] and witness["seq"] == witness_spec["expected_ids"] and witness_candidates == witness_spec["expected_candidate_union"] and witness["bitmap_or_present"]
    register("boolean-alternative-is-a-valid-narrow-witness", witness_ok, witness_candidate_detail["observed"])
    details["boolean-witness"] = {"ids": witness["ids"], "seq": witness["seq"], "candidates": witness_candidate_detail, "bitmap_or_present": witness["bitmap_or_present"], "case_specific": True}

    index_ok = identity["unchanged"] and identity["before"] == identity["after"] and not identity["reindex_executed"] and not identity["inserts_after_index_build"] and not run["sql_log_contains_reindex"]
    register("old-index-bytes-and-identity-are-unchanged", index_ok)
    details["old-index"] = identity

    similarity_ok = True
    similarity_detail = {}
    baseline_ids = results["baseline"]["similarity"]["gin"]["ids"]
    reference_extract, reference_extract_events = extraction("base", "similarity")
    for mode in MODES:
        item = results[mode]["similarity"]["gin"]
        extract, found = extraction(mode, "similarity")
        ok = item["ids"] == item["seq"] == baseline_ids
        if mode != "baseline":
            ok &= bool(extract) and bool(reference_extract) and extract["nentries"] == reference_extract["nentries"] and extract["keys_uint32_le"] == reference_extract["keys_uint32_le"]
        similarity_ok &= ok
        similarity_detail[mode] = {"ids": item["ids"], "seq": item["seq"], "extract": extract, "ok": ok}
    added_lines = [line[1:] for line in (root / "trgm-filter-01.patch").read_text(encoding="utf-8").splitlines() if line.startswith("+") and not line.startswith("+++")]
    forbidden = ("SimilarityStrategyNumber", "WordSimilarityStrategyNumber", "StrictWordSimilarityStrategyNumber", "DistanceStrategyNumber", "cnt_sml(", "index_strategy_get_limit")
    similarity_ok &= not any(any(token in line for token in forbidden) for line in added_lines)
    register("unsupported-similarity-is-unchanged", similarity_ok, bool(reference_extract_events))
    details["similarity"] = similarity_detail

    costs = {
        mode: {
            workload: {
                method: {key: item[key] for key in ("startup_cost", "total_cost", "shared_hit_blocks", "shared_read_blocks", "execution_time_ms", "rows_removed_by_index_recheck")}
                for method, item in methods.items() if method in {"gin", "gist"}
            }
            for workload, methods in workloads.items() if workload in COVERED or workload == "similarity"
        }
        for mode, workloads in results.items()
    }
    details["descriptive-costs"] = costs
    observer_revision = json.loads((root / "observer-revision-v2.json").read_text(encoding="utf-8"))
    observer_revision_valid = observer_revision["old_observer_sha256"] == prereg["observer_sha256"] and observer_revision["new_observer_sha256"] == sha256(root / "frida_agent_filter.js") and not observer_revision["predictions_changed"]
    artifacts_unchanged = sha256(root / "protocol.json") == prereg["protocol_sha256"] and sha256(root / "trgm-filter-01.patch") == prereg["patch_sha256"] and observer_revision_valid
    evaluation = {
        "schema": "trgm-filter-01-evaluation-v1",
        "valid": bool(run.get("valid")) and artifacts_unchanged,
        "run_valid": bool(run.get("valid")),
        "observer_revision_valid": observer_revision_valid,
        "artifacts_unchanged": artifacts_unchanged,
        "all_predictions_supported": all(item["status"] == "supported_in" for item in predictions.values()),
        "predictions": predictions,
        "details": details,
        "events": len(rows),
        "event_counts": dict(Counter(row.get("name", "") for row in rows)),
        "protocol_sha256": sha256(root / "protocol.json"),
        "predictions_modified_after_observation": not artifacts_unchanged,
    }
    return evaluation


def main() -> int:
    evaluation = evaluate_files(ROOT)
    dump(ROOT / "evaluation.json", evaluation)
    dump(ROOT / "workload-analysis.json", evaluation["details"])
    print(json.dumps(evaluation, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if evaluation["valid"] and evaluation["all_predictions_supported"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
