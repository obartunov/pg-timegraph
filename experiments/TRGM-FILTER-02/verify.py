#!/usr/bin/env python3
"""Independent consistency checks for FILTER-02 and its revision history."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parents[1]
sys.path.insert(0, str(PROJECT))
from analysis import evaluate_files  # noqa: E402
from timegraph.core import TimeGraph  # noqa: E402


def sha256(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    prereg = load(ROOT / "preregistration.json")
    final = load(ROOT / "finalization.json")
    evaluation = evaluate_files(ROOT)
    saved_evaluation = load(ROOT / "evaluation.json")
    run = load(ROOT / "evidence/runs/collation-guard/run.json")
    tg = TimeGraph(ROOT / "filter02-timegraph.db")
    chain = tg.store.verify()
    mismatched, missing = [], []
    evidence_roots = {
        "TRGM-FILTER-01": PROJECT / "experiments/TRGM-FILTER-01/evidence",
        "TRGM-FILTER-02": ROOT / "evidence",
    }
    for item in tg.store.objects("Evidence"):
        evidence_root = evidence_roots.get(item["payload"].get("experiment"), ROOT / "evidence")
        path = evidence_root / item["payload"]["path"]
        if not path.is_file():
            missing.append(str(path))
        elif sha256(path) != item["payload"]["sha256"]:
            mismatched.append(str(path))
    pre = load(ROOT / "preregistration-export.json")
    failures = load(ROOT / "failed-attempts/manifest.json")["attempts"]
    invalid = final["invalid_observations"].values()
    invalid_support = [edge["id"] for target in invalid for edge in tg.store.relations(kind="supported_by", target=target)]
    statuses = {name: item["status"] for name, item in evaluation["predictions"].items()}
    graph_statuses = {name: tg.store.get(assessment)["payload"]["status"] for name, assessment in final["assessments"].items()}
    old_certificate = tg.store.get(final["old_certificate_new_assessment"])
    prior_certificate = tg.store.get(final["previous_certificate_assessment"])
    narrowed_certificate = tg.store.get(final["narrowed_certificate_assessment"])
    collector_v3 = load(ROOT / "harness-revision-v3.json")
    collector_v4 = load(ROOT / "harness-revision-v4.json")
    evaluator_v2 = load(ROOT / "evaluator-revision-v2.json")
    initial_evaluation = load(ROOT / "failed-attempts/evaluator-v1-ascii-representation/evaluation.json")
    res = evaluation["details"]["res-postgre"]["ascii-like"]
    v1 = evaluation["details"]["v1-nondet-counterexample"]
    v2 = evaluation["details"]["v2-nondet-guard"]
    witness = evaluation["details"]["trigram-space-witness"]
    checks = {
        "hash_chain_valid": chain["valid"],
        "final_head_matches": chain["head"] == final["head"],
        "preregistration_had_zero_filter02_runtime_observations": prereg["runtime_observations_recorded"] == 0 and not any(item["kind"] == "Observation" and item["payload"].get("experiment") == "TRGM-FILTER-02" for item in pre["objects"]),
        "seeded_filter01_head_preserved": prereg["seeded_filter01_head"] == "a69614667874c17b80c34cddd4489a1e0b0024f4a25688ed15f8f95615bfb873",
        "protocol_unchanged": sha256(ROOT / "protocol.json") == prereg["protocol_sha256"],
        "v1_patch_unchanged": sha256(PROJECT / "experiments/TRGM-FILTER-01/trgm-filter-01.patch") == prereg["patch_v1_sha256"],
        "v2_patch_unchanged": sha256(ROOT / "trgm-filter-02.patch") == prereg["patch_v2_sha256"],
        "observer_unchanged": sha256(ROOT / "frida_agent_filter.js") == prereg["observer_sha256"],
        "collector_revision_chain_bounded": collector_v3["old_collector_sha256"] == prereg["collector_sha256"] and collector_v3["new_collector_sha256"] == collector_v4["old_collector_sha256"] and collector_v4["new_collector_sha256"] == sha256(ROOT / "collect.py") and not collector_v3["predictions_changed"] and not collector_v4["predictions_changed"],
        "evaluator_revision_bounded": evaluator_v2["old_evaluator_sha256"] == prereg["evaluator_sha256"] and evaluator_v2["new_evaluator_sha256"] == sha256(ROOT / "analysis.py") and not evaluator_v2["oracles_changed"] and not evaluator_v2["predictions_changed"],
        "evaluation_valid_and_reproducible": evaluation["valid"] and evaluation == saved_evaluation,
        "eight_preregistered_predictions": len(prereg["predictions"]) == 8 and len(statuses) == 8,
        "all_eight_supported": set(statuses.values()) == {"supported_in"},
        "graph_preserves_frozen_statuses": graph_statuses == statuses,
        "valid_run_has_no_observer_errors": run["valid"] and not run["observer_errors"] and run["plans_valid"] and run["events"] == 1182,
        "six_loaded_images_verified": run["loaded_images_valid"] and len(run["loaded_images"]) == 6 and len(tg.store.objects("LoadedImage")) == 6,
        "four_old_index_files_unchanged": run["index_bytes_unchanged"] and len(evaluation["details"]["old-index"]["before"]) == 4 and evaluation["details"]["old-index"]["unchanged"],
        "v1_loses_ligature_before_recheck": v1["extract"]["nentries"] == 2 and v1["recheck"]["candidates"]["ids"] == [16, 17] and v1["recheck"]["returned_ids"] == [16, 17],
        "v2_all_mode_repairs_ligature": v2["extract"]["nentries"] == 0 and v2["extract"]["search_mode_name"] == "GIN_SEARCH_MODE_ALL" and v2["recheck"]["candidates"]["ids"] == [15, 16, 17] and v2["recheck"]["returned_ids"] == [15, 16, 17] and v2["gist_recheck_only"],
        "res_postgre_mechanism_observed": set(res["query_keys_ascii"]) == {"pos", "ost", "stg", "tgr", "gre", "res"} and res["all_keys_present_in_row18"] and res["recheck"]["candidates"]["ids"] == [2, 3, 4, 18] and res["recheck"]["removed_ids"] == [18] and res["recheck"]["returned_ids"] == [2, 3, 4],
        "sigma_witness_uses_index_space": witness["arrays_used"] and not witness["sql_like_conjunction_used"] and witness["ids"] == [0, 1, 3, 4, 6],
        "fallback_candidates_complete": all(evaluation["details"]["fallback"][name]["recheck"]["candidates"]["ids"] == [0, 1, 2, 3, 4, 5, 6, 7, 18] for name in ("ascii-like", "greek-like", "mixed-like")) and evaluation["details"]["fallback"]["nondet-like"]["recheck"]["candidates"]["ids"] == [15, 16, 17],
        "similarity_control_unchanged": all(item["ok"] for item in evaluation["details"]["similarity"].values()),
        "knowledge_revision_supersedes_filter01_k2": any(edge["kind"] == "supersedes" and edge["source"] == final["knowledge"] and edge["target"] == final["previous_knowledge"] for edge in tg.store.relations()),
        "filter01_certificate_history_preserved": prior_certificate["payload"]["status"] == "proved_under" and old_certificate["payload"]["status"] == "refuted_in" and old_certificate["payload"]["scope"]["does_not_rewrite_previous_k2_assessment"],
        "narrowed_certificate_is_bounded_proof": narrowed_certificate["payload"]["status"] == "proved_under" and narrowed_certificate["payload"]["scope"]["collation"] == "deterministic only for selective retention" and "not_proved" in narrowed_certificate["payload"]["scope"],
        "failed_attempts_preserved": len(failures) == 4 and all((ROOT / "failed-attempts" / item["path"]).exists() for item in failures),
        "invalid_runs_not_semantic_support": len(invalid) == 3 and all(tg.store.get(item)["payload"]["valid"] is False for item in invalid) and not invalid_support,
        "initial_evaluator_false_refutation_preserved": initial_evaluation["predictions"]["res-postgre-is-rechecked-false-positive"]["status"] == "refuted_in" and saved_evaluation["predictions"]["res-postgre-is-rechecked-false-positive"]["status"] == "supported_in",
        "diagnostic_is_not_new_prediction": tg.store.get(final["diagnostic_assessment"])["payload"]["model"]["oracles_changed"] is False and not tg.store.get("claim:trgm-filter-02:diagnostic:ascii-show-trgm-representation:v1")["payload"]["prediction"],
        "guided_not_open_world": final["automatic_open_world_discovery"] is False,
    }
    result = {
        "schema": "trgm-filter-02-independent-verification-v1",
        "valid": all(checks.values()) and not mismatched and not missing,
        "checks": checks, "head": chain["head"], "commits": chain["commits"],
        "evidence_checked": len(tg.store.objects("Evidence")), "failed_attempts": len(failures),
        "supported_predictions": 8, "refuted_predictions": 0,
        "mismatched": mismatched, "missing": missing, "store_summary": tg.store.summary(),
    }
    (ROOT / "independent-verification.json").write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
