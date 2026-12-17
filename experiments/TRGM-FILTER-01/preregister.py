#!/usr/bin/env python3
"""Preregister TRGM-FILTER-01 before any FILTER runtime observation."""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parents[1]
T02 = PROJECT / "experiments/PGKG-T02"
T03 = PROJECT / "experiments/PGKG-T03"
sys.path.insert(0, str(PROJECT))
from timegraph.core import TimeGraph, obj, rel  # noqa: E402


def sha256(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def dump(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline-install", type=Path, required=True)
    parser.add_argument("--patched-install", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--database", type=Path, required=True)
    args = parser.parse_args()
    if args.database.exists() or (ROOT / "preregistration.json").exists():
        raise RuntimeError("FILTER preregistration already exists; refusing to overwrite")
    protocol = json.loads((ROOT / "protocol.json").read_text(encoding="utf-8"))
    baseline = args.baseline_install.resolve()
    patched = args.patched_install.resolve()
    source = args.source.resolve()
    head = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
    tree = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD^{tree}"], text=True).strip()
    if head != protocol["source"]["commit"] or tree != protocol["source"]["tree"]:
        raise ValueError("source identity differs from protocol")
    changed = subprocess.check_output(["git", "-C", str(source), "status", "--porcelain=v1", "--untracked-files=no"], text=True).splitlines()
    expected_changed = {" M contrib/pg_trgm/trgm.h", " M contrib/pg_trgm/trgm_gin.c", " M contrib/pg_trgm/trgm_gist.c", " M contrib/pg_trgm/trgm_op.c"}
    if set(changed) != expected_changed:
        raise ValueError(f"unexpected patched source scope: {changed}")
    diff = subprocess.check_output(["git", "-C", str(source), "diff", "--", "contrib/pg_trgm/trgm.h", "contrib/pg_trgm/trgm_op.c", "contrib/pg_trgm/trgm_gin.c", "contrib/pg_trgm/trgm_gist.c"])
    if hashlib.sha256(diff).hexdigest() != sha256(ROOT / "trgm-filter-01.patch"):
        raise ValueError("working diff differs from frozen patch")

    baseline_postgres = baseline / "bin/postgres"
    patched_postgres = patched / "bin/postgres"
    baseline_extension = baseline / "lib/postgresql/pg_trgm.so"
    patched_extension = patched / "lib/postgresql/pg_trgm.so"
    t02_build = json.loads((T02 / "preregistration.json").read_text(encoding="utf-8"))["build"]
    if sha256(baseline_postgres) != t02_build["postgres_sha256"] or sha256(baseline_extension) != t02_build["pg_trgm_sha256"]:
        raise ValueError("baseline binaries do not reproduce T01/T02")
    if sha256(patched_postgres) != sha256(baseline_postgres):
        raise ValueError("patched postgres executable differs from baseline")
    if sha256(patched_extension) == sha256(baseline_extension):
        raise ValueError("patched extension is not different")

    evidence = ROOT / "evidence"
    for directory in ("protocol", "harness", "source", "build", "prior", "failed-attempts"):
        (evidence / directory).mkdir(parents=True, exist_ok=True)
    for name in ("protocol.json", "preregister.py", "proof-certificate.md"):
        shutil.copyfile(ROOT / name, evidence / "protocol" / name)
    for name in ("collect.py", "analysis.py", "frida_agent_filter.js", "trgm-filter-01.patch"):
        shutil.copyfile(ROOT / name, evidence / "harness" / name)
    for path in sorted((ROOT / "build").glob("*")):
        if path.is_file():
            shutil.copyfile(path, evidence / "build" / path.name)
    for path in sorted((ROOT / "failed-attempts").rglob("*")):
        if path.is_file():
            target = evidence / "failed-attempts" / path.relative_to(ROOT / "failed-attempts")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
    for relative in ("contrib/pg_trgm/trgm.h", "contrib/pg_trgm/trgm_op.c", "contrib/pg_trgm/trgm_gin.c", "contrib/pg_trgm/trgm_gist.c", "src/backend/access/gin/ginget.c", "src/backend/access/gin/ginlogic.c"):
        target = evidence / "source" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / relative, target)
    shutil.copyfile(T03 / "independent-verification.json", evidence / "prior/t03-independent-verification.json")
    shutil.copyfile(T03 / "evaluation.json", evidence / "prior/t03-evaluation.json")
    shutil.copyfile(baseline_extension, evidence / "build/pg_trgm-baseline.so.bin")
    shutil.copyfile(patched_extension, evidence / "build/pg_trgm-patched.so.bin")

    def evidence_object(path: Path) -> dict:
        relative = path.relative_to(evidence).as_posix()
        return obj("Evidence", f"evidence:trgm-filter-01:{sha256(path)}:{relative}", {
            "experiment": "TRGM-FILTER-01", "path": relative, "sha256": sha256(path), "size": path.stat().st_size,
        })

    evidence_objects = {path.relative_to(evidence).as_posix(): evidence_object(path) for path in sorted(evidence.rglob("*")) if path.is_file()}
    build = {
        "schema": "trgm-filter-01-build-v1",
        "source_commit": head,
        "source_tree": tree,
        "baseline_postgres_sha256": sha256(baseline_postgres),
        "patched_postgres_sha256": sha256(patched_postgres),
        "baseline_pg_trgm_sha256": sha256(baseline_extension),
        "patched_pg_trgm_sha256": sha256(patched_extension),
        "exact_t02_baseline_reproduction": True,
        "postgres_executable_unchanged": True,
        "configure_baseline": subprocess.check_output([str(baseline / "bin/pg_config"), "--configure"], text=True).strip(),
        "configure_patched": subprocess.check_output([str(patched / "bin/pg_config"), "--configure"], text=True).strip(),
    }
    dump(evidence / "build/build.json", build)
    evidence_objects["build/build.json"] = evidence_object(evidence / "build/build.json")

    source_id = f"source:postgresql:{head}"
    baseline_build_id = f"build:trgm-filter-01:baseline:{build['baseline_pg_trgm_sha256']}"
    patched_build_id = f"build:trgm-filter-01:patched:{build['patched_pg_trgm_sha256']}"
    model_id = "structure:trgm-filter-01:conservative-filter:v1"
    certificate_id = "certificate:trgm-filter-01:no-false-negative:v1"
    change_id = "changeset:trgm-filter-01:query-only-relaxation:v1"
    activity_id = "activity:trgm-filter-01:planned:old-index-matrix"
    objects = list(evidence_objects.values()) + [
        obj("SourceRevision", source_id, {"repository": protocol["source"]["repository"], "commit": head, "tree": tree}),
        obj("BuildArtifact", baseline_build_id, {"role": "baseline index builder and control", **build}),
        obj("BuildArtifact", patched_build_id, {"role": "query-only patched extension", **build}),
        obj("StructuralModel", model_id, {
            "covered_strategies": ["LIKE", "ILIKE", "regex", "regex-icase", "equality"],
            "fallback": "GIN nentries=0/searchMode=ALL; GiST true/recheck=true",
            "safe_ascii": "case-sensitive LIKE retains only individually necessary lowercase-ASCII/digit trigrams",
            "pending_path": "boolean conjunction weakened by key deletion; zero keys use explicit ALL mode",
            "out_of_scope": protocol["out_of_scope"],
            "automatic_open_world_discovery": False,
        }),
        obj("ProofCertificate", certificate_id, {
            "theorem": "P(s,q,c)=TRUE implies the relaxed filter admits the row to heap recheck",
            "artifact": "protocol/proof-certificate.md",
            "sha256": sha256(ROOT / "proof-certificate.md"),
            "scope": "explicit source-level assumptions and restricted filter algebra; not universal Unicode correctness",
        }),
        obj("ChangeSet", change_id, {
            "patch_sha256": sha256(ROOT / "trgm-filter-01.patch"),
            "query_only": True, "stored_transform_changed": False, "index_format_changed": False,
            "planned": True, "community_submission": False,
        }),
        obj("Excitation", activity_id, {
            "stage": "planned", "workload": "baseline/base/fallback/safe_ascii on baseline-built GIN and GiST indexes",
            "observer_contract": protocol["measurement_contract"], "runtime_observations": 0,
        }),
    ]
    relations = [
        rel("built_from", baseline_build_id, source_id), rel("built_from", patched_build_id, source_id),
        rel("models", model_id, patched_build_id), rel("derived_from", model_id, evidence_objects["protocol/proof-certificate.md"]["id"]),
        rel("derived_from", certificate_id, evidence_objects["protocol/proof-certificate.md"]["id"]),
        rel("derived_from", change_id, evidence_objects["harness/trgm-filter-01.patch"]["id"]),
        rel("applies_to", change_id, source_id), rel("affects", change_id, model_id),
        rel("uses", activity_id, model_id), rel("uses", activity_id, certificate_id),
        rel("applies_to", activity_id, source_id),
    ]
    tg = TimeGraph(args.database)
    tg.record(objects, relations, metadata={"operation": "trgm_filter_01_identity_and_proof", "runtime_observations": 0})

    prior_claim = "claim:pgkg-t03:transfer:callback-context:v1"
    prior_assessment = "assessment:trgm-filter-01:imported-t03-callback-context:k1"
    tg.record([
        obj("ClaimVersion", prior_claim, {"statement": "GIN callback interpretation requires caller/source context; MAYBE is not document presence and candidate absence can precede callbacks.", "prediction": False, "imported_prior_knowledge": True}),
        obj("KnowledgeVersion", "knowledge:trgm-filter-01:k1", {"reason": "Preregistered FILTER knowledge starts with corrected T03 callback semantics and an explicit filter certificate."}),
    ], [rel("derived_from", prior_claim, evidence_objects["prior/t03-evaluation.json"]["id"])], metadata={"operation": "trgm_filter_01_import_prior"})
    tg.assess(prior_assessment, prior_claim, status="supported_in", scope={"historical_scope": "T03 only", "filter_runtime": "pending"}, evidence_ids=[evidence_objects["prior/t03-independent-verification.json"]["id"]], model={"imported_historical_assessment": True})
    tg.record([], [rel("contains", "knowledge:trgm-filter-01:k1", prior_assessment)], metadata={"operation": "trgm_filter_01_preserve_prior"})

    prediction_ids = {}
    objects, relations = [], []
    for name, prediction in protocol["predictions"].items():
        claim_id = f"claim:trgm-filter-01:prediction:{name}:v1"
        prediction_ids[name] = claim_id
        objects.append(obj("ClaimVersion", claim_id, {
            "statement": prediction["statement"], "oracle": prediction["oracle"],
            "prediction": True, "preregistered": True,
            "quantifier": "exact-build-fixed-old-index-workload-scope",
            "filter_runtime_observations_at_registration": 0,
            "known_outcome_disclosure": protocol["known_outcome_disclosure"],
            "automatic_open_world_discovery": False,
        }))
        relations.extend([
            rel("depends_on", claim_id, model_id), rel("depends_on", claim_id, certificate_id),
            rel("applies_to", claim_id, source_id), rel("uses", claim_id, activity_id),
            rel("derived_from", claim_id, evidence_objects["protocol/protocol.json"]["id"]),
        ])
    tg.record(objects, relations, metadata={"operation": "trgm_filter_01_preregister_predictions", "runtime_observations": 0, "predictions_modified_after_observation": False})
    verification = tg.store.verify()
    result = {
        "schema": "trgm-filter-01-preregistration-v1",
        "source": source_id, "baseline_build": baseline_build_id, "patched_build": patched_build_id,
        "build": build, "model": model_id, "certificate": certificate_id, "changeset": change_id,
        "planned_workloads": {"old-index-matrix": activity_id}, "predictions": prediction_ids,
        "knowledge": "knowledge:trgm-filter-01:k1", "prior_assessment": prior_assessment,
        "evidence": {name: item["id"] for name, item in evidence_objects.items()},
        "protocol_sha256": sha256(ROOT / "protocol.json"),
        "proof_sha256": sha256(ROOT / "proof-certificate.md"),
        "patch_sha256": sha256(ROOT / "trgm-filter-01.patch"),
        "observer_sha256": sha256(ROOT / "frida_agent_filter.js"),
        "collector_sha256": sha256(ROOT / "collect.py"),
        "evaluator_sha256": sha256(ROOT / "analysis.py"),
        "runtime_observations_recorded": 0,
        "head": verification["head"], "commit_seq": verification["commits"], "store_summary": tg.store.summary(),
    }
    dump(ROOT / "preregistration.json", result)
    dump(PROJECT / "demo/filter-preregistration-export.json", tg.store.export())
    print(json.dumps({"head": result["head"], "commit_seq": result["commit_seq"], "predictions": prediction_ids, "runtime_observations_recorded": 0, "exact_t02_baseline_reproduction": True}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
