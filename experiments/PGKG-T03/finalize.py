#!/usr/bin/env python3
"""Finalize PGKG-T03 with valid evidence, preserved failures and knowledge transfer."""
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

KNOWN = "obligation:pgkg-t02:callback-context:gin_trgm_triconsistent:v1"
WRAPPER = "obligation:pgkg-t02:callback-context:shimTriConsistentFn:v1"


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
    parser.add_argument("--database", type=Path, required=True)
    args = parser.parse_args()
    prereg = load(ROOT / "preregistration.json")
    evaluation = load(ROOT / "evaluation.json")
    if not evaluation["valid"] or not evaluation["all_predictions_supported"] or evaluation["extractor_modified_after_observation"]:
        raise RuntimeError("refusing to finalize failed or modified evaluation")
    tg = TimeGraph(args.database)
    if tg.store.verify()["head"] != prereg["head"]:
        raise RuntimeError("graph changed between preregistration and finalization")
    if tg.store.get("knowledge:pgkg-t03:k2") is not None:
        raise RuntimeError("final knowledge version already exists")

    (ROOT / "evidence/harness/v2").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / "frida_agent_t03.js", ROOT / "evidence/harness/v2/frida_agent_t03.js")
    shutil.copyfile(ROOT / "observer-revision-v2.json", ROOT / "evidence/harness/v2/observer-revision-v2.json")
    shutil.copyfile(ROOT / "finalize.py", ROOT / "evidence/harness/v2/finalize.py")
    (ROOT / "evidence/analysis").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / "evaluation.json", ROOT / "evidence/analysis/evaluation.json")
    shutil.copyfile(ROOT / "workload-analysis.json", ROOT / "evidence/analysis/workload-analysis.json")
    (ROOT / "evidence/recovery").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / "preregistration-recovery.json", ROOT / "evidence/recovery/preregistration-recovery.json")
    shutil.copyfile(ROOT / "preregistration.json", ROOT / "evidence/recovery/preregistration.json")
    if (ROOT / "evidence/failures").exists():
        raise RuntimeError("final failure evidence already exists")
    shutil.copytree(ROOT / "failed-attempts", ROOT / "evidence/failures")

    evidence_root = ROOT / "evidence"
    def evidence_object(path: Path) -> dict:
        relative = path.relative_to(evidence_root).as_posix()
        return obj("Evidence", f"evidence:pgkg-t03:{sha256(path)}:{relative}", {
            "experiment": "PGKG-T03", "path": relative, "sha256": sha256(path), "size": path.stat().st_size,
        })
    evidence = {path.relative_to(evidence_root).as_posix(): evidence_object(path) for path in sorted(evidence_root.rglob("*")) if path.is_file()}

    run_observation = "observation:pgkg-t03:gin-contexts:v2"
    invalid_observation = "observation:pgkg-t03:invalid-observer:v1"
    run_activity = "activity:pgkg-t03:actual:gin-contexts:v2"
    invalid_activity = "activity:pgkg-t03:actual:invalid-observer:v1"
    revision = "observer-revision:pgkg-t03:return-byte:v2"
    repair = "packaging-repair:pgkg-t03:preregistration-index:v1"
    objects = list(evidence.values()) + [
        obj("Excitation", run_activity, {"kind": "fresh-cluster SQL plus context/wrapper/TID observer v2", "workloads": list(evaluation["contexts"]), "valid_observer": True}),
        obj("Observation", run_observation, {
            "projection": "raw boolean/ternary values, outer callsite, wrapper path, pending TID, lossy TID and scan-key composition",
            "valid": True, "results": load(ROOT / "evidence/runs/gin-contexts/results.json"),
            "context_analysis": evaluation["contexts"], "events": evaluation["events"],
            "limitations": ["Bounded fixed workloads", "tsvector lossy is not pg_trgm lossy", "No universal open-world generalization"],
        }),
        obj("Excitation", invalid_activity, {"kind": "observer v1 with invalid full-register C bool decoding", "valid_observer": False}),
        obj("Observation", invalid_observation, {
            "valid": False, "defect": "Frida toInt32 retained nonzero upper bits for C bool=false",
            "semantic_use": "none; preserved failed instrumentation, not a refutation",
            "spurious_evaluation": "pending-shim-bool-maybe appeared refuted before the ABI defect was identified"
        }),
        obj("ObserverRevision", revision, load(ROOT / "observer-revision-v2.json")),
        obj("PackagingRepair", repair, {"recovered": "preregistration.json", "semantic_changes": False, "head": prereg["head"], "source": "verified graph and pre-export"}),
    ]
    relations = [
        rel("generated_by", run_observation, run_activity), rel("uses", run_activity, prereg["model"]),
        rel("derived_from", run_observation, evidence["runs/gin-contexts/run.json"]["id"]),
        rel("derived_from", run_observation, evidence["runs/gin-contexts/results.json"]["id"]),
        rel("derived_from", run_observation, evidence["runs/gin-contexts/trace.enriched.jsonl"]["id"]),
        rel("generated_by", invalid_observation, invalid_activity),
        rel("derived_from", invalid_observation, evidence["failures/collect-v1-retval-upper-bits/run/run.json"]["id"]),
        rel("derived_from", invalid_observation, evidence["failures/collect-v1-retval-upper-bits/evaluation.json"]["id"]),
        rel("derived_from", revision, evidence["harness/v2/frida_agent_t03.js"]["id"]),
        rel("derived_from", revision, evidence["failures/collect-v1-retval-upper-bits/run/trace.enriched.jsonl"]["id"]),
        rel("derived_from", repair, evidence["recovery/preregistration-recovery.json"]["id"]),
    ]
    tg.record(objects, relations, metadata={"operation": "pgkg_t03_import_valid_invalid_and_repairs"})
    tg.derive_state_estimate("state-estimate:pgkg-t03:gin-contexts:v2", [run_observation], {"valid_workloads": 5, "events": evaluation["events"], "lossy_precheck_events": evaluation["contexts"]["lossy-tsvector"]["precheck_events"], "all_frozen_oracles_passed": True}, consistency="local", coverage={"whole_system": False, "pending_list": True, "lossy_pages": True, "shims": True, "composite_keys": True})

    extraction_observation = "observation:pgkg-t03:frozen-extraction"
    tg.record([
        obj("Excitation", "activity:pgkg-t03:frozen-extraction", {"kind": "unchanged callback-context-contrast-v1 on T01 and T03", "automatic_open_world_discovery": False}),
        obj("Observation", extraction_observation, {
            "projection": "frozen extractor input/output contrast",
            "t01": load(ROOT / "evidence/extraction/t01-additional.json"),
            "t03": load(ROOT / "evidence/extraction/t03-context.json"),
            "extractor_sha256": prereg["extractor_sha256"], "unchanged": True,
        }),
    ], [
        rel("generated_by", extraction_observation, "activity:pgkg-t03:frozen-extraction"),
        rel("derived_from", extraction_observation, evidence["extraction/t01-additional.json"]["id"]),
        rel("derived_from", extraction_observation, evidence["extraction/t03-context.json"]["id"]),
    ], metadata={"operation": "pgkg_t03_extraction_observation"})

    assessments = {}
    for name, claim_id in prereg["predictions"].items():
        result = evaluation["predictions"][name]
        assessment_id = f"assessment:pgkg-t03:{name}:k2"
        support = [extraction_observation, run_observation] if name == "frozen-extractor-transfers-and-finds-wrapper-context" else [run_observation]
        tg.assess(assessment_id, claim_id, status=result["status"], scope={"exact_build": prereg["build"]["postgres_sha256"], "workloads": list(prereg["planned_workloads"]), "universal_runtime_proof": False}, evidence_ids=support, model={"frozen_oracle_result": result, "prediction_modified_after_observation": False, "invalid_v1_not_used": True})
        assessments[name] = assessment_id

    extracted = {item["id"]: item for item in load(ROOT / "evidence/extraction/t03-context.json")["candidates"]}
    if set(extracted) != {KNOWN, WRAPPER} or any(tg.store.get(item) is not None for item in extracted):
        raise RuntimeError("extraction boundary violated")
    known_claim = "claim:pgkg-t03:transfer:callback-context:v1"
    wrapper_claim = "claim:pgkg-t03:extracted:shim-context:v1"
    tg.record([
        obj("ObligationCandidate", KNOWN, extracted[KNOWN]),
        obj("ObligationCandidate", WRAPPER, extracted[WRAPPER]),
        obj("ClaimVersion", known_claim, {"statement": extracted[KNOWN]["statement"], "prediction": False, "transfer_of": prereg["prior_claim"], "automatic_open_world_discovery": False}),
        obj("ClaimVersion", wrapper_claim, {"statement": extracted[WRAPPER]["statement"], "prediction": False, "registered_by": "unchanged callback-context-contrast-v1", "automatic_open_world_discovery": False}),
    ], [
        rel("derived_from", KNOWN, evidence["extraction/t03-context.json"]["id"]),
        rel("derived_from", WRAPPER, evidence["extraction/t03-context.json"]["id"]),
        rel("derived_from", known_claim, KNOWN), rel("depends_on", known_claim, prereg["prior_claim"]),
        rel("derived_from", wrapper_claim, WRAPPER),
    ], metadata={"operation": "pgkg_t03_register_transferred_and_wrapper_obligations", "guided": True})
    known_assessment = "assessment:pgkg-t03:transfer:callback-context:k2"
    wrapper_assessment = "assessment:pgkg-t03:extracted:shim-context:k2"
    tg.assess(known_assessment, known_claim, status="supported_in", scope={"contexts": ["startScanKey", "keyGetItem", "pending-tri-only", "composite"], "open_world": False}, evidence_ids=[run_observation, extraction_observation], model={"transfer_from": prereg["prior_claim"], "extractor": "callback-context-contrast-v1"})
    tg.assess(wrapper_assessment, wrapper_claim, status="supported_in", scope={"contexts": ["shimTriConsistentFn scan organization", "shimTriConsistentFn exact candidate"], "open_world": False}, evidence_ids=[run_observation, extraction_observation], model={"new_obligation_under_frozen_rule": True, "inner_boolean_inputs_not_confused_with_wrapper_ternary": True})

    knowledge = "knowledge:pgkg-t03:k2"
    tg.new_knowledge_version(knowledge, [*assessments.values(), known_assessment, wrapper_assessment], previous_id=prereg["knowledge"], reason="T03 transfers callback-context knowledge to pending/shim/composite scans, distinguishes lossy page precheck, and extracts a shimTriConsistentFn obligation with the unchanged T02 rule. Invalid observer v1 and packaging repair remain non-semantic history.")
    verification = tg.store.verify()
    report = {
        "schema": "pgkg-t03-finalization-v1", "evaluation_valid": evaluation["valid"], "all_predictions_supported": True,
        "observation": run_observation, "invalid_observation": invalid_observation, "extraction_observation": extraction_observation,
        "assessments": assessments, "known_obligation": KNOWN, "new_obligation": WRAPPER,
        "known_claim": known_claim, "wrapper_claim": wrapper_claim, "knowledge": knowledge, "previous_knowledge": prereg["knowledge"],
        "observer_revision": revision, "packaging_repair": repair, "failed_attempts": len(load(ROOT / "failed-attempts/manifest.json")["attempts"]),
        "head": verification["head"], "store_summary": tg.store.summary(), "automatic_open_world_discovery": False,
    }
    dump(ROOT / "finalization.json", report)
    dump(ROOT / "t03-timegraph.json", tg.store.export())
    shutil.copyfile(args.database, ROOT / "t03-timegraph.db")
    print(json.dumps({"head": report["head"], "objects": report["store_summary"]["objects"], "relations": report["store_summary"]["relations"], "assessments": len(assessments) + 2, "known_obligation": KNOWN, "new_obligation": WRAPPER}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
