#!/usr/bin/env python3
"""Preregister PGKG-T02 predictions and the imported T01 interpretation."""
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
    parser.add_argument("--database", type=Path, default=PROJECT / "demo/t02-timegraph.db")
    args = parser.parse_args()
    if args.database.exists() or (ROOT / "preregistration.json").exists():
        raise RuntimeError("T02 preregistration already exists; refusing to overwrite")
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
    t01_build = json.loads((T01 / "preregistration.json").read_text(encoding="utf-8"))["build"]
    if sha256(postgres) != t01_build["postgres"]["sha256"] or sha256(extension) != t01_build["pg_trgm"]["sha256"]:
        raise ValueError("rebuilt binaries do not reproduce T01 SHA-256")

    evidence = ROOT / "evidence"
    for directory in ("protocol", "harness", "source", "build", "t01-traces"):
        (evidence / directory).mkdir(parents=True, exist_ok=True)
    for name in ("protocol.json", "preregister.py", "collect.py", "extract_obligation.py", "frida_agent_t02.js"):
        shutil.copyfile(ROOT / name, evidence / ("protocol" if name in ("protocol.json", "preregister.py") else "harness") / name)
    for name in ("offsets.c", "offsets.json", "configure.log", "make.log", "install.log", "pg_trgm-install.log", "frida-install.log"):
        shutil.copyfile(ROOT / "build" / name, evidence / "build" / name)
    for relative in ("src/backend/access/gin/ginget.c", "src/include/access/gin_private.h", "contrib/pg_trgm/trgm_gin.c"):
        target = evidence / "source" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / relative, target)
    for name in ("base-sigma", "additional-cases", "turkish-db"):
        shutil.copyfile(T01 / "evidence/traces" / name / "trace.jsonl", evidence / "t01-traces" / f"{name}.jsonl")
    shutil.copyfile(T01 / "frida_agent.js", evidence / "t01-traces" / "frida_agent_t01.js")
    subprocess.run(["cp", str(extension), str(evidence / "build/pg_trgm.so.bin")], check=True)

    def evidence_object(path: Path) -> dict:
        relative = path.relative_to(evidence).as_posix()
        return obj("Evidence", f"evidence:pgkg-t02:{sha256(path)}:{relative}", {
            "experiment": "PGKG-T02", "path": relative, "sha256": sha256(path), "size": path.stat().st_size,
        })

    evidence_objects = {path.relative_to(evidence).as_posix(): evidence_object(path) for path in sorted(evidence.rglob("*")) if path.is_file()}
    source_id = f"source:postgresql:{head}"
    build_id = f"build:pgkg-t02:base:{sha256(postgres)}"
    model_id = "structure:pgkg-t02:gin-callback-contexts:v1"
    build = {
        "schema": "pgkg-t02-build-v1", "source_commit": head, "source_tree": tree,
        "postgres_sha256": sha256(postgres), "pg_trgm_sha256": sha256(extension),
        "observer_sha256": sha256(ROOT / "frida_agent_t02.js"),
        "offsets_sha256": sha256(ROOT / "build/offsets.json"),
        "exact_t01_binary_reproduction": True,
        "configure": subprocess.check_output([str(install / "bin/pg_config"), "--configure"], text=True).strip(),
    }
    dump(evidence / "build/build.json", build)
    evidence_objects["build/build.json"] = evidence_object(evidence / "build/build.json")
    tg = TimeGraph(args.database)
    objects = list(evidence_objects.values()) + [
        obj("SourceRevision", source_id, {"repository": protocol["source"]["repository"], "commit": head, "tree": tree}),
        obj("BuildArtifact", build_id, build),
        obj("StructuralModel", model_id, {
            "status": "source-derived candidate contexts; runtime classification must be observed",
            "contexts": ["startScanKey: required/additional organization, no document identity", "keyGetItem lossy precheck: page/TID context", "keyGetItem final: candidate TID context", "scanPendingInsert: separate pending-list context not exercised by fixed workload"],
            "ternary_domain": {"0": "GIN_FALSE", "1": "GIN_TRUE", "2": "GIN_MAYBE"},
            "limits": ["Static reachability is not activation", "A callback name alone does not supply phase or TID"],
        }),
    ]
    relations = [
        rel("built_from", build_id, source_id), rel("models", model_id, build_id),
        rel("derived_from", build_id, evidence_objects["build/build.json"]["id"]),
        rel("derived_from", build_id, evidence_objects["build/pg_trgm.so.bin"]["id"]),
        rel("derived_from", model_id, evidence_objects["source/src/backend/access/gin/ginget.c"]["id"]),
        rel("derived_from", model_id, evidence_objects["source/src/include/access/gin_private.h"]["id"]),
    ]
    tg.record(objects, relations, metadata={"operation": "pgkg_t02_identity", "runtime_observations": 0})

    planned = {}
    objects, relations = [], []
    for name, workload in protocol["workloads"].items():
        activity_id = f"activity:pgkg-t02:planned:{name}"
        planned[name] = activity_id
        objects.append(obj("Excitation", activity_id, {"stage": "planned", "workload": workload, "observer_contract": protocol["observer_contract"]}))
        relations.extend([rel("uses", activity_id, model_id), rel("applies_to", activity_id, source_id)])
    tg.record(objects, relations, metadata={"operation": "pgkg_t02_planned_excitations", "runtime_observations": 0})

    old_claim = "claim:pgkg-t01:interpretation:gin-per-tid-rejections:v1"
    old_assessment = "assessment:pgkg-t01:interpretation:gin-per-tid-rejections:k1"
    tg.record([
        obj("ClaimVersion", old_claim, {
            "statement": "T01 assigned the first GIN false verdict to the lost document as a per-TID rejection for sigma LIKE, sigma regex, Turkish ILIKE, nondeterministic equality and nondeterministic LIKE.",
            "prediction": False, "imported_for_revision": True,
            "projection_defect": "T01 observer converted every nonzero check byte to true and did not record caller or TID",
        }),
        obj("KnowledgeVersion", "knowledge:pgkg-t02:k1", {"reason": "Imported T01 GIN interpretation is retained as revisable history, not silently deleted."}),
    ], [rel("derived_from", old_claim, evidence_objects["t01-report-v1.md"]["id"])], metadata={"operation": "pgkg_t02_import_t01_interpretation"})
    tg.assess(old_assessment, old_claim, status="supported_in", scope={"historical_T01_bool_projection": True, "later_context_review": "pending T02"}, evidence_ids=[evidence_objects["t01-report-v1.md"]["id"], evidence_objects["t01-traces/base-sigma.jsonl"]["id"], evidence_objects["t01-traces/additional-cases.jsonl"]["id"]], model={"historical_erroneous_assessment": True, "reason": "caller and TID were unavailable; nonzero was incorrectly equated with document presence"})
    tg.record([], [rel("contains", "knowledge:pgkg-t02:k1", old_assessment)], metadata={"operation": "pgkg_t02_preserve_imported_knowledge"})

    prediction_ids = {}
    objects, relations = [], []
    for name, prediction in protocol["predictions"].items():
        claim_id = f"claim:pgkg-t02:prediction:{name}:v1"
        prediction_ids[name] = claim_id
        objects.append(obj("ClaimVersion", claim_id, {
            "statement": prediction["statement"], "oracle": prediction["oracle"],
            "prediction": True, "preregistered": True, "quantifier": "exact-build-and-workload-scope",
            "t02_runtime_observations_at_registration": 0,
            "prior_material_disclosed": ["T01 bool-only traces", "source inspection", "external GIN_MAYBE review"],
            "known_outcome_disclosure": protocol["mode"],
        }))
        relations.extend([
            rel("depends_on", claim_id, model_id), rel("applies_to", claim_id, source_id),
            rel("derived_from", claim_id, evidence_objects["protocol/protocol.json"]["id"]),
        ])
        for activity in planned.values():
            relations.append(rel("uses", claim_id, activity))
        if name == "t01-per-tid-gin-claims-require-retraction":
            relations.append(rel("depends_on", claim_id, old_claim))
    tg.record(objects, relations, metadata={"operation": "pgkg_t02_preregister_predictions", "runtime_observations": 0, "predictions_modified_after_observation": False})

    extracted_id = "obligation:pgkg-t02:callback-context:gin_trgm_triconsistent:v1"
    if tg.store.get(extracted_id) is not None:
        raise RuntimeError("extraction target is already registered")
    verification = tg.store.verify()
    result = {
        "schema": "pgkg-t02-preregistration-v1", "source": source_id, "build": {"id": build_id, **build},
        "model": model_id, "planned_workloads": planned, "predictions": prediction_ids,
        "imported_t01_claim": old_claim, "imported_t01_assessment": old_assessment,
        "knowledge": "knowledge:pgkg-t02:k1", "preextraction_candidate": extracted_id,
        "preextraction_candidate_absent": True, "evidence": {name: item["id"] for name, item in evidence_objects.items()},
        "protocol_sha256": sha256(ROOT / "protocol.json"), "runtime_observations_recorded": 0,
        "head": verification["head"], "commit_seq": verification["commits"], "store_summary": tg.store.summary(),
    }
    dump(ROOT / "preregistration.json", result)
    dump(PROJECT / "demo/t02-preregistration-export.json", tg.store.export())
    print(json.dumps({"head": result["head"], "commit_seq": result["commit_seq"], "predictions": prediction_ids, "runtime_observations_recorded": 0, "preextraction_candidate_absent": True, "exact_t01_binary_reproduction": True}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
