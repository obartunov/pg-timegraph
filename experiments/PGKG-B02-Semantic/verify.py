#!/usr/bin/env python3
"""Independent reproducibility, provenance and semantic checks for PGKG-B02."""
from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parents[1]
sys.path.insert(0, str(PROJECT))
from timegraph.adapters.pgkg_b02_semantic import (  # noqa: E402
    analyze_change,
    extend_tg003,
    load_json,
    sha256,
    verify_extended_graph,
    write_json,
)
from timegraph.core import TimeGraph  # noqa: E402


def main() -> int:
    protocol = load_json(ROOT / "protocol.json")
    catalog = load_json(ROOT / protocol["catalog"])
    base = load_json(ROOT / protocol["base_graph"])
    prereg = load_json(ROOT / "preregistration.json")
    pre = load_json(ROOT / "preregistration-export.json")
    saved = load_json(ROOT / "analysis.json")
    extended = load_json(ROOT / "pgkg-hstore-extended.json")
    histories = load_json(ROOT / "histories.json")
    final = load_json(ROOT / "finalization.json")
    tg = TimeGraph(ROOT / "semantic-timegraph.db")
    chain = tg.store.verify()

    recomputed_extended = extend_tg003(base, catalog)
    extension = verify_extended_graph(base, extended)
    recomputed = analyze_change(catalog, protocol, ROOT)
    answers = saved["answers"]
    q2 = answers["q2_index_compatibility"]
    q4 = answers["q4_recheck"]
    runtime = answers["q6_missing_knowledge"]["runtime_evidence"]

    missing, mismatched = [], []
    for item in tg.store.objects("Evidence"):
        path = ROOT / item["payload"]["path"]
        if not path.is_file():
            missing.append(item["payload"]["path"])
        elif sha256(path) != item["payload"]["sha256"]:
            mismatched.append(item["payload"]["path"])

    with tempfile.TemporaryDirectory(prefix="pgkg-b02-verify-") as temporary:
        work = Path(temporary)
        target = work / "contrib/hstore/hstore_gin.c"
        target.parent.mkdir(parents=True)
        target.write_bytes((ROOT / "evidence/source/hstore_gin.c").read_bytes())
        patch_check = subprocess.run(
            ["git", "apply", "--check", str(ROOT / protocol["change"]["patch"])],
            cwd=work, capture_output=True, text=True,
        )

    pre_objects = {item["id"]: item for item in pre["objects"]}
    frozen_claims_unchanged = all(
        tg.store.get(identifier)["payload"] == pre_objects[identifier]["payload"]
        for identifier in prereg["claims"].values()
    )
    analysis_observation = tg.store.get(final["observation"])
    knowledge = tg.store.get(final["knowledge"])
    previous_knowledge = tg.store.get(final["previous_knowledge"])
    relation_kinds = {item["kind"] for item in tg.store.relations()}
    required_semantic_relations = {"requires", "guarantees", "produces", "interprets", "preserves", "justified_by", "refuted_by", "supersedes"}
    runtime_observations = [item for item in tg.store.objects("Observation") if item["payload"].get("runtime")]
    draft_assessment = tg.store.get(final["assessments"]["draft_false_negative_oracle"])
    old_false_exact = tg.store.get("assessment:pgkg-b02:contains-index-exact:k1")
    supersedes_alias = tg.store.relations(kind="supersedes", source="fn:hs_contains", target="fn:hstore_contains")

    checks = {
        "hash_chain_valid": chain["valid"],
        "final_head_matches": chain["head"] == final["head"],
        "all_evidence_hashes_valid": not missing and not mismatched,
        "protocol_catalog_graph_patch_frozen": (
            sha256(ROOT / "protocol.json") == prereg["protocol_sha256"]
            and sha256(ROOT / protocol["catalog"]) == prereg["catalog_sha256"]
            and sha256(ROOT / protocol["base_graph"]) == prereg["base_graph_sha256"]
            and sha256(ROOT / protocol["change"]["patch"]) == prereg["patch_sha256"]
        ),
        "preregistration_had_no_change_analysis": prereg["analysis_outputs_observed"] is False and not any(
            item["kind"] == "Observation" and item["payload"].get("projection", "").startswith("producer paths")
            for item in pre["objects"]
        ),
        "frozen_claims_unchanged": frozen_claims_unchanged,
        "analysis_reproducible": saved["answers"] == recomputed["answers"] and saved["checks"] == recomputed["checks"],
        "extended_graph_reproducible": extended == recomputed_extended,
        "extended_graph_valid": extension["valid"],
        "original_node_ids_preserved": extended["nodes"][:22848] == base["nodes"] and extended["nodes"][473][4] == "gingetbitmap",
        "original_structural_edges_preserved": extended["edges"] == base["edges"] and len(extended["edges"]) == 121172,
        "five_hstore_nodes_appended": len(extended["nodes"]) == 22853,
        "shared_contains_producer_discovered": "repr:query:contains:baseline" in answers["q1_affected_operations"]["shared_representations"],
        "key_query_not_misattributed": "repr:query:keys:baseline" not in answers["q1_affected_operations"]["shared_representations"],
        "all_four_operations_affected": {item["operation"] for item in answers["q1_affected_operations"]["operations"]} == {"op:contains", "op:exists", "op:exists-any", "op:exists-all"},
        "old_index_read_compatible_static": q2["old_index_read_compatible_static"] is True,
        "fresh_index_correct_static": q2["fresh_index_sql_correct_static"] is True,
        "reindex_result_not_entry_equivalence": q2["reindex_sql_result_equivalent_static"] is True and q2["reindex_entry_multiset_equivalent"] is False and q2["reindex_candidate_set_equivalent"] is False,
        "runtime_remains_unknown": q2["old_index_runtime_status"] == q2["fresh_index_runtime_status"] == "unknown_in",
        "contains_recheck_mandatory": q4["contains_recheck_remains_mandatory"] is True and q4["contains_heap_oracle"] == "fn:hstore_contains",
        "key_operations_no_recheck": q4["key_operations_recheck_remains_false"] is True,
        "wrong_value_is_selectivity_control": any(item["id"] == "counterexample:wrong-value" and item["baseline_index_candidate"] is False and item["k_only_index_candidate"] is True for item in answers["q5_counterexamples_and_regressions"]["counterexamples"]),
        "false_negative_draft_rejected": saved["checks"]["draft_false_negative_oracle_rejected"] and draft_assessment["payload"]["status"] == "refuted_in",
        "failed_design_preserved": (ROOT / "failed-attempts/semantic-catalog-v1/semantic-catalog.json").is_file() and tg.store.get("failed-attempt:pgkg-b02:semantic-catalog-v1")["payload"]["semantic_support"] is False,
        "failed_analyzer_runs_preserved": all((ROOT / "failed-attempts" / name / "error.json").is_file() for name in ("analyzer-v1-q5-keyerror", "analyzer-v2-reindex-check-negation")) and all(load_json(ROOT / "failed-attempts" / name / "error.json")["semantic_support"] is False for name in ("analyzer-v1-q5-keyerror", "analyzer-v2-reindex-check-negation")),
        "legacy_alias_not_supersession": not supersedes_alias and any(item["kind"] == "alias_of" and item["source"] == "fn:hs_contains" and item["target"] == "fn:hstore_contains" for item in tg.store.relations()),
        "all_required_semantic_relation_kinds": required_semantic_relations <= relation_kinds,
        "three_history_projections": set(histories) >= {"execution_history", "object_history", "design_history"} and len(tg.store.objects("HistoryProjection")) == 3,
        "execution_history_has_no_postgresql_run": histories["execution_history"]["postgresql_executions"] == [] and histories["execution_history"]["harness_execution"]["postgresql_executed"] is False,
        "000e_000h_unavailable_not_refuted": {item["experiment"] for item in runtime} == {"000e", "000f", "000g", "000h"} and all(item["status"] == "unknown_in" and item["absence_means_experiment_did_not_happen"] is False for item in runtime),
        "no_mocked_runtime_observation": not runtime_observations and final["runtime_observations"] == 0,
        "no_new_instrumentation": answers["q6_missing_knowledge"]["new_instrumentation_points_added"] == [] and answers["q6_missing_knowledge"]["new_instrumentation_justified"] is False,
        "knowledge_revision_supersedes_without_deletion": any(item["kind"] == "supersedes" and item["source"] == final["knowledge"] and item["target"] == final["previous_knowledge"] for item in tg.store.relations()) and knowledge is not None and previous_knowledge is not None,
        "prior_refutation_assessment_preserved": old_false_exact["payload"]["status"] == "refuted_in",
        "patch_applies_to_exact_source": patch_check.returncode == 0 and load_json(ROOT / "patch-validation.json")["git_apply_check"] == "valid",
        "no_build_or_community_claim": not protocol["change"]["build_executed"] and not protocol["change"]["postgresql_executed"] and not protocol["change"]["community_submission_authorized"],
        "static_observation_not_runtime": analysis_observation["payload"]["runtime"] is False and analysis_observation["payload"]["valid"] is True,
        "guided_not_open_world": not saved["automatic_open_world_discovery"] and not final["automatic_open_world_discovery"],
    }
    result = {
        "schema": "pgkg-b02-semantic-independent-verification-v1",
        "valid": all(checks.values()),
        "checks": checks,
        "head": chain["head"],
        "commits": chain["commits"],
        "evidence_checked": len(tg.store.objects("Evidence")),
        "missing": missing,
        "mismatched": mismatched,
        "patch_check_stderr": patch_check.stderr,
        "store_summary": tg.store.summary(),
        "postgresql_executed": False,
        "automatic_open_world_discovery": False,
    }
    write_json(ROOT / "independent-verification.json", result)
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
