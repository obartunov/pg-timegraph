#!/usr/bin/env python3
"""Register the frozen B02-Semantic protocol before running the change analyzer."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parents[1]
sys.path.insert(0, str(PROJECT))
from timegraph.adapters.pgkg_b02_semantic import load_json, sha256, write_json  # noqa: E402
from timegraph.core import TimeGraph, obj, rel  # noqa: E402


CLAIMS = {
    "operations": "Affected operations must be derived from stored and query representation producer paths.",
    "index_compatibility": "Old-index reads, fresh-index correctness, REINDEX result equivalence and representation equivalence must be assessed separately.",
    "completeness": "Every affected no-false-negative obligation requires a scoped static reassessment and remains runtime-unknown without execution Evidence.",
    "recheck": "Heap recheck requirements must follow operation semantics rather than candidate presence.",
    "counterexamples": "Applicable counterexamples and existing regression anchors must be selected by affected operations.",
    "missing": "Available inputs establish the runtime behavior of 000e-000h and the changed build.",
}


def evidence(path: Path) -> dict:
    relative = path.relative_to(ROOT).as_posix()
    digest = sha256(path)
    return obj("Evidence", f"evidence:pgkg-b02-semantic:{digest}:{relative}", {
        "experiment": "PGKG-B02-Semantic",
        "path": relative,
        "sha256": digest,
        "size": path.stat().st_size,
        "evidence_class": "exact-source" if relative.startswith("evidence/source/") else "static-input",
        "runtime": False,
    })


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", type=Path, default=ROOT / "semantic-timegraph.db")
    args = parser.parse_args()
    if args.database.exists():
        raise RuntimeError(f"refusing to overwrite existing database: {args.database}")
    protocol = load_json(ROOT / "protocol.json")
    catalog = load_json(ROOT / protocol["catalog"])
    base = load_json(ROOT / protocol["base_graph"])

    initial_paths = [ROOT / protocol["catalog"], ROOT / protocol["base_graph"]]
    initial_paths += sorted((ROOT / "evidence/source").glob("*"))
    initial_paths += [ROOT / "failed-attempts/manifest.json", ROOT / "failed-attempts/semantic-catalog-v1/semantic-catalog.json"]
    evidence_objects = {path.relative_to(ROOT).as_posix(): evidence(path) for path in initial_paths}

    objects = list(evidence_objects.values()) + [
        obj("SourceRevision", "source:pgkg-b02:f03a0f8", catalog["source"]),
        obj("DesignVersion", "design:pgkg-b02-semantic-catalog:v1", {"status": "failed-preserved", "semantic_support": False}),
        obj("DesignVersion", catalog["catalog_id"], {"status": "corrected-source-backed", "schema": catalog["schema"]}),
        obj("ChangeSet", protocol["change"]["id"], protocol["change"]),
        obj("FailedAttempt", "failed-attempt:pgkg-b02:semantic-catalog-v1", load_json(ROOT / "failed-attempts/manifest.json")["attempts"][0]),
    ]
    objects += [obj("RepresentationVersion", item["id"], item) for item in catalog["representations"]]
    objects += [obj("SourceFunction", item["id"], item) for item in catalog["functions"]]
    objects += [obj("Operation", item["id"], item) for item in catalog["operations"]]
    objects += [obj("SemanticObligation", item["id"], item) for item in catalog["obligations"]]
    objects += [obj("Counterexample", item["id"], item) for item in catalog["counterexamples"]]
    objects += [obj("ClaimVersion", item["id"], {**item, "prediction": False}) for item in catalog["claims"]]
    claim_ids = {}
    for name, statement in CLAIMS.items():
        identifier = f"claim:pgkg-b02-semantic:{name}:v1"
        claim_ids[name] = identifier
        objects.append(obj("ClaimVersion", identifier, {
            "statement": statement,
            "prediction": False,
            "preregistered_before_change_analysis": True,
            "protocol_sha256": sha256(ROOT / "protocol.json"),
        }))
    objects.append(obj("ClaimVersion", "claim:pgkg-b02:k-only-fresh-index-false-negative:v1", {
        "statement": "The registered K-only patch leaves @> query V/N entries unchanged and rejects a=>x @> a=>x before heap recheck.",
        "origin": "failed semantic-catalog-v1",
        "prediction": False,
        "semantic_support": False,
    }))

    relations = [
        rel("derived_from", "design:pgkg-b02-semantic-catalog:v1", evidence_objects["failed-attempts/semantic-catalog-v1/semantic-catalog.json"]["id"]),
        rel("derived_from", catalog["catalog_id"], evidence_objects[protocol["catalog"]]["id"]),
        rel("derived_from", "failed-attempt:pgkg-b02:semantic-catalog-v1", evidence_objects["failed-attempts/manifest.json"]["id"]),
        rel("affects", protocol["change"]["id"], protocol["change"]["function"]),
    ]
    for item in catalog["relations"]:
        relations.append(rel(item["kind"], item["source"], item["target"], {key: value for key, value in item.items() if key not in {"kind", "source", "target"}}))
    for relative, item in evidence_objects.items():
        if relative.startswith("evidence/source/"):
            relations.append(rel("derived_from", "source:pgkg-b02:f03a0f8", item["id"]))

    tg = TimeGraph(args.database)
    tg.record(objects, relations, metadata={"operation": "pgkg_b02_semantic_preregister_objects_and_protocol", "runtime_observations": 0})

    activity = "activity:pgkg-b02:exact-source-reading:v1"
    observation = "observation:pgkg-b02:exact-source-reading:v1"
    tg.record([
        obj("Excitation", activity, {"kind": "exact archived source reading", "postgresql_executed": False, "valid_observer": True}),
        obj("Observation", observation, {
            "experiment": "PGKG-B02-Semantic",
            "projection": "hstore source, SQL opclass, regression anchors and original TG-003 positional schema",
            "runtime": False,
            "valid": True,
            "source_commit": catalog["source"]["commit"],
            "limitations": ["No changed build", "No PostgreSQL execution", "No 000e-000h runtime Evidence"],
        }),
    ], [
        rel("generated_by", observation, activity),
        rel("uses", activity, "source:pgkg-b02:f03a0f8"),
        rel("derived_from", observation, evidence_objects["evidence/source/hstore_gin.c"]["id"]),
        rel("derived_from", observation, evidence_objects["evidence/source/hstore_op.c"]["id"]),
        rel("derived_from", observation, evidence_objects[protocol["base_graph"]]["id"]),
    ], metadata={"operation": "pgkg_b02_register_static_source_observation"})

    baseline_claim = "claim:pgkg-b02:baseline-source-contract:v1"
    tg.record([obj("ClaimVersion", baseline_claim, {
        "statement": "Baseline @> uses shared K/V/N extraction and heap recheck; key operations directly extract K and use their strategy-specific consistency rules.",
        "prediction": False,
    })], [rel("derived_from", baseline_claim, observation)])
    baseline_assessment = "assessment:pgkg-b02:baseline-source-contract:k1"
    tg.assess(baseline_assessment, baseline_claim, status="proved_under", scope={
        "source_commit": catalog["source"]["commit"],
        "source_files": ["hstore_gin.c", "hstore_op.c", "hstore--1.4.sql"],
        "runtime_generalization": False,
    }, evidence_ids=[observation, evidence_objects["evidence/source/hstore_gin.c"]["id"], evidence_objects["evidence/source/hstore_op.c"]["id"]])
    false_exact_assessment = "assessment:pgkg-b02:contains-index-exact:k1"
    tg.assess(false_exact_assessment, "claim:contains-index-entries-are-exact", status="refuted_in", scope={
        "counterexample": "a=>x,b=>y @> a=>y",
        "source_level": True,
    }, evidence_ids=[observation])
    tg.new_knowledge_version("knowledge:pgkg-b02-semantic:k1", [baseline_assessment, false_exact_assessment], reason="Baseline hstore source semantics; the failed catalog draft is preserved but has no semantic support.")

    verification = tg.store.verify()
    prereg = {
        "schema": "pgkg-b02-semantic-preregistration-v1",
        "protocol_sha256": sha256(ROOT / "protocol.json"),
        "catalog_sha256": sha256(ROOT / protocol["catalog"]),
        "base_graph_sha256": sha256(ROOT / protocol["base_graph"]),
        "patch_sha256": sha256(ROOT / protocol["change"]["patch"]),
        "patch_validation_sha256": sha256(ROOT / "patch-validation.json"),
        "database": str(args.database),
        "head": verification["head"],
        "previous_knowledge": "knowledge:pgkg-b02-semantic:k1",
        "knowledge": "knowledge:pgkg-b02-semantic:k2",
        "claims": claim_ids,
        "baseline_observation": observation,
        "change_analysis_observations": 0,
        "postgresql_runtime_observations": 0,
        "analysis_outputs_observed": False,
        "automatic_open_world_discovery": False,
    }
    write_json(ROOT / "preregistration.json", prereg)
    write_json(ROOT / "preregistration-export.json", tg.store.export())
    print({"head": prereg["head"], "claims": len(claim_ids), "runtime_observations": 0})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
