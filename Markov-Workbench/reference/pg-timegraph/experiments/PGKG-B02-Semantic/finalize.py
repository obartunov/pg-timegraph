#!/usr/bin/env python3
"""Append static B02 assessments and a scoped KnowledgeVersion; never invent runtime Evidence."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parents[1]
sys.path.insert(0, str(PROJECT))
from timegraph.adapters.pgkg_b02_semantic import load_json, sha256, verify_extended_graph, write_json  # noqa: E402
from timegraph.core import TimeGraph, obj, rel  # noqa: E402


def evidence(path: Path, evidence_class: str = "static-output") -> dict:
    relative = path.relative_to(ROOT).as_posix()
    digest = sha256(path)
    return obj("Evidence", f"evidence:pgkg-b02-semantic:{digest}:{relative}", {
        "experiment": "PGKG-B02-Semantic",
        "path": relative,
        "sha256": digest,
        "size": path.stat().st_size,
        "evidence_class": evidence_class,
        "runtime": False,
    })


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", type=Path, default=ROOT / "semantic-timegraph.db")
    args = parser.parse_args()
    prereg = load_json(ROOT / "preregistration.json")
    protocol = load_json(ROOT / "protocol.json")
    catalog = load_json(ROOT / protocol["catalog"])
    base = load_json(ROOT / protocol["base_graph"])
    analysis = load_json(ROOT / "analysis.json")
    histories = load_json(ROOT / "histories.json")
    extended = load_json(ROOT / "pgkg-hstore-extended.json")
    if not analysis["valid"] or not verify_extended_graph(base, extended)["valid"]:
        raise RuntimeError("refusing to finalize invalid static analysis")
    for key, path in (
        ("protocol_sha256", ROOT / "protocol.json"),
        ("catalog_sha256", ROOT / protocol["catalog"]),
        ("base_graph_sha256", ROOT / protocol["base_graph"]),
        ("patch_sha256", ROOT / protocol["change"]["patch"]),
        ("patch_validation_sha256", ROOT / "patch-validation.json"),
    ):
        if sha256(path) != prereg[key]:
            raise RuntimeError(f"frozen input changed: {path}")

    tg = TimeGraph(args.database)
    if tg.store.verify()["head"] != prereg["head"]:
        raise RuntimeError("graph changed between preregistration and finalization")
    if tg.store.get(prereg["knowledge"]) is not None:
        raise RuntimeError("final KnowledgeVersion already exists")

    names = [
        "protocol.json", "preregistration.json", "gin-extract-hstore-k-only.patch",
        "patch-validation.json", "analysis.json", "histories.json",
        "pgkg-hstore-extended.json", "hstore-k-only-regression.sql",
        "preregister.py", "analyze.py", "finalize.py",
    ]
    names += [
        path.relative_to(ROOT).as_posix()
        for directory in sorted((ROOT / "failed-attempts").glob("analyzer-*"))
        for path in sorted(directory.rglob("*")) if path.is_file()
    ]
    evidence_objects = {name: evidence(ROOT / name) for name in names}

    activity = "activity:pgkg-b02:static-k-only-analysis:v1"
    observation = "observation:pgkg-b02:static-k-only-analysis:v1"
    analysis_id = "analysis:pgkg-b02:k-only:v1"
    objects = list(evidence_objects.values()) + [
        obj("Excitation", activity, {
            "kind": "graph-driven exact-source change analysis",
            "valid_observer": True,
            "postgresql_executed": False,
            "whole_system_tracing": False,
            "automatic_open_world_discovery": False,
        }),
        obj("Observation", observation, {
            "experiment": "PGKG-B02-Semantic",
            "projection": "producer paths, representation changes, operation obligations and available runtime files",
            "runtime": False,
            "valid": True,
            "analysis_valid": analysis["valid"],
            "limitations": ["Static analysis only", "No changed build", "No physical index observation", "000e-000h unavailable"],
        }),
        obj("AnalysisResult", analysis_id, {
            "change": protocol["change"]["id"],
            "answers": analysis["answers"],
            "checks": analysis["checks"],
            "valid": analysis["valid"],
            "runtime": False,
        }),
        obj("RepresentationVersion", "repr:stored:k-only:v1", {
            "kind": "stored-gin-text-entries",
            "entry_classes": analysis["representation_changes"]["repr:stored:baseline"]["after"],
            "design_only": True,
            "physical_index_observed": False,
        }),
        obj("RepresentationVersion", "repr:query:contains:k-only:v1", {
            "kind": "contains-query-gin-text-entries",
            "entry_classes": analysis["representation_changes"]["repr:query:contains:baseline"]["after"],
            "design_only": True,
        }),
    ]
    for name, projection in histories.items():
        if name in {"execution_history", "object_history", "design_history"}:
            objects.append(obj("HistoryProjection", f"history:pgkg-b02:{name}:v1", projection))

    relations = [
        rel("generated_by", observation, activity),
        rel("uses", activity, protocol["change"]["id"]),
        rel("derived_from", observation, evidence_objects["analysis.json"]["id"]),
        rel("derived_from", observation, evidence_objects["histories.json"]["id"]),
        rel("derived_from", analysis_id, observation),
        rel("derived_from", analysis_id, evidence_objects["pgkg-hstore-extended.json"]["id"]),
        rel("derived_from", analysis_id, evidence_objects["gin-extract-hstore-k-only.patch"]["id"]),
        rel("produces", protocol["change"]["id"], analysis_id),
        rel("produces", "fn:gin_extract_hstore", "repr:stored:k-only:v1", {"change": protocol["change"]["id"], "design_only": True}),
        rel("produces", "fn:gin_extract_hstore_query", "repr:query:contains:k-only:v1", {"via_function": "fn:gin_extract_hstore", "change": protocol["change"]["id"], "design_only": True}),
        rel("supersedes", "repr:stored:k-only:v1", "repr:stored:baseline", {"scope": "fresh-build design only; existing physical indexes are not rewritten"}),
        rel("supersedes", "repr:query:contains:k-only:v1", "repr:query:contains:baseline", {"scope": "changed-code design only"}),
        rel("preserves", "repr:stored:k-only:v1", "obl:exists-completeness", {"static": True, "runtime": "unknown_in"}),
        rel("preserves", "repr:stored:k-only:v1", "obl:exists-any-completeness", {"static": True, "runtime": "unknown_in"}),
        rel("preserves", "repr:stored:k-only:v1", "obl:exists-all-completeness", {"static": True, "runtime": "unknown_in"}),
        rel("refuted_by", "claim:pgkg-b02:k-only-fresh-index-false-negative:v1", "counterexample:same-pair-true", {"reason": "The shared producer emits K on both stored and @> query sides; the true row reaches recheck."}),
    ]
    for name in ("execution_history", "object_history", "design_history"):
        relations.append(rel("derived_from", f"history:pgkg-b02:{name}:v1", analysis_id))
    tg.record(objects, relations, metadata={"operation": "pgkg_b02_import_static_analysis_and_three_histories", "runtime_observations": 0})

    estimate = "state-estimate:pgkg-b02:k-only-static:v1"
    tg.derive_state_estimate(estimate, [observation], {
        "affected_operations": [item["operation"] for item in analysis["answers"]["q1_affected_operations"]["operations"]],
        "old_index_read_compatible_static": analysis["answers"]["q2_index_compatibility"]["old_index_read_compatible_static"],
        "fresh_index_sql_correct_static": analysis["answers"]["q2_index_compatibility"]["fresh_index_sql_correct_static"],
        "runtime_status": "unknown_in",
        "available_000e_000h": sum(item["status"] == "available_uninterpreted" for item in analysis["answers"]["q6_missing_knowledge"]["runtime_evidence"]),
    }, consistency="local", coverage={"source_static": True, "postgresql_runtime": False, "physical_index_state": False, "whole_system": False})

    answers = analysis["answers"]
    assessments = {}
    specifications = {
        "operations": ("supported_in", answers["q1_affected_operations"]["shared_producer_paths"]),
        "index_compatibility": ("supported_in", answers["q2_index_compatibility"]),
        "completeness": ("supported_in", answers["q3_completeness_revalidation"]),
        "recheck": ("supported_in", answers["q4_recheck"]),
        "counterexamples": ("supported_in", {"counterexamples": len(answers["q5_counterexamples_and_regressions"]["counterexamples"]), "test_status": "designed_not_executed"}),
        "missing": ("unknown_in", answers["q6_missing_knowledge"]),
    }
    for name, claim in prereg["claims"].items():
        status, model = specifications[name]
        assessment = f"assessment:pgkg-b02:{name}:k2"
        tg.assess(assessment, claim, status=status, scope={
            "source_commit": protocol["source_commit"],
            "patch_sha256": prereg["patch_sha256"],
            "static_source_analysis": True,
            "postgresql_executed": False,
            "runtime_status": "unknown_in",
        }, evidence_ids=[observation, evidence_objects["analysis.json"]["id"]], model=model)
        assessments[name] = assessment

    draft_assessment = "assessment:pgkg-b02:draft-false-negative-oracle:k2"
    tg.assess(draft_assessment, "claim:pgkg-b02:k-only-fresh-index-false-negative:v1", status="refuted_in", scope={
        "source_anchor": "hstore_gin.c:89-95",
        "counterexample": "a=>x @> a=>x",
        "failed_catalog_preserved": True,
        "not_a_runtime_observation": True,
    }, evidence_ids=[observation, evidence_objects["analysis.json"]["id"]], model={
        "failure_plane": "semantic interpretation",
        "shared_producer": "gin_extract_hstore_query calls gin_extract_hstore for strategy 7",
        "correction": "Both stored and @> query extraction emit K only; correctness is preserved statically while selectivity weakens.",
    })
    assessments["draft_false_negative_oracle"] = draft_assessment

    tg.new_knowledge_version(prereg["knowledge"], list(assessments.values()), previous_id=prereg["previous_knowledge"], reason="K-only change analysis derived from exact source and semantic producer paths. Static compatibility/correctness conclusions are bounded; runtime Evidence and quantitative selectivity remain unknown. The erroneous draft oracle is refuted without deleting its history.")
    verification = tg.store.verify()
    report = {
        "schema": "pgkg-b02-semantic-finalization-v1",
        "valid": verification["valid"],
        "head": verification["head"],
        "knowledge": prereg["knowledge"],
        "previous_knowledge": prereg["previous_knowledge"],
        "observation": observation,
        "state_estimate": estimate,
        "assessments": assessments,
        "history_projections": ["execution_history", "object_history", "design_history"],
        "postgresql_executed": False,
        "runtime_observations": 0,
        "automatic_open_world_discovery": False,
        "store_summary": tg.store.summary(),
    }
    write_json(ROOT / "finalization.json", report)
    write_json(ROOT / "semantic-timegraph.json", tg.store.export())
    print({"head": report["head"], "objects": report["store_summary"]["objects"], "relations": report["store_summary"]["relations"], "runtime_observations": 0})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
