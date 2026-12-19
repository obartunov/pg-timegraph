#!/usr/bin/env python3
"""Finalize TRGM-FILTER-01 without hiding refuted preregistered predictions."""
from __future__ import annotations

import argparse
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
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", type=Path, required=True)
    args = parser.parse_args()
    prereg = load(ROOT / "preregistration.json")
    evaluation = load(ROOT / "evaluation.json")
    if not evaluation["valid"] or evaluation["predictions_modified_after_observation"]:
        raise RuntimeError("refusing to finalize an invalid or modified evaluation")
    statuses = [item["status"] for item in evaluation["predictions"].values()]
    if any(status not in {"supported_in", "refuted_in"} for status in statuses):
        raise RuntimeError("finalization requires complete supported/refuted oracle outcomes")
    if sha256(ROOT / "collect.py") != load(ROOT / "harness-revision-v8.json")["new_collector_sha256"]:
        raise RuntimeError("unregistered collector revision")
    if sha256(ROOT / "analysis.py") != load(ROOT / "evaluator-revision-v4.json")["new_evaluator_sha256"]:
        raise RuntimeError("unregistered evaluator revision")
    if sha256(ROOT / "frida_agent_filter.js") != load(ROOT / "observer-revision-v2.json")["new_observer_sha256"]:
        raise RuntimeError("unregistered observer revision")
    tg = TimeGraph(args.database)
    if tg.store.verify()["head"] != prereg["head"]:
        raise RuntimeError("graph changed between preregistration and finalization")
    knowledge_id = "knowledge:trgm-filter-01:k2"
    if tg.store.get(knowledge_id) is not None:
        raise RuntimeError("final knowledge version already exists")

    for directory in ("evidence/harness/final", "evidence/revisions", "evidence/analysis"):
        (ROOT / directory).mkdir(parents=True, exist_ok=True)
    for name in ("collect.py", "analysis.py", "frida_agent_filter.js", "finalize.py"):
        shutil.copyfile(ROOT / name, ROOT / "evidence/harness/final" / name)
    for name in ("harness-revision-v2.json", "harness-revision-v3.json", "harness-revision-v4.json", "harness-revision-v5.json", "harness-revision-v6.json", "harness-revision-v7.json", "harness-revision-v8.json", "observer-revision-v2.json", "evaluator-revision-v2.json", "evaluator-revision-v3.json", "evaluator-revision-v4.json"):
        shutil.copyfile(ROOT / name, ROOT / "evidence/revisions" / name)
    for name in ("evaluation.json", "workload-analysis.json", "refutation-diagnostics.json"):
        shutil.copyfile(ROOT / name, ROOT / "evidence/analysis" / name)
    if (ROOT / "evidence/failures").exists():
        raise RuntimeError("final failure evidence already exists")
    shutil.copytree(ROOT / "failed-attempts", ROOT / "evidence/failures")

    evidence_root = ROOT / "evidence"
    def evidence_object(path: Path) -> dict:
        relative = path.relative_to(evidence_root).as_posix()
        return obj("Evidence", f"evidence:trgm-filter-01:{sha256(path)}:{relative}", {
            "experiment": "TRGM-FILTER-01", "path": relative, "sha256": sha256(path), "size": path.stat().st_size,
        })
    evidence = {path.relative_to(evidence_root).as_posix(): evidence_object(path) for path in sorted(evidence_root.rglob("*")) if path.is_file()}

    run_observation = "observation:trgm-filter-01:old-index:v8"
    diagnostic_observation = "observation:trgm-filter-01:refutation-diagnostics"
    run_activity = "activity:trgm-filter-01:actual:old-index:v8"
    diagnostic_activity = "activity:trgm-filter-01:post-observation-diagnostics"
    objects = list(evidence.values()) + [
        obj("Excitation", run_activity, {"kind": "uninstrumented baseline control plus persistent observed patched backends", "modes": ["baseline", "base", "fallback", "safe_ascii"], "valid_observer": True, "automatic_open_world_discovery": False}),
        obj("Observation", run_observation, {
            "projection": "GIN extractQuery keys/searchMode, exact scanGetItem TIDs, GiST result/recheck, SQL IDs and JSON plans",
            "valid": True, "events": evaluation["events"], "event_counts": evaluation["event_counts"],
            "prediction_statuses": {name: item["status"] for name, item in evaluation["predictions"].items()},
            "index_identity": evaluation["details"]["old-index"],
            "limitations": ["Fixed small workloads", "Not a production selectivity benchmark", "Known-baseline guided evaluation", "No universal Unicode or open-world claim"],
        }),
        obj("Excitation", diagnostic_activity, {"kind": "deterministic substring and case-sensitive predicate analysis after frozen evaluation", "changes_predictions": False}),
        obj("Observation", diagnostic_observation, {"projection": "frozen strings versus observed candidate/SQL oracles", **load(ROOT / "refutation-diagnostics.json")}),
    ]
    relations = [
        rel("generated_by", run_observation, run_activity), rel("uses", run_activity, prereg["model"]),
        rel("derived_from", run_observation, evidence["runs/old-index/run.json"]["id"]),
        rel("derived_from", run_observation, evidence["runs/old-index/results.json"]["id"]),
        rel("derived_from", run_observation, evidence["runs/old-index/trace.jsonl"]["id"]),
        rel("derived_from", run_observation, evidence["runs/old-index/index-identity.json"]["id"]),
        rel("generated_by", diagnostic_observation, diagnostic_activity),
        rel("derived_from", diagnostic_observation, evidence["analysis/refutation-diagnostics.json"]["id"]),
        rel("derived_from", diagnostic_observation, run_observation),
    ]
    tg.record(objects, relations, metadata={"operation": "trgm_filter_01_import_valid_run_and_diagnostics"})

    invalid_specs = {
        "collect-v3": "collect-v3-plan-record-projection",
        "collect-v5": "collect-v5-frida-shutdown",
        "collect-v6": "collect-v6-varlena-and-dirty-snapshot",
        "collect-v7": "collect-v7-repeated-attach",
    }
    invalid_observations = {}
    for short, directory in invalid_specs.items():
        observation_id = f"observation:trgm-filter-01:invalid:{short}"
        activity = f"activity:trgm-filter-01:invalid:{short}"
        invalid_observations[short] = observation_id
        run_path = f"failures/{directory}/run.json"
        trace_path = f"failures/{directory}/trace.jsonl"
        tg.record([
            obj("Excitation", activity, {"valid_observer": False, "failed_directory": directory}),
            obj("Observation", observation_id, {"valid": False, "failed_directory": directory, "semantic_use": "none", "defect": load(ROOT / "evidence" / run_path).get("error", "invalid run summary or observer errors")}),
        ], [
            rel("generated_by", observation_id, activity),
            rel("derived_from", observation_id, evidence[run_path]["id"]),
            *([rel("derived_from", observation_id, evidence[trace_path]["id"])] if trace_path in evidence else []),
        ], metadata={"operation": "trgm_filter_01_preserve_invalid_observation", "semantic_support": False})

    manifest = load(ROOT / "failed-attempts/manifest.json")
    revision_files = sorted((ROOT / "evidence/revisions").glob("*.json"))
    objects = []
    relations = []
    for attempt in manifest["attempts"]:
        identifier = f"failed-attempt:trgm-filter-01:{attempt['id']}"
        objects.append(obj("FailedAttempt", identifier, attempt))
        manifest_evidence = evidence["failures/manifest.json"]["id"]
        relations.append(rel("derived_from", identifier, manifest_evidence))
    for path in revision_files:
        payload = load(path)
        kind = "ObserverRevision" if path.name.startswith("observer-") else ("EvaluatorRevision" if path.name.startswith("evaluator-") else "HarnessRevision")
        identifier = f"revision:trgm-filter-01:{path.stem}"
        objects.append(obj(kind, identifier, payload))
        relations.append(rel("derived_from", identifier, evidence[f"revisions/{path.name}"]["id"]))
    tg.record(objects, relations, metadata={"operation": "trgm_filter_01_preserve_failures_and_revisions", "failed_attempts": len(manifest["attempts"])})

    estimate_id = "state-estimate:trgm-filter-01:old-index:v8"
    tg.derive_state_estimate(estimate_id, [run_observation], {
        "events": evaluation["events"], "valid_runtime": True,
        "supported_predictions": statuses.count("supported_in"), "refuted_predictions": statuses.count("refuted_in"),
        "old_index_files_unchanged": evaluation["details"]["old-index"]["unchanged"],
        "all_required_plans_valid": True,
    }, consistency="local", coverage={"whole_system": False, "gin_extract_query": True, "exact_candidates": True, "gist_recheck": True, "six_old_indexes": True})

    assessments = {}
    for name, claim_id in prereg["predictions"].items():
        result = evaluation["predictions"][name]
        assessment_id = f"assessment:trgm-filter-01:{name}:k2"
        support = [run_observation, diagnostic_observation] if result["status"] == "refuted_in" else [run_observation]
        tg.assess(assessment_id, claim_id, status=result["status"], scope={"exact_build": prereg["build"], "workload": "frozen old-index matrix", "universal_runtime_proof": False}, evidence_ids=support, model={"frozen_oracle_result": result, "prediction_modified_after_observation": False, "invalid_runs_used": False})
        assessments[name] = assessment_id

    certificate_claim = "claim:trgm-filter-01:conservative-filter-certificate:v1"
    certificate_assessment = "assessment:trgm-filter-01:conservative-filter-certificate:k2"
    tg.record([obj("ClaimVersion", certificate_claim, {"statement": "Under the explicit certificate assumptions, every SQL TRUE row is admitted to heap recheck by the relaxed covered filter.", "prediction": False, "proof_artifact": prereg["certificate"]})], [rel("derived_from", certificate_claim, prereg["certificate"])], metadata={"operation": "trgm_filter_01_register_certificate_claim"})
    tg.assess(certificate_assessment, certificate_claim, status="proved_under", scope={"assumptions": "proof-certificate.md sections 2-5", "not_proved": "arbitrary Unicode, pattern syntax, future source, similarity/KNN"}, evidence_ids=[prereg["evidence"]["protocol/proof-certificate.md"], run_observation], model={"source_level_algebra": True, "runtime_checks_complement_not_replace_proof": True})

    diagnostic_claims = {
        "safe-actual": ("claim:trgm-filter-01:diagnostic:safe-actual:v1", "On the valid run, safe_ascii returned the sequential SQL IDs with GIN candidates [2,3,4]; postgrres lacks gre, so the original larger candidate oracle was wrong.", "assessment:trgm-filter-01:diagnostic:safe-actual:k2"),
        "boolean-invalid": ("claim:trgm-filter-01:diagnostic:boolean-invalid:v1", "The registered case-sensitive uppercase/lowercase Boolean witness has an empty sequential result and cannot test the intended alternative.", "assessment:trgm-filter-01:diagnostic:boolean-invalid:k2"),
    }
    diagnostic_assessments = []
    for key, (claim_id, statement, assessment_id) in diagnostic_claims.items():
        tg.record([obj("ClaimVersion", claim_id, {"statement": statement, "prediction": False, "post_observation_diagnostic": True, "changes_preregistered_prediction": False})], [rel("derived_from", claim_id, diagnostic_observation)], metadata={"operation": "trgm_filter_01_register_post_hoc_diagnostic"})
        tg.assess(assessment_id, claim_id, status="supported_in", scope={"diagnostic_only": True, "not_a_new_prediction": True}, evidence_ids=[run_observation, diagnostic_observation], model={"frozen_prediction_remains": "refuted_in"})
        diagnostic_assessments.append(assessment_id)

    all_assessments = [*assessments.values(), certificate_assessment, *diagnostic_assessments]
    tg.new_knowledge_version(knowledge_id, all_assessments, previous_id=prereg["knowledge"], reason="Valid old-index evidence supports six predictions and refutes two frozen oracles. The refutations are retained: postgrres lacks gre, and the case-sensitive Boolean witness is empty. The conservative certificate is proved only under its explicit assumptions; invalid runs and harness revisions remain non-semantic history.")
    verification = tg.store.verify()
    report = {
        "schema": "trgm-filter-01-finalization-v1", "evaluation_valid": True,
        "all_predictions_supported": False, "supported_predictions": statuses.count("supported_in"), "refuted_predictions": statuses.count("refuted_in"),
        "observation": run_observation, "diagnostic_observation": diagnostic_observation,
        "invalid_observations": invalid_observations, "assessments": assessments,
        "certificate_claim": certificate_claim, "certificate_assessment": certificate_assessment,
        "diagnostic_assessments": diagnostic_assessments,
        "knowledge": knowledge_id, "previous_knowledge": prereg["knowledge"],
        "failed_attempts": len(manifest["attempts"]), "head": verification["head"],
        "store_summary": tg.store.summary(), "automatic_open_world_discovery": False,
    }
    dump(ROOT / "finalization.json", report)
    dump(ROOT / "filter-timegraph.json", tg.store.export())
    shutil.copyfile(args.database, ROOT / "filter-timegraph.db")
    print(json.dumps({"head": report["head"], "supported": report["supported_predictions"], "refuted": report["refuted_predictions"], "failed_attempts": report["failed_attempts"], "objects": report["store_summary"]["objects"], "relations": report["store_summary"]["relations"]}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
