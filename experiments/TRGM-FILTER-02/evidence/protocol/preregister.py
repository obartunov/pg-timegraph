#!/usr/bin/env python3
"""Preregister TRGM-FILTER-02 on the sealed FILTER-01 graph before runtime."""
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
FILTER01 = PROJECT / "experiments/TRGM-FILTER-01"
sys.path.insert(0, str(PROJECT))
from timegraph.core import TimeGraph, obj, rel  # noqa: E402


def sha256(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def dump(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline-install", type=Path, required=True)
    parser.add_argument("--v1-install", type=Path, required=True)
    parser.add_argument("--v2-install", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--database", type=Path, required=True)
    args = parser.parse_args()
    if (ROOT / "preregistration.json").exists():
        raise RuntimeError("FILTER-02 preregistration already exists; refusing to overwrite")
    if not args.database.is_file():
        raise RuntimeError("FILTER-02 requires the sealed FILTER-01 graph")
    protocol = load(ROOT / "protocol.json")
    prior_final = load(FILTER01 / "finalization.json")
    tg = TimeGraph(args.database)
    prior_verification = tg.store.verify()
    if prior_verification["head"] != prior_final["head"]:
        raise RuntimeError("seeded graph is not the finalized FILTER-01 graph")
    if any(item["payload"].get("experiment") == "TRGM-FILTER-02" for item in tg.store.objects("Observation")):
        raise RuntimeError("FILTER-02 runtime observations already exist")

    baseline = args.baseline_install.resolve()
    v1 = args.v1_install.resolve()
    v2 = args.v2_install.resolve()
    source = args.source.resolve()
    head = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
    tree = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD^{tree}"], text=True).strip()
    if head != protocol["source"]["commit"] or tree != protocol["source"]["tree"]:
        raise ValueError("source identity differs from protocol")
    changed = subprocess.check_output(["git", "-C", str(source), "status", "--porcelain=v1", "--untracked-files=no"], text=True).splitlines()
    expected_changed = {" M contrib/pg_trgm/trgm.h", " M contrib/pg_trgm/trgm_gin.c", " M contrib/pg_trgm/trgm_gist.c", " M contrib/pg_trgm/trgm_op.c"}
    if set(changed) != expected_changed:
        raise ValueError(f"unexpected patched source scope: {changed}")
    paths = ("contrib/pg_trgm/trgm.h", "contrib/pg_trgm/trgm_op.c", "contrib/pg_trgm/trgm_gin.c", "contrib/pg_trgm/trgm_gist.c")
    diff = subprocess.check_output(["git", "-C", str(source), "diff", "--", *paths])
    if hashlib.sha256(diff).hexdigest() != sha256(ROOT / "trgm-filter-02.patch"):
        raise ValueError("working diff differs from frozen v2 patch")

    binaries = {
        "baseline_postgres": baseline / "bin/postgres",
        "v1_postgres": v1 / "bin/postgres",
        "v2_postgres": v2 / "bin/postgres",
        "baseline_pg_trgm": baseline / "lib/postgresql/pg_trgm.so",
        "v1_pg_trgm": v1 / "lib/postgresql/pg_trgm.so",
        "v2_pg_trgm": v2 / "lib/postgresql/pg_trgm.so",
    }
    hashes = {name: sha256(path) for name, path in binaries.items()}
    prior_build = load(FILTER01 / "preregistration.json")["build"]
    if hashes["baseline_postgres"] != prior_build["baseline_postgres_sha256"] or hashes["baseline_pg_trgm"] != prior_build["baseline_pg_trgm_sha256"]:
        raise ValueError("baseline binaries do not reproduce FILTER-01")
    if hashes["v1_pg_trgm"] != prior_build["patched_pg_trgm_sha256"]:
        raise ValueError("v1 extension does not reproduce FILTER-01")
    if len({hashes["baseline_postgres"], hashes["v1_postgres"], hashes["v2_postgres"]}) != 1:
        raise ValueError("postgres executable differs across loaded-image installs")
    if len({hashes["baseline_pg_trgm"], hashes["v1_pg_trgm"], hashes["v2_pg_trgm"]}) != 3:
        raise ValueError("baseline, v1 and v2 extension images must be distinct")

    evidence = ROOT / "evidence"
    for directory in ("protocol", "harness", "source", "build", "prior"):
        (evidence / directory).mkdir(parents=True, exist_ok=True)
    for name in ("protocol.json", "preregister.py", "proof-certificate-v2.md"):
        shutil.copyfile(ROOT / name, evidence / "protocol" / name)
    for name in ("collect.py", "analysis.py", "frida_agent_filter.js", "trgm-filter-02.patch"):
        shutil.copyfile(ROOT / name, evidence / "harness" / name)
    shutil.copyfile(FILTER01 / "trgm-filter-01.patch", evidence / "harness/trgm-filter-01.patch")
    for path in sorted((ROOT / "build").glob("*")):
        if path.is_file():
            shutil.copyfile(path, evidence / "build" / path.name)
    for relative in (*paths, "src/backend/access/gin/ginget.c", "src/backend/access/gin/ginlogic.c"):
        target = evidence / "source" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / relative, target)
    for name in ("proof-certificate.md", "preregistration.json", "evaluation.json", "finalization.json", "independent-verification.json"):
        shutil.copyfile(FILTER01 / name, evidence / "prior" / f"filter01-{name}")
    for name, path in (("baseline", binaries["baseline_pg_trgm"]), ("v1", binaries["v1_pg_trgm"]), ("v2", binaries["v2_pg_trgm"])):
        shutil.copyfile(path, evidence / f"build/pg_trgm-{name}.so.bin")

    def evidence_object(path: Path) -> dict:
        relative = path.relative_to(evidence).as_posix()
        return obj("Evidence", f"evidence:trgm-filter-02:{sha256(path)}:{relative}", {
            "experiment": "TRGM-FILTER-02", "path": relative, "sha256": sha256(path), "size": path.stat().st_size,
        })

    evidence_objects = {path.relative_to(evidence).as_posix(): evidence_object(path) for path in sorted(evidence.rglob("*")) if path.is_file()}
    build = {
        "schema": "trgm-filter-02-build-v1",
        "source_commit": head,
        "source_tree": tree,
        "baseline_postgres_sha256": hashes["baseline_postgres"],
        "v1_postgres_sha256": hashes["v1_postgres"],
        "v2_postgres_sha256": hashes["v2_postgres"],
        "baseline_pg_trgm_sha256": hashes["baseline_pg_trgm"],
        "v1_pg_trgm_sha256": hashes["v1_pg_trgm"],
        "v2_pg_trgm_sha256": hashes["v2_pg_trgm"],
        "postgres_executable_unchanged": True,
        "exact_filter01_baseline_reproduction": True,
        "exact_filter01_v1_reproduction": True,
        "observer_sha256": sha256(ROOT / "frida_agent_filter.js"),
        "configure_baseline": subprocess.check_output([str(baseline / "bin/pg_config"), "--configure"], text=True).strip(),
        "configure_v1": subprocess.check_output([str(v1 / "bin/pg_config"), "--configure"], text=True).strip(),
        "configure_v2": subprocess.check_output([str(v2 / "bin/pg_config"), "--configure"], text=True).strip(),
    }
    dump(evidence / "build/build.json", build)
    evidence_objects["build/build.json"] = evidence_object(evidence / "build/build.json")

    source_id = f"source:postgresql:{head}"
    baseline_build_id = f"build:trgm-filter-02:baseline:{build['baseline_pg_trgm_sha256']}"
    v1_build_id = f"build:trgm-filter-02:v1:{build['v1_pg_trgm_sha256']}"
    v2_build_id = f"build:trgm-filter-02:v2:{build['v2_pg_trgm_sha256']}"
    model_id = "structure:trgm-filter-02:collation-guarded-filter:v2"
    certificate_id = "certificate:trgm-filter-02:narrowed-deterministic-like:v2"
    change_id = "changeset:trgm-filter-02:collation-guard-and-cache-key:v2"
    activity_id = "activity:trgm-filter-02:planned:collation-guard-old-index"
    index_requirement_id = "index-requirement:trgm-filter-02:four-baseline-built-old-indexes:v1"
    objects = list(evidence_objects.values()) + [
        obj("BuildArtifact", baseline_build_id, {"role": "baseline index builder and uninstrumented SQL control", **build}),
        obj("BuildArtifact", v1_build_id, {"role": "FILTER-01 image retained for falsification", **build}),
        obj("BuildArtifact", v2_build_id, {"role": "FILTER-02 collation-guarded image", **build}),
        obj("StructuralModel", model_id, {
            "selective_scope": "UTF8, deterministic collation, case-sensitive LIKE, certified lowercase ASCII/digit keys",
            "unknown_or_nondeterministic_context": "full fallback",
            "gist_cache_key": ["strategy", "filter_mode", "collation", "query"],
            "stored_transform_changed": False,
            "index_format_changed": False,
            "similarity_knn_changed": False,
            "automatic_open_world_discovery": False,
        }),
        obj("ProofCertificate", certificate_id, {
            "theorem": "Under the narrowed deterministic UTF8 LIKE assumptions, every retained key is necessary and key deletion is conservative",
            "artifact": "protocol/proof-certificate-v2.md",
            "sha256": sha256(ROOT / "proof-certificate-v2.md"),
            "scope": "explicit source-level assumptions; no universal Unicode or arbitrary-collation claim",
            "refutes_general_filter01_certificate": True,
        }),
        obj("ChangeSet", change_id, {
            "patch_sha256": sha256(ROOT / "trgm-filter-02.patch"),
            "parent_patch_sha256": sha256(FILTER01 / "trgm-filter-01.patch"),
            "query_only": True, "stored_transform_changed": False, "index_format_changed": False,
            "planned": True, "community_submission": False,
        }),
        obj("IndexStateRequirement", index_requirement_id, {
            "indexes": ["main GIN", "main GiST", "nondeterministic GIN", "nondeterministic GiST"],
            "built_by": baseline_build_id, "reindex_allowed": False, "post_build_insert_allowed": False,
            "state_observed": False,
        }),
        obj("Excitation", activity_id, {
            "stage": "planned", "workload": "baseline plus v1/v2 base/fallback/safe_ascii on four baseline-built indexes",
            "observer_contract": protocol["measurement_contract"], "runtime_observations": 0,
            "bounded_trace": True, "whole_system_tracing": False,
        }),
    ]
    relations = [
        rel("built_from", baseline_build_id, source_id), rel("built_from", v1_build_id, source_id), rel("built_from", v2_build_id, source_id),
        rel("models", model_id, v2_build_id), rel("derived_from", model_id, evidence_objects["protocol/proof-certificate-v2.md"]["id"]),
        rel("derived_from", certificate_id, evidence_objects["protocol/proof-certificate-v2.md"]["id"]),
        rel("derived_from", change_id, evidence_objects["harness/trgm-filter-02.patch"]["id"]),
        rel("applies_to", change_id, source_id), rel("affects", change_id, model_id),
        rel("uses", activity_id, model_id), rel("uses", activity_id, certificate_id),
        rel("uses", activity_id, index_requirement_id), rel("applies_to", activity_id, source_id),
        rel("derived_from", model_id, prior_final["certificate_assessment"]),
        rel("derived_from", certificate_id, prior_final["certificate_assessment"]),
    ]
    tg.record(objects, relations, metadata={"operation": "trgm_filter_02_identity_proof_and_old_index_requirement", "runtime_observations": 0})

    prediction_ids = {}
    objects, relations = [], []
    for name, prediction in protocol["predictions"].items():
        claim_id = f"claim:trgm-filter-02:prediction:{name}:v1"
        prediction_ids[name] = claim_id
        objects.append(obj("ClaimVersion", claim_id, {
            "statement": prediction["statement"], "oracle": prediction["oracle"],
            "prediction": True, "preregistered": True, "atomic_evaluation": True,
            "quantifier": "exact-loaded-images-fixed-old-index-workload-scope",
            "filter_runtime_observations_at_registration": 0,
            "known_outcome_disclosure": protocol["known_outcome_disclosure"],
            "automatic_open_world_discovery": False,
        }))
        relations.extend([
            rel("depends_on", claim_id, model_id), rel("depends_on", claim_id, certificate_id),
            rel("depends_on", claim_id, index_requirement_id),
            rel("applies_to", claim_id, source_id), rel("uses", claim_id, activity_id),
            rel("derived_from", claim_id, evidence_objects["protocol/protocol.json"]["id"]),
        ])
        if name == "v1-nondet-like-ligature-is-lost-before-recheck":
            relations.extend([
                rel("depends_on", claim_id, v1_build_id),
                rel("depends_on", claim_id, "structure:trgm-filter-01:conservative-filter:v1"),
                rel("derived_from", claim_id, prior_final["certificate_assessment"]),
            ])
        else:
            relations.append(rel("depends_on", claim_id, v2_build_id))
    tg.record(objects, relations, metadata={"operation": "trgm_filter_02_preregister_atomic_predictions", "runtime_observations": 0, "predictions_modified_after_observation": False})
    verification = tg.store.verify()
    result = {
        "schema": "trgm-filter-02-preregistration-v1",
        "source": source_id, "baseline_build": baseline_build_id, "v1_build": v1_build_id, "v2_build": v2_build_id,
        "build": build, "model": model_id, "certificate": certificate_id, "changeset": change_id,
        "index_requirement": index_requirement_id, "planned_workloads": {"collation-guard": activity_id},
        "predictions": prediction_ids,
        "previous_knowledge": prior_final["knowledge"], "knowledge": "knowledge:trgm-filter-02:k3",
        "previous_certificate_claim": prior_final["certificate_claim"],
        "previous_certificate_assessment": prior_final["certificate_assessment"],
        "evidence": {name: item["id"] for name, item in evidence_objects.items()},
        "protocol_sha256": sha256(ROOT / "protocol.json"),
        "proof_sha256": sha256(ROOT / "proof-certificate-v2.md"),
        "patch_v1_sha256": sha256(FILTER01 / "trgm-filter-01.patch"),
        "patch_v2_sha256": sha256(ROOT / "trgm-filter-02.patch"),
        "observer_sha256": sha256(ROOT / "frida_agent_filter.js"),
        "collector_sha256": sha256(ROOT / "collect.py"),
        "evaluator_sha256": sha256(ROOT / "analysis.py"),
        "seeded_filter01_head": prior_verification["head"],
        "runtime_observations_recorded": 0,
        "head": verification["head"], "commit_seq": verification["commits"], "store_summary": tg.store.summary(),
    }
    dump(ROOT / "preregistration.json", result)
    dump(ROOT / "preregistration-export.json", tg.store.export())
    print(json.dumps({"head": result["head"], "commit_seq": result["commit_seq"], "predictions": prediction_ids, "runtime_observations_recorded": 0, "seeded_filter01_head": result["seeded_filter01_head"]}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
