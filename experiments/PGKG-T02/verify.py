#!/usr/bin/env python3
"""Independent consistency checks for the completed PGKG-T02 handoff."""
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
    tg = TimeGraph(ROOT / "t02-timegraph.db")
    chain = tg.store.verify()
    mismatched = []
    missing = []
    archived_recoveries = 0
    relocation_index = load(ROOT / "evidence/archive/relocation-index.json")
    relocation_ids = {item["evidence_id"]: item for item in relocation_index["relocations"]}
    for evidence in tg.store.objects("Evidence"):
        path = ROOT / "evidence" / evidence["payload"]["path"]
        if path.is_file() and sha256(path) == evidence["payload"]["sha256"]:
            continue
        archived = ROOT / "evidence/archive" / evidence["payload"]["sha256"] / evidence["payload"]["path"]
        if not archived.is_file():
            missing.append(str(archived))
        elif sha256(archived) != evidence["payload"]["sha256"] or evidence["id"] not in relocation_ids:
            mismatched.append(str(archived))
        else:
            archived_recoveries += 1
    pre = load(PROJECT / "demo/t02-preregistration-export.json")
    pre_ids = {item["id"] for item in pre["objects"]}
    checks = {
        "hash_chain_valid": chain["valid"],
        "final_head_matches": chain["head"] == final["head"],
        "preregistration_had_zero_runtime_observations": prereg["runtime_observations_recorded"] == 0,
        "evaluation_valid": evaluation["valid"],
        "all_frozen_predictions_supported": all(item["status"] == "supported_in" for item in evaluation["predictions"].values()),
        "old_per_tid_interpretation_refuted": tg.store.get(final["old_t01_assessment_refuted"])["payload"]["status"] == "refuted_in",
        "candidate_absent_before_extraction": final["extracted_obligation"] not in pre_ids,
        "candidate_present_after_extraction": tg.store.get(final["extracted_obligation"]) is not None,
        "knowledge_revision_supersedes_old": any(edge["kind"] == "supersedes" and edge["source"] == final["knowledge"] and edge["target"] == final["previous_knowledge"] for edge in tg.store.relations()),
        "failed_attempts_preserved": all((ROOT / "evidence/failed-attempts" / item["path"]).exists() for item in load(ROOT / "failed-attempts/manifest.json")["attempts"]),
        "original_t01_report_preserved": sha256(ROOT / "evidence/t01-report-v1.md") == "63cbe81f4e9ef17ed8c1f772359b6b14930bd56992634a3636fe0f991de19a2b",
        "guided_not_open_world": tg.store.get(final["extracted_obligation"])["payload"]["automatic_open_world_discovery"] is False,
        "packaging_repair_registered": tg.store.get(final["packaging_repair"]) is not None and archived_recoveries == final["evidence_relocations"] == 4,
        "lost_documents_have_no_candidate_calls": all(item["lost_id_absent_from_candidates"] for item in evaluation["workloads"].values()),
        "derived_maps_match_independent_key_contrast": [evaluation["workloads"][name]["derived_not_observed_lost_document_check"] for name in ("sigma-like", "sigma-regex", "turkish-ilike", "nondet-equality", "nondet-like")] == [[1, 0], [0, 1], [1, 1, 0, 1, 1, 1], [0, 0, 0, 0, 1], [0, 0]],
    }
    result = {
        "schema": "pgkg-t02-independent-verification-v1",
        "valid": all(checks.values()) and not mismatched and not missing,
        "checks": checks,
        "head": chain["head"],
        "commits": chain["commits"],
        "evidence_checked": len(tg.store.objects("Evidence")),
        "failed_attempts": len(load(ROOT / "failed-attempts/manifest.json")["attempts"]),
        "archived_recoveries": archived_recoveries,
        "mismatched": mismatched,
        "missing": missing,
        "store_summary": tg.store.summary(),
    }
    (ROOT / "independent-verification.json").write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
