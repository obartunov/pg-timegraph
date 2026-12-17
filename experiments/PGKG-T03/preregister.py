#!/usr/bin/env python3
"""Preregister PGKG-T03 before any T03 runtime observation."""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parents[1]
T01 = PROJECT / "experiments/PGKG-T01"
T02 = PROJECT / "experiments/PGKG-T02"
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
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--install", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--database", type=Path, required=True)
    args = parser.parse_args()
    if args.database.exists() or (ROOT / "preregistration.json").exists():
        raise RuntimeError("T03 preregistration already exists; refusing to overwrite")
    protocol = json.loads((ROOT / "protocol.json").read_text(encoding="utf-8"))
    install = args.install.resolve()
    source = args.source.resolve()
    postgres = install / "bin/postgres"
    extension = install / "lib/postgresql/pg_trgm.so"
    head = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
    tree = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD^{tree}"], text=True).strip()
    dirty = subprocess.check_output(["git", "-C", str(source), "status", "--porcelain=v1", "--untracked-files=no"], text=True).strip()
    if head != protocol["source"]["commit"] or tree != protocol["source"]["tree"] or dirty:
        raise ValueError("source identity differs from protocol")
    t02_build = json.loads((T02 / "preregistration.json").read_text(encoding="utf-8"))["build"]
    if sha256(postgres) != t02_build["postgres_sha256"] or sha256(extension) != t02_build["pg_trgm_sha256"]:
        raise ValueError("rebuilt binaries do not reproduce T01/T02 SHA-256")
    if sha256(ROOT / "extract_obligation.py") != sha256(T02 / "extract_obligation.py"):
        raise ValueError("transfer extractor differs from T02")

    evidence = ROOT / "evidence"
    for directory in ("protocol", "harness", "source", "build", "t01-traces", "prior", "failed-attempts"):
        (evidence / directory).mkdir(parents=True, exist_ok=True)
    for name in ("protocol.json", "preregister.py"):
        shutil.copyfile(ROOT / name, evidence / "protocol" / name)
    for name in ("collect.py", "analysis.py", "extract_obligation.py", "frida_agent_t03.js"):
        shutil.copyfile(ROOT / name, evidence / "harness" / name)
    for path in sorted((ROOT / "build").glob("*")):
        if path.is_file():
            shutil.copyfile(path, evidence / "build" / path.name)
    for path in sorted((ROOT / "failed-attempts").glob("*")):
        if path.is_file():
            shutil.copyfile(path, evidence / "failed-attempts" / path.name)
    for relative in ("src/backend/access/gin/ginget.c", "src/backend/access/gin/ginlogic.c", "src/include/access/gin_private.h", "src/backend/utils/adt/tsginidx.c", "src/include/catalog/pg_amproc.dat", "contrib/pg_trgm/trgm_gin.c", "contrib/pg_trgm/pg_trgm--1.3.sql"):
        target = evidence / "source" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / relative, target)
    shutil.copyfile(T01 / "evidence/traces/additional-cases/trace.jsonl", evidence / "t01-traces/additional-cases.jsonl")
    shutil.copyfile(T02 / "evidence/extraction/t02-context.json", evidence / "prior/t02-extraction.json")
    shutil.copyfile(T02 / "independent-verification.json", evidence / "prior/t02-independent-verification.json")
    subprocess.run(["cp", str(extension), str(evidence / "build/pg_trgm.so.bin")], check=True)

    def evidence_object(path: Path) -> dict:
        relative = path.relative_to(evidence).as_posix()
        return obj("Evidence", f"evidence:pgkg-t03:{sha256(path)}:{relative}", {
            "experiment": "PGKG-T03", "path": relative, "sha256": sha256(path), "size": path.stat().st_size,
        })

    evidence_objects = {path.relative_to(evidence).as_posix(): evidence_object(path) for path in sorted(evidence.rglob("*")) if path.is_file()}
    source_id = f"source:postgresql:{head}"
    build_id = f"build:pgkg-t03:base:{sha256(postgres)}"
    model_id = "structure:pgkg-t03:gin-context-completeness:v1"
    build = {
        "schema": "pgkg-t03-build-v1", "source_commit": head, "source_tree": tree,
        "postgres_sha256": sha256(postgres), "pg_trgm_sha256": sha256(extension),
        "observer_sha256": sha256(ROOT / "frida_agent_t03.js"),
        "offsets_sha256": sha256(ROOT / "build/offsets.json"),
        "extractor_sha256": sha256(ROOT / "extract_obligation.py"),
        "exact_t02_binary_reproduction": True,
        "configure": subprocess.check_output([str(install / "bin/pg_config"), "--configure"], text=True).strip(),
    }
    dump(evidence / "build/build.json", build)
    evidence_objects["build/build.json"] = evidence_object(evidence / "build/build.json")
    tg = TimeGraph(args.database)
    objects = list(evidence_objects.values()) + [
        obj("SourceRevision", source_id, {"repository": protocol["source"]["repository"], "commit": head, "tree": tree}),
        obj("BuildArtifact", build_id, build),
        obj("StructuralModel", model_id, {
            "status": "source-derived contexts; activation and callback semantics require runtime evidence",
            "contexts": {
                "pending": "scanPendingInsert uses boolConsistentFn after per-row entry collection",
                "main": "startScanKey and keyGetItem use triConsistentFn",
                "lossy": "keyGetItem line 1201 performs separate page-level precheck with MAYBE",
                "shims": "ginlogic translates bool/tri support availability and may enumerate MAYBE combinations",
                "composite": "scanGetItem combines independent GinScanKey streams with AND"
            },
            "limits": ["Source reachability is not activation", "pg_trgm exact entries do not activate the partial-match lossy mechanism", "tsvector lossy evidence is not attributed to pg_trgm"]
        }),
    ]
    relations = [
        rel("built_from", build_id, source_id), rel("models", model_id, build_id),
        rel("derived_from", build_id, evidence_objects["build/build.json"]["id"]),
        rel("derived_from", model_id, evidence_objects["source/src/backend/access/gin/ginget.c"]["id"]),
        rel("derived_from", model_id, evidence_objects["source/src/backend/access/gin/ginlogic.c"]["id"]),
    ]
    tg.record(objects, relations, metadata={"operation": "pgkg_t03_identity", "runtime_observations": 0})

    planned = {}
    objects, relations = [], []
    for name, workload in protocol["workloads"].items():
        activity_id = f"activity:pgkg-t03:planned:{name}"
        planned[name] = activity_id
        objects.append(obj("Excitation", activity_id, {"stage": "planned", "workload": workload, "observer_contract": protocol["observer_contract"]}))
        relations.extend([rel("uses", activity_id, model_id), rel("applies_to", activity_id, source_id)])
    tg.record(objects, relations, metadata={"operation": "pgkg_t03_planned_excitations", "runtime_observations": 0})

    prior_claim = "claim:pgkg-t02:extracted:callback-context:v1"
    prior_assessment = "assessment:pgkg-t02:extracted:callback-context:k2"
    tg.record([
        obj("ClaimVersion", prior_claim, {"statement": "Interpretation of gin_trgm_triconsistent entryRes and verdict requires caller/source context; GIN_MAYBE is not document presence.", "prediction": False, "imported_prior_knowledge": True}),
        obj("KnowledgeVersion", "knowledge:pgkg-t03:k1", {"reason": "Start from corrected T02 knowledge while leaving transfer and new contexts unassessed."}),
    ], [rel("derived_from", prior_claim, evidence_objects["prior/t02-extraction.json"]["id"])], metadata={"operation": "pgkg_t03_import_prior_knowledge"})
    tg.assess(prior_assessment, prior_claim, status="supported_in", scope={"historical_scope": "T02 only", "t03_transfer": "pending"}, evidence_ids=[evidence_objects["prior/t02-extraction.json"]["id"], evidence_objects["prior/t02-independent-verification.json"]["id"]], model={"imported_historical_assessment": True})
    tg.record([], [rel("contains", "knowledge:pgkg-t03:k1", prior_assessment)], metadata={"operation": "pgkg_t03_preserve_prior_assessment"})

    prediction_ids = {}
    objects, relations = [], []
    for name, prediction in protocol["predictions"].items():
        claim_id = f"claim:pgkg-t03:prediction:{name}:v1"
        prediction_ids[name] = claim_id
        objects.append(obj("ClaimVersion", claim_id, {
            "statement": prediction["statement"], "oracle": prediction["oracle"],
            "prediction": True, "preregistered": True, "quantifier": "exact-build-and-fixed-workload-scope",
            "t03_runtime_observations_at_registration": 0,
            "prior_material_disclosed": ["T01/T02 evidence", "fixed-source inspection", "no T03 runtime trace"],
            "known_outcome_disclosure": protocol["mode"],
        }))
        relations.extend([rel("depends_on", claim_id, model_id), rel("applies_to", claim_id, source_id), rel("derived_from", claim_id, evidence_objects["protocol/protocol.json"]["id"])])
        for activity in planned.values():
            relations.append(rel("uses", claim_id, activity))
        if name == "frozen-extractor-transfers-and-finds-wrapper-context":
            relations.append(rel("depends_on", claim_id, prior_claim))
    tg.record(objects, relations, metadata={"operation": "pgkg_t03_preregister_predictions", "runtime_observations": 0, "predictions_modified_after_observation": False})

    absent = ["obligation:pgkg-t02:callback-context:gin_trgm_triconsistent:v1", "obligation:pgkg-t02:callback-context:shimTriConsistentFn:v1"]
    for candidate in absent:
        if tg.store.get(candidate) is not None:
            raise RuntimeError(f"extraction target already registered: {candidate}")
    verification = tg.store.verify()
    result = {
        "schema": "pgkg-t03-preregistration-v1", "source": source_id, "build": {"id": build_id, **build},
        "model": model_id, "planned_workloads": planned, "predictions": prediction_ids,
        "prior_claim": prior_claim, "prior_assessment": prior_assessment, "knowledge": "knowledge:pgkg-t03:k1",
        "preextraction_candidates_absent": absent, "extractor_sha256": sha256(ROOT / "extract_obligation.py"),
        "evidence": {name: item["id"] for name, item in evidence_objects.items()},
        "protocol_sha256": sha256(ROOT / "protocol.json"), "runtime_observations_recorded": 0,
        "head": verification["head"], "commit_seq": verification["commits"], "store_summary": tg.store.summary(),
    }
    dump(ROOT / "preregistration.json", result)
    dump(PROJECT / "demo/t03-preregistration-export.json", tg.store.export())
    print(json.dumps({"head": result["head"], "commit_seq": result["commit_seq"], "predictions": prediction_ids, "runtime_observations_recorded": 0, "preextraction_candidates_absent": absent, "exact_t02_binary_reproduction": True}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
