#!/usr/bin/env python3
"""Evaluate atomic FILTER-02 predictions without changing their statements."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MAIN = ("ascii-like", "greek-like", "mixed-like")
PATCHED_STAGES = tuple(f"{image}-{mode}" for image in ("v1", "v2") for mode in ("base", "fallback", "safe_ascii"))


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
    run_dir = root / "evidence/runs/collation-guard"
    results = json.loads((run_dir / "results.json").read_text(encoding="utf-8"))
    run = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    identity = json.loads((run_dir / "index-identity.json").read_text(encoding="utf-8"))
    arrays = json.loads((run_dir / "show-trgm.json").read_text(encoding="utf-8"))
    rows = [json.loads(line) for line in (run_dir / "trace.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    specs = protocol["queries"]
    nondet = protocol["nondeterministic_like"]

    def events(name: str, tag: str, phase: str = "leave") -> list[dict]:
        return [row for row in rows if row.get("name") == name and row.get("tag") == tag and row.get("phase") == phase]

    def extraction(stage: str, workload: str) -> tuple[dict | None, list[dict]]:
        found = events("gin_extract_query_trgm", f"{stage}:{workload}:gin:explain")
        return (found[-1]["data"] if found else None), found

    def candidates(stage: str, workload: str) -> tuple[list[int], dict]:
        result = results[stage][workload]["gin"]
        found = events("scanGetItem", result["explain_tag"])
        exact = [row for row in found if row["data"].get("found") and (row["data"].get("item") or {}).get("exact")]
        ids = sorted({result["ctid_to_id"][row["data"]["item"]["ctid"]] for row in exact})
        return ids, {"ids": ids, "scan_events": len(found), "exact_events": len(exact), "observed": bool(found), "lossy_events": sum(1 for row in found if (row["data"].get("item") or {}).get("lossy_page"))}

    def recheck(stage: str, workload: str) -> dict:
        result = results[stage][workload]["gin"]
        ids, detail = candidates(stage, workload)
        removed = sorted(set(ids) - set(result["ids"]))
        return {"candidates": detail, "returned_ids": result["ids"], "removed_ids": removed, "plan_rows_removed": result["rows_removed_by_index_recheck"], "removal_count_matches_plan": len(removed) == result["rows_removed_by_index_recheck"]}

    predictions: dict[str, dict] = {}
    details: dict[str, object] = {}

    def register(name: str, ok: bool, complete: bool = True) -> None:
        status = "unknown_in" if not run.get("valid") or not complete else ("supported_in" if ok else "refuted_in")
        predictions[name] = {"status": status, "evidence_complete": complete and bool(run.get("valid"))}

    v1_extract, v1_extract_events = extraction("v1-safe_ascii", "nondet-like")
    v1_recheck = recheck("v1-safe_ascii", "nondet-like")
    v1_ok = bool(v1_extract) and v1_extract["nentries"] > 0 and v1_recheck["candidates"]["ids"] == nondet["v1_safe_candidates"]
    for method in ("gin", "gist"):
        item = results["v1-safe_ascii"]["nondet-like"][method]
        v1_ok &= item["seq"] == nondet["seq"] and item["ids"] == nondet[f"v1_safe_{method}"]
    v1_ok &= 15 not in v1_recheck["candidates"]["ids"] and 15 not in v1_recheck["returned_ids"]
    register("v1-nondet-like-ligature-is-lost-before-recheck", v1_ok, bool(v1_extract_events) and v1_recheck["candidates"]["observed"])
    details["v1-nondet-counterexample"] = {"extract": v1_extract, "recheck": v1_recheck}

    v2_extract, v2_extract_events = extraction("v2-safe_ascii", "nondet-like")
    v2_recheck = recheck("v2-safe_ascii", "nondet-like")
    v2_ok = bool(v2_extract) and v2_extract["nentries"] == 0 and v2_extract["search_mode_name"] == "GIN_SEARCH_MODE_ALL"
    v2_ok &= v2_recheck["candidates"]["ids"] == nondet["v2_safe_candidates"] and v2_recheck["removed_ids"] == nondet["v2_safe_removed"] and v2_recheck["removal_count_matches_plan"]
    gist_events = events("gtrgm_consistent", "v2-safe_ascii:nondet-like:gist:explain")
    gist_ok = bool(gist_events) and all(row["data"]["result_code"] == 1 and row["data"]["recheck_code"] == 1 for row in gist_events)
    v2_ok &= gist_ok
    for method in ("gin", "gist"):
        item = results["v2-safe_ascii"]["nondet-like"][method]
        v2_ok &= item["ids"] == item["seq"] == nondet["seq"]
    register("v2-nondet-like-falls-back-and-repairs", v2_ok, bool(v2_extract_events) and v2_recheck["candidates"]["observed"] and gist_ok)
    details["v2-nondet-guard"] = {"extract": v2_extract, "recheck": v2_recheck, "gist_recheck_only": gist_ok}

    deterministic_ok = True
    deterministic_complete = True
    deterministic_detail = {}
    for name in MAIN:
        extract, found = extraction("v2-safe_ascii", name)
        deterministic_complete &= bool(found)
        ok = bool(extract) and extract["nentries"] == specs[name]["safe_nentries"]
        for method in ("gin", "gist"):
            item = results["v2-safe_ascii"][name][method]
            ok &= item["ids"] == item["seq"] == specs[name]["seq"]
        deterministic_ok &= ok
        deterministic_detail[name] = {"extract": extract, "ok": ok}
    register("deterministic-safe-ascii-preserves-sql", deterministic_ok, deterministic_complete)
    details["deterministic-safe"] = deterministic_detail

    false_positive_ok = True
    false_positive_complete = True
    false_positive_detail = {}
    for name in ("ascii-like", "mixed-like"):
        extract, found = extraction("v2-safe_ascii", name)
        recheck_detail = recheck("v2-safe_ascii", name)
        complete = bool(found) and recheck_detail["candidates"]["observed"]
        false_positive_complete &= complete
        formatted = [f"0x{key:06x}" for key in extract["keys_uint32_le"]] if extract else []
        ascii_keys = [bytes.fromhex(f"{key:06x}").decode("ascii") for key in extract["keys_uint32_le"]] if extract else []
        keys_present = all(key in arrays["18"] for key in ascii_keys) and len(ascii_keys) == 6
        ok = keys_present and recheck_detail["candidates"]["ids"] == specs[name]["safe_candidates"] and recheck_detail["removed_ids"] == specs[name]["safe_removed"] and recheck_detail["removal_count_matches_plan"] and recheck_detail["returned_ids"] == specs[name]["seq"]
        false_positive_ok &= ok
        false_positive_detail[name] = {"query_keys_hex": formatted, "query_keys_ascii": ascii_keys, "all_keys_present_in_row18": keys_present, "recheck": recheck_detail, "ok": ok}
    register("res-postgre-is-rechecked-false-positive", false_positive_ok, false_positive_complete)
    details["res-postgre"] = false_positive_detail

    fragment_keys = {}
    fragments_complete = True
    for fragment in protocol["trigram_space_witness"]["fragments"]:
        extract, found = extraction("v2-base", f"fragment-{fragment}")
        fragments_complete &= bool(found)
        if extract and extract["nentries"] == 1 and len(extract["keys_uint32_le"]) == 1:
            fragment_keys[fragment] = f"0x{extract['keys_uint32_le'][0]:06x}"
        else:
            fragments_complete = False
    witness_ids = []
    witness_by_row = {}
    if len(fragment_keys) == 3:
        for identifier, trigrams in arrays.items():
            value = fragment_keys["odo"] in trigrams and (fragment_keys["dos_final"] in trigrams or fragment_keys["dos_sigma"] in trigrams)
            witness_by_row[identifier] = value
            if value:
                witness_ids.append(int(identifier))
    witness_ok = witness_ids == protocol["trigram_space_witness"]["expected_ids"] and witness_ids == specs["greek-like"]["seq"]
    register("trigram-space-sigma-alternative-covers-sql", witness_ok, fragments_complete)
    details["trigram-space-witness"] = {"fragment_keys": fragment_keys, "ids": witness_ids, "by_row": witness_by_row, "arrays_used": True, "sql_like_conjunction_used": False}

    fallback_ok = True
    fallback_complete = True
    fallback_detail = {}
    for name in (*MAIN, "nondet-like"):
        extract, found = extraction("v2-fallback", name)
        recheck_detail = recheck("v2-fallback", name)
        spec = nondet if name == "nondet-like" else specs[name]
        expected_candidates = spec["v2_safe_candidates"] if name == "nondet-like" else spec["fallback_candidates"]
        expected_removed = spec["v2_safe_removed"] if name == "nondet-like" else spec["fallback_removed"]
        complete = bool(found) and recheck_detail["candidates"]["observed"]
        fallback_complete &= complete
        ok = bool(extract) and extract["nentries"] == 0 and extract["search_mode_name"] == "GIN_SEARCH_MODE_ALL" and recheck_detail["candidates"]["ids"] == expected_candidates and recheck_detail["removed_ids"] == expected_removed and recheck_detail["removal_count_matches_plan"]
        for method in ("gin", "gist"):
            item = results["v2-fallback"][name][method]
            ok &= item["ids"] == item["seq"] == spec["seq"]
        fallback_ok &= ok
        fallback_detail[name] = {"extract": extract, "recheck": recheck_detail, "ok": ok}
    register("fallback-remains-complete-on-expanded-rows", fallback_ok, fallback_complete)
    details["fallback"] = fallback_detail

    v1_maps = {item["expected_library"] for item in run["loaded_images"] if item["image"] == "v1"}
    v2_maps = {item["expected_library"] for item in run["loaded_images"] if item["image"] == "v2"}
    index_ok = identity["unchanged"] and len(identity["before"]) == 4 and run["loaded_images_valid"] and run["baseline_clean_shutdown"] and len(v1_maps) == len(v2_maps) == 1 and v1_maps != v2_maps and not run["sql_log_contains_reindex"]
    register("old-index-unchanged-across-loaded-images", index_ok)
    details["old-index"] = identity
    details["loaded-images"] = run["loaded_images"]

    similarity_ok = True
    similarity_detail = {}
    baseline_ids = results["baseline"]["similarity"]["gin"]["ids"]
    reference_extract, reference_events = extraction("v2-base", "similarity")
    for stage in ("baseline", *PATCHED_STAGES):
        item = results[stage]["similarity"]["gin"]
        ok = item["ids"] == item["seq"] == baseline_ids
        extract = None
        if stage != "baseline":
            extract, _ = extraction(stage, "similarity")
            ok &= bool(extract) and bool(reference_extract) and extract["keys_uint32_le"] == reference_extract["keys_uint32_le"]
        similarity_ok &= ok
        similarity_detail[stage] = {"ids": item["ids"], "seq": item["seq"], "extract": extract, "ok": ok}
    added = [line[1:] for line in (root / "trgm-filter-02.patch").read_text(encoding="utf-8").splitlines() if line.startswith("+") and not line.startswith("+++")]
    forbidden = ("SimilarityStrategyNumber", "WordSimilarityStrategyNumber", "StrictWordSimilarityStrategyNumber", "DistanceStrategyNumber", "cnt_sml(", "index_strategy_get_limit")
    similarity_ok &= not any(any(token in line for token in forbidden) for line in added)
    register("similarity-remains-unchanged", similarity_ok, bool(reference_events))
    details["similarity"] = similarity_detail

    artifacts_unchanged = sha256(root / "protocol.json") == prereg["protocol_sha256"] and sha256(root / "trgm-filter-02.patch") == prereg["patch_v2_sha256"] and sha256(root / "frida_agent_filter.js") == prereg["observer_sha256"]
    evaluation = {
        "schema": "trgm-filter-02-evaluation-v1", "valid": bool(run.get("valid")) and artifacts_unchanged,
        "run_valid": bool(run.get("valid")), "artifacts_unchanged": artifacts_unchanged,
        "all_predictions_supported": all(item["status"] == "supported_in" for item in predictions.values()),
        "predictions": predictions, "details": details, "events": len(rows),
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
