#!/usr/bin/env python3
"""Independent consistency checks for TRGM-FILTER-01, including refutations."""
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
    diagnostics = load(ROOT / "refutation-diagnostics.json")
    run = load(ROOT / "evidence/runs/old-index/run.json")
    tg = TimeGraph(ROOT / "filter-timegraph.db")
    chain = tg.store.verify()
    mismatched = []
    missing = []
    for item in tg.store.objects("Evidence"):
        path = ROOT / "evidence" / item["payload"]["path"]
        if not path.is_file():
            missing.append(str(path))
        elif sha256(path) != item["payload"]["sha256"]:
            mismatched.append(str(path))
    pre = load(PROJECT / "demo/filter-preregistration-export.json")
    failures = load(ROOT / "failed-attempts/manifest.json")["attempts"]
    invalid = final["invalid_observations"].values()
    invalid_support = [edge["id"] for target in invalid for edge in tg.store.relations(kind="supported_by", target=target)]
    statuses = {name: item["status"] for name, item in evaluation["predictions"].items()}
    expected_refuted = {"safe-ascii-is-correct-and-selective", "boolean-alternative-is-a-valid-narrow-witness"}
    graph_statuses = {name: tg.store.get(assessment)["payload"]["status"] for name, assessment in final["assessments"].items()}
    certificate = tg.store.get(final["certificate_assessment"])
    observer_revision = load(ROOT / "observer-revision-v2.json")
    collector_revision = load(ROOT / "harness-revision-v8.json")
    evaluator_revision = load(ROOT / "evaluator-revision-v4.json")
    checks = {
        "hash_chain_valid": chain["valid"],
        "final_head_matches": chain["head"] == final["head"],
        "preregistration_had_zero_runtime_observations": prereg["runtime_observations_recorded"] == 0 and all(item["kind"] != "Observation" for item in pre["objects"]),
        "protocol_unchanged": sha256(ROOT / "protocol.json") == prereg["protocol_sha256"],
        "patch_unchanged": sha256(ROOT / "trgm-filter-01.patch") == prereg["patch_sha256"],
        "observer_revision_bounded": observer_revision["old_observer_sha256"] == prereg["observer_sha256"] and observer_revision["new_observer_sha256"] == sha256(ROOT / "frida_agent_filter.js") and not observer_revision["predictions_changed"],
        "collector_revision_bounded": collector_revision["new_collector_sha256"] == sha256(ROOT / "collect.py") and not collector_revision["predictions_changed"],
        "evaluator_revision_bounded": evaluator_revision["new_evaluator_sha256"] == sha256(ROOT / "analysis.py") and not evaluator_revision["oracles_changed"],
        "evaluation_valid": evaluation["valid"],
        "eight_preregistered_predictions": len(prereg["predictions"]) == 8 and len(statuses) == 8,
        "six_supported_two_refuted": list(statuses.values()).count("supported_in") == 6 and set(name for name, status in statuses.items() if status == "refuted_in") == expected_refuted,
        "graph_preserves_frozen_statuses": graph_statuses == statuses,
        "valid_run_has_no_observer_errors": run["valid"] and not run["observer_errors"] and run["plans_valid"] and run["events"] == 846,
        "six_old_index_files_unchanged": run["index_bytes_unchanged"] and len(evaluation["details"]["old-index"]["before"]) == 6 and evaluation["details"]["old-index"]["unchanged"],
        "fallback_candidates_complete": all(evaluation["details"]["fallback-cost"][name]["recheck"]["candidates"]["ids"] == list(range(8)) for name in ("ascii-like", "greek-like", "mixed-like")),
        "safe_actual_candidates_preserved": evaluation["details"]["safe-ascii"]["ascii-like"]["recheck"]["candidates"]["ids"] == [2, 3, 4],
        "postgrres_missing_gre_explains_refutation": diagnostics["safe_ascii_candidate_oracle"]["missing"] == ["gre"],
        "boolean_sequential_empty_explains_refutation": diagnostics["boolean_witness_oracle"]["sequential_ids"] == [] and not evaluation["details"]["boolean-witness"]["bitmap_or_present"],
        "knowledge_revision_supersedes_old": any(edge["kind"] == "supersedes" and edge["source"] == final["knowledge"] and edge["target"] == final["previous_knowledge"] for edge in tg.store.relations()),
        "failed_attempts_preserved": len(failures) == 10 and all((ROOT / "failed-attempts" / item["path"]).exists() for item in failures),
        "invalid_runs_not_semantic_support": all(tg.store.get(item)["payload"]["valid"] is False for item in invalid) and not invalid_support,
        "revisions_registered": len(tg.store.objects("HarnessRevision")) == 7 and len(tg.store.objects("ObserverRevision")) == 1 and len(tg.store.objects("EvaluatorRevision")) == 3,
        "certificate_is_bounded_proof": certificate["payload"]["status"] == "proved_under" and "not_proved" in certificate["payload"]["scope"],
        "diagnostics_are_not_new_predictions": all(tg.store.get(item)["payload"]["model"]["frozen_prediction_remains"] == "refuted_in" for item in final["diagnostic_assessments"]),
        "guided_not_open_world": final["automatic_open_world_discovery"] is False,
    }
    result = {
        "schema": "trgm-filter-01-independent-verification-v1",
        "valid": all(checks.values()) and not mismatched and not missing,
        "checks": checks, "head": chain["head"], "commits": chain["commits"],
        "evidence_checked": len(tg.store.objects("Evidence")), "failed_attempts": len(failures),
        "supported_predictions": 6, "refuted_predictions": 2,
        "mismatched": mismatched, "missing": missing, "store_summary": tg.store.summary(),
    }
    (ROOT / "independent-verification.json").write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
