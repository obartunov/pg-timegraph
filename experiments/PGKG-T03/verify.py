#!/usr/bin/env python3
"""Independent consistency checks for the completed PGKG-T03 handoff."""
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
    tg = TimeGraph(ROOT / "t03-timegraph.db")
    chain = tg.store.verify()
    mismatched = []
    missing = []
    for evidence in tg.store.objects("Evidence"):
        path = ROOT / "evidence" / evidence["payload"]["path"]
        if not path.is_file():
            missing.append(str(path))
        elif sha256(path) != evidence["payload"]["sha256"]:
            mismatched.append(str(path))
    pre = load(PROJECT / "demo/t03-preregistration-export.json")
    pre_ids = {item["id"] for item in pre["objects"]}
    invalid_support = [edge["id"] for edge in tg.store.relations(kind="supported_by", target=final["invalid_observation"])]
    failures = load(ROOT / "failed-attempts/manifest.json")["attempts"]
    checks = {
        "hash_chain_valid": chain["valid"],
        "final_head_matches": chain["head"] == final["head"],
        "preregistration_had_zero_runtime_observations": prereg["runtime_observations_recorded"] == 0 and not pre["objects"] or all(item["kind"] != "Observation" for item in pre["objects"]),
        "protocol_unchanged": sha256(ROOT / "protocol.json") == prereg["protocol_sha256"],
        "evaluation_valid": evaluation["valid"],
        "all_frozen_predictions_supported": evaluation["all_predictions_supported"] and all(item["status"] == "supported_in" for item in evaluation["predictions"].values()),
        "seven_preregistered_predictions": len(prereg["predictions"]) == 7,
        "exact_t02_binary_reproduction": prereg["build"]["exact_t02_binary_reproduction"],
        "candidates_absent_before_extraction": all(item not in pre_ids for item in (final["known_obligation"], final["new_obligation"])),
        "candidates_present_after_extraction": all(tg.store.get(item) is not None for item in (final["known_obligation"], final["new_obligation"])),
        "extractor_unchanged": sha256(ROOT / "extract_obligation.py") == prereg["extractor_sha256"] == sha256(PROJECT / "experiments/PGKG-T02/extract_obligation.py"),
        "knowledge_revision_supersedes_old": any(edge["kind"] == "supersedes" and edge["source"] == final["knowledge"] and edge["target"] == final["previous_knowledge"] for edge in tg.store.relations()),
        "failed_attempts_preserved": len(failures) == 4 and all((ROOT / "failed-attempts" / item["path"]).exists() for item in failures),
        "invalid_run_not_semantic_support": tg.store.get(final["invalid_observation"])["payload"]["valid"] is False and not invalid_support,
        "observer_revision_preserved": tg.store.get(final["observer_revision"])["payload"]["old_observer_sha256"] != tg.store.get(final["observer_revision"])["payload"]["new_observer_sha256"],
        "packaging_repair_registered": tg.store.get(final["packaging_repair"])["payload"]["semantic_changes"] is False,
        "lossy_page_context_observed": evaluation["contexts"]["lossy-tsvector"]["precheck_events"] == 519 and evaluation["contexts"]["lossy-tsvector"]["lossy_recheck_returns"] == 519,
        "standard_trgm_lossy_not_activated": evaluation["contexts"]["exact-trgm-control"]["all_exact"] and evaluation["contexts"]["exact-trgm-control"]["lossy_events"] == 0,
        "pending_shim_values_exact": evaluation["contexts"]["pending-tri-only"]["callback_results"] == {"1": 2, "2": 0} and evaluation["contexts"]["pending-tri-only"]["shim_results"]["1"]["result_code"] == 1 and evaluation["contexts"]["pending-tri-only"]["shim_results"]["2"]["result_code"] == 0,
        "composite_has_two_keys": len(evaluation["contexts"]["composite"]["start_keys"]) == 2 and len(evaluation["contexts"]["composite"]["candidate_keys"]) == 2,
        "guided_not_open_world": all(tg.store.get(item)["payload"]["automatic_open_world_discovery"] is False for item in (final["known_obligation"], final["new_obligation"])),
    }
    result = {
        "schema": "pgkg-t03-independent-verification-v1",
        "valid": all(checks.values()) and not mismatched and not missing,
        "checks": checks, "head": chain["head"], "commits": chain["commits"],
        "evidence_checked": len(tg.store.objects("Evidence")), "failed_attempts": len(failures),
        "mismatched": mismatched, "missing": missing, "store_summary": tg.store.summary(),
    }
    (ROOT / "independent-verification.json").write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
