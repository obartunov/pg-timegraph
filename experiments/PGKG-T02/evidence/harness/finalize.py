#!/usr/bin/env python3
"""Import T02 evidence, retract T01 per-TID GIN claims and register extraction."""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parents[1]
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
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", type=Path, default=ROOT / "t02-timegraph.db")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    prereg = load(ROOT / "preregistration.json")
    evaluation = load(ROOT / "evaluation.json")
    if not evaluation["valid"]:
        raise RuntimeError("refusing to finalize a failed evaluation")
    tg = TimeGraph(args.database)
    if not args.resume and tg.store.verify()["head"] != prereg["head"]:
        raise RuntimeError("graph changed between preregistration and finalization")
    if args.resume and tg.store.get(prereg["model"]) is None:
        raise RuntimeError("resume graph lacks preregistered model")
    if tg.store.get("knowledge:pgkg-t02:k2") is not None:
        raise RuntimeError("final knowledge version already exists")

    (ROOT / "evidence/failed-attempts").mkdir(parents=True, exist_ok=True)
    for name in ("collect.py", "frida_agent_t02.js", "extract_obligation.py", "analysis.py", "finalize.py"):
        shutil.copyfile(ROOT / name, ROOT / "evidence/harness" / name)
    shutil.copyfile(ROOT / "evaluation.json", ROOT / "evidence/analysis/evaluation.json")
    shutil.copyfile(ROOT / "workload-analysis.json", ROOT / "evidence/analysis/workload-analysis.json")
    shutil.copyfile(ROOT / "failed-attempts/manifest.json", ROOT / "evidence/failed-attempts/manifest.json")
    for path in (ROOT / "failed-attempts").rglob("*"):
        if path.is_file() and path.name != "manifest.json":
            target = ROOT / "evidence/failed-attempts" / path.relative_to(ROOT / "failed-attempts")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)

    evidence_root = ROOT / "evidence"
    def evidence_object(path: Path) -> dict:
        relative = path.relative_to(evidence_root).as_posix()
        return obj("Evidence", f"evidence:pgkg-t02:{sha256(path)}:{relative}", {
            "experiment": "PGKG-T02", "path": relative, "sha256": sha256(path), "size": path.stat().st_size,
        })
    evidence = {path.relative_to(evidence_root).as_posix(): evidence_object(path) for path in sorted(evidence_root.rglob("*")) if path.is_file()}

    objects = list(evidence.values())
    relations = []
    run_observation = "observation:pgkg-t02:base-gin-context"
    run_activity = "activity:pgkg-t02:actual:base-gin-context"
    objects.extend([
        obj("Excitation", run_activity, {"kind": "fresh-cluster SQL plus lossless callsite/TID-bearing GIN observer", "workloads": list(evaluation["workloads"])}),
        obj("Observation", run_observation, {
            "projection": "raw GinTernaryValue, directTriConsistentFn callsite, phase, ctid and required/additional entries",
            "valid": True, "results": load(ROOT / "evidence/runs/base-gin-context/results.json"),
            "workload_analysis": evaluation["workloads"],
            "limitations": ["Fresh non-lossy main-index scans only", "No pending-list or whole-system generalization"],
        }),
    ])
    relations.extend([
        rel("generated_by", run_observation, run_activity),
        rel("uses", run_activity, prereg["model"]),
        rel("derived_from", run_observation, evidence["runs/base-gin-context/run.json"]["id"]),
        rel("derived_from", run_observation, evidence["runs/base-gin-context/results.json"]["id"]),
        rel("derived_from", run_observation, evidence["runs/base-gin-context/trace.enriched.jsonl"]["id"]),
    ])
    tg.record(objects, relations, metadata={"operation": "pgkg_t02_import_evidence_and_runtime"})
    tg.derive_state_estimate("state-estimate:pgkg-t02:base-gin-context", [run_observation], {"valid_workloads": len(evaluation["workloads"]), "all_frozen_oracles_passed": evaluation["valid"]}, consistency="local", coverage={"whole_system": False, "pending_list": False, "lossy_pages": False})

    extraction_observation = "observation:pgkg-t02:guided-extraction"
    tg.record([
        obj("Excitation", "activity:pgkg-t02:guided-extraction", {"kind": "frozen callback-context-contrast-v1 on T01 and T02 traces", "automatic_open_world_discovery": False}),
        obj("Observation", extraction_observation, {
            "projection": "extractor input/output contrast",
            "t01_additional": load(ROOT / "evidence/extraction/t01-additional.json"),
            "t01_sigma": load(ROOT / "evidence/extraction/t01-sigma.json"),
            "t02": load(ROOT / "evidence/extraction/t02-context.json"),
        }),
    ], [
        rel("generated_by", extraction_observation, "activity:pgkg-t02:guided-extraction"),
        rel("derived_from", extraction_observation, evidence["extraction/t01-additional.json"]["id"]),
        rel("derived_from", extraction_observation, evidence["extraction/t01-sigma.json"]["id"]),
        rel("derived_from", extraction_observation, evidence["extraction/t02-context.json"]["id"]),
    ], metadata={"operation": "pgkg_t02_extraction_observation"})

    assessments = {}
    for name, claim_id in prereg["predictions"].items():
        result = evaluation["predictions"][name]
        assessment_id = f"assessment:pgkg-t02:{name}:k2"
        support = [extraction_observation] if name in ("t01-bool-traces-cannot-support-new-ternary-extraction", "t02-contrast-extracts-unregistered-obligation") else [run_observation]
        tg.assess(assessment_id, claim_id, status=result["status"], scope={"exact_build": prereg["build"]["postgres_sha256"], "workloads": list(evaluation["workloads"]), "universal_runtime_proof": False}, evidence_ids=support, model={"frozen_oracle_result": result, "prediction_modified_after_observation": False})
        assessments[name] = assessment_id

    old_retraction = "assessment:pgkg-t01:interpretation:gin-per-tid-rejections:k2"
    tg.assess(old_retraction, prereg["imported_t01_claim"], status="refuted_in", scope={"workloads": list(evaluation["workloads"]), "statement_refuted": "per-TID GIN callback attribution, not SQL loss"}, evidence_ids=[run_observation], model={"reason": "first false verdict is startScanKey with GIN_MAYBE and tid=null; lost IDs have no candidate-phase callback"})

    extracted = load(ROOT / "evidence/extraction/t02-context.json")["candidates"][0]
    candidate_id = extracted["id"]
    if candidate_id != prereg["preextraction_candidate"] or tg.store.get(candidate_id) is not None:
        raise RuntimeError("extraction boundary violated")
    extracted_claim = "claim:pgkg-t02:extracted:callback-context:v1"
    extracted_assessment = "assessment:pgkg-t02:extracted:callback-context:k2"
    tg.record([
        obj("ObligationCandidate", candidate_id, extracted),
        obj("ClaimVersion", extracted_claim, {
            "statement": extracted["statement"], "prediction": False,
            "registered_by": "frozen callback-context-contrast-v1 after external human semantic seed",
            "automatic_open_world_discovery": False,
        }),
    ], [
        rel("derived_from", candidate_id, evidence["extraction/t02-context.json"]["id"]),
        rel("derived_from", candidate_id, evidence["runs/base-gin-context/trace.enriched.jsonl"]["id"]),
        rel("depends_on", candidate_id, prereg["model"]),
        rel("derived_from", extracted_claim, candidate_id),
    ], metadata={"operation": "pgkg_t02_register_previously_unregistered_obligation", "guided": True})
    tg.assess(extracted_assessment, extracted_claim, status="supported_in", scope={"functions": ["gin_trgm_triconsistent"], "observed_contexts": ["startScanKey", "keyGetItem exact candidate"], "open_world": False}, evidence_ids=[extraction_observation, run_observation], model={"extractor": "callback-context-contrast-v1", "semantic_seed": "external human review", "t01_counterfactual": "insufficient_evidence"})

    knowledge = "knowledge:pgkg-t02:k2"
    tg.new_knowledge_version(knowledge, [old_retraction, *assessments.values(), extracted_assessment], previous_id=prereg["knowledge"], reason="T02 refutes T01 per-TID GIN attribution with raw ternary/caller/TID evidence; SQL losses remain; guided extraction adds callback-context obligation.")
    verification = tg.store.verify()
    report = {
        "schema": "pgkg-t02-finalization-v1", "evaluation_valid": evaluation["valid"],
        "observation": run_observation, "extraction_observation": extraction_observation,
        "assessments": assessments, "old_t01_assessment_refuted": old_retraction,
        "extracted_obligation": candidate_id, "extracted_claim": extracted_claim,
        "knowledge": knowledge, "previous_knowledge": prereg["knowledge"],
        "failed_attempts": len(load(ROOT / "failed-attempts/manifest.json")["attempts"]),
        "head": verification["head"], "store_summary": tg.store.summary(),
        "automatic_open_world_discovery": False,
    }
    dump(ROOT / "finalization.json", report)
    dump(ROOT / "t02-timegraph.json", tg.store.export())
    print(json.dumps({"head": report["head"], "objects": report["store_summary"]["objects"], "relations": report["store_summary"]["relations"], "assessments": len(assessments) + 2, "old_t01_interpretation": "refuted_in", "extracted_obligation": candidate_id}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
