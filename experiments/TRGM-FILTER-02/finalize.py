#!/usr/bin/env python3
"""Finalize FILTER-02 as a new KnowledgeVersion without rewriting FILTER-01."""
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
    run = load(ROOT / "evidence/runs/collation-guard/run.json")
    if not evaluation["valid"] or evaluation["predictions_modified_after_observation"]:
        raise RuntimeError("refusing to finalize an invalid or modified evaluation")
    statuses = [item["status"] for item in evaluation["predictions"].values()]
    if any(status not in {"supported_in", "refuted_in", "unknown_in"} for status in statuses):
        raise RuntimeError("invalid assessment status")
    if any(status == "unknown_in" for status in statuses):
        raise RuntimeError("finalization requires complete evidence")
    if sha256(ROOT / "collect.py") != load(ROOT / "harness-revision-v4.json")["new_collector_sha256"]:
        raise RuntimeError("unregistered collector revision")
    if sha256(ROOT / "analysis.py") != load(ROOT / "evaluator-revision-v2.json")["new_evaluator_sha256"]:
        raise RuntimeError("unregistered evaluator revision")
    if sha256(ROOT / "frida_agent_filter.js") != prereg["observer_sha256"]:
        raise RuntimeError("observer changed")
    tg = TimeGraph(args.database)
    if tg.store.verify()["head"] != prereg["head"]:
        raise RuntimeError("graph changed between preregistration and finalization")
    knowledge_id = prereg["knowledge"]
    if tg.store.get(knowledge_id) is not None:
        raise RuntimeError("final knowledge version already exists")

    for directory in ("evidence/harness/final", "evidence/revisions", "evidence/analysis"):
        (ROOT / directory).mkdir(parents=True, exist_ok=True)
    for name in ("collect.py", "analysis.py", "frida_agent_filter.js", "finalize.py"):
        shutil.copyfile(ROOT / name, ROOT / "evidence/harness/final" / name)
    for name in ("environment-revision-v2.json", "harness-revision-v3.json", "harness-revision-v4.json", "evaluator-revision-v2.json"):
        shutil.copyfile(ROOT / name, ROOT / "evidence/revisions" / name)
    for name in ("evaluation.json", "workload-analysis.json", "analysis-output-v2.json"):
        shutil.copyfile(ROOT / name, ROOT / "evidence/analysis" / name)
    if (ROOT / "evidence/failures").exists():
        raise RuntimeError("final failure evidence already exists")
    shutil.copytree(ROOT / "failed-attempts", ROOT / "evidence/failures")

    evidence_root = ROOT / "evidence"
    def evidence_object(path: Path) -> dict:
        relative = path.relative_to(evidence_root).as_posix()
        return obj("Evidence", f"evidence:trgm-filter-02:{sha256(path)}:{relative}", {
            "experiment": "TRGM-FILTER-02", "path": relative, "sha256": sha256(path), "size": path.stat().st_size,
        })
    evidence = {path.relative_to(evidence_root).as_posix(): evidence_object(path) for path in sorted(evidence_root.rglob("*")) if path.is_file()}

    run_observation = "observation:trgm-filter-02:collation-guard:v4"
    run_activity = "activity:trgm-filter-02:actual:collation-guard:v4"
    physical_state = "physical-index-state:trgm-filter-02:four-old-indexes:v1"
    distribution = "data-distribution:trgm-filter-02:fixed-main-and-ci-rows:v1"
    build = prereg["build"]
    image_hashes = {"baseline": build["baseline_pg_trgm_sha256"], "v1": build["v1_pg_trgm_sha256"], "v2": build["v2_pg_trgm_sha256"]}
    loaded_objects = []
    loaded_relations = []
    for item in run["loaded_images"]:
        loaded_id = f"loaded-image:trgm-filter-02:{item['image']}:{item['database']}:{item['backend']}"
        loaded_objects.append(obj("LoadedImage", loaded_id, {
            **item, "pg_trgm_sha256": image_hashes[item["image"]],
            "postgres_sha256": build["baseline_postgres_sha256"],
            "maps_verified": True, "same_data_directory": True,
        }))
        loaded_relations.extend([
            rel("loads", run_activity, loaded_id),
            rel("derived_from", loaded_id, prereg[f"{item['image']}_build"] if item["image"] != "baseline" else prereg["baseline_build"]),
            rel("derived_from", loaded_id, evidence["runs/collation-guard/loaded-images.json"]["id"]),
        ])

    objects = list(evidence.values()) + loaded_objects + [
        obj("Excitation", run_activity, {
            "kind": "uninstrumented baseline plus persistent observed v1/v2 backends",
            "modes": ["baseline", "base", "fallback", "safe_ascii"], "valid_observer": True,
            "bounded_trace": True, "whole_system_tracing": False, "automatic_open_world_discovery": False,
        }),
        obj("Observation", run_observation, {
            "experiment": "TRGM-FILTER-02",
            "projection": "GIN keys/searchMode, exact scanGetItem TIDs, GiST result/recheck, SQL IDs, plans, maps and old-index hashes",
            "valid": True, "events": evaluation["events"], "event_counts": evaluation["event_counts"],
            "prediction_statuses": {name: item["status"] for name, item in evaluation["predictions"].items()},
            "index_identity": evaluation["details"]["old-index"],
            "limitations": ["Fixed small workloads", "Bounded symbols and backends", "Not whole-system tracing", "Known counterexample correction", "No production selectivity estimate"],
        }),
        obj("PhysicalIndexState", physical_state, {
            **load(ROOT / "evidence/runs/collation-guard/index-identity.json"),
            "built_by": prereg["baseline_build"], "observed_before_and_after": True,
        }),
        obj("DataDistribution", distribution, {
            "main_rows": load(ROOT / "protocol.json")["rows"],
            "nondeterministic_rows": load(ROOT / "protocol.json")["nondeterministic_like"]["rows"],
            "ctid_maps": load(ROOT / "evidence/runs/collation-guard/ctid-maps.json"),
            "show_trgm_arrays_sha256": sha256(ROOT / "evidence/runs/collation-guard/show-trgm.json"),
        }),
    ]
    relations = loaded_relations + [
        rel("generated_by", run_observation, run_activity), rel("uses", run_activity, prereg["model"]),
        rel("derived_from", run_observation, evidence["runs/collation-guard/run.json"]["id"]),
        rel("derived_from", run_observation, evidence["runs/collation-guard/results.json"]["id"]),
        rel("derived_from", run_observation, evidence["runs/collation-guard/trace.jsonl"]["id"]),
        rel("derived_from", run_observation, evidence["runs/collation-guard/index-identity.json"]["id"]),
        rel("derived_from", physical_state, run_observation),
        rel("derived_from", physical_state, evidence["runs/collation-guard/index-identity.json"]["id"]),
        rel("derived_from", distribution, run_observation),
        rel("derived_from", distribution, evidence["runs/collation-guard/show-trgm.json"]["id"]),
    ]
    tg.record(objects, relations, metadata={"operation": "trgm_filter_02_import_valid_run_loaded_images_and_states"})

    manifest = load(ROOT / "failed-attempts/manifest.json")
    collector_failures = [item for item in manifest["attempts"] if item["id"].startswith("collect-")]
    objects, relations = [], []
    invalid_observations = {}
    for attempt in manifest["attempts"]:
        identifier = f"failed-attempt:trgm-filter-02:{attempt['id']}"
        objects.append(obj("FailedAttempt", identifier, attempt))
        relations.append(rel("derived_from", identifier, evidence["failures/manifest.json"]["id"]))
    for attempt in collector_failures:
        short = attempt["id"]
        observation_id = f"observation:trgm-filter-02:invalid:{short}"
        activity = f"activity:trgm-filter-02:invalid:{short}"
        invalid_observations[short] = observation_id
        run_path = f"failures/{attempt['path']}/run.json"
        trace_path = f"failures/{attempt['path']}/trace.jsonl"
        objects.extend([
            obj("Excitation", activity, {"valid_observer": False, "failed_directory": attempt["path"], "semantic_use": "none"}),
            obj("Observation", observation_id, {"experiment": "TRGM-FILTER-02", "valid": False, "failed_directory": attempt["path"], "semantic_use": "none", "defect": attempt["error"]}),
        ])
        relations.extend([
            rel("generated_by", observation_id, activity),
            rel("derived_from", observation_id, evidence[run_path]["id"]),
            *([rel("derived_from", observation_id, evidence[trace_path]["id"])] if trace_path in evidence else []),
        ])
    for name in ("environment-revision-v2.json", "harness-revision-v3.json", "harness-revision-v4.json", "evaluator-revision-v2.json"):
        payload = load(ROOT / name)
        kind = "EnvironmentRevision" if name.startswith("environment-") else ("EvaluatorRevision" if name.startswith("evaluator-") else "HarnessRevision")
        identifier = f"revision:trgm-filter-02:{Path(name).stem}"
        objects.append(obj(kind, identifier, payload))
        relations.append(rel("derived_from", identifier, evidence[f"revisions/{name}"]["id"]))
    tg.record(objects, relations, metadata={"operation": "trgm_filter_02_preserve_failures_and_revisions", "failed_attempts": len(manifest["attempts"]), "semantic_support_from_invalid_runs": False})

    estimate_id = "state-estimate:trgm-filter-02:collation-guard:v4"
    tg.derive_state_estimate(estimate_id, [run_observation], {
        "events": evaluation["events"], "valid_runtime": True,
        "supported_predictions": statuses.count("supported_in"), "refuted_predictions": statuses.count("refuted_in"),
        "old_index_files_unchanged": evaluation["details"]["old-index"]["unchanged"],
        "loaded_images": len(run["loaded_images"]), "failed_attempts_preserved": len(manifest["attempts"]),
    }, consistency="local", coverage={"whole_system": False, "gin_extract_query": True, "exact_candidates": True, "gist_recheck": True, "four_old_indexes": True, "six_loaded_images": True})

    assessments = {}
    for name, claim_id in prereg["predictions"].items():
        result = evaluation["predictions"][name]
        assessment_id = f"assessment:trgm-filter-02:{name}:k3"
        tg.assess(assessment_id, claim_id, status=result["status"], scope={"exact_build": build, "physical_index_state": physical_state, "data_distribution": distribution, "workload": "frozen collation-guard old-index matrix", "universal_runtime_proof": False}, evidence_ids=[run_observation], model={"frozen_oracle_result": result, "prediction_modified_after_observation": False, "invalid_runs_used": False, "evaluator_revision": "revision:trgm-filter-02:evaluator-revision-v2"})
        assessments[name] = assessment_id

    old_certificate_assessment = "assessment:trgm-filter-02:filter01-general-certificate:k3"
    tg.assess(old_certificate_assessment, prereg["previous_certificate_claim"], status="refuted_in", scope={"counterexample": "UTF8 ICU nondeterministic case-sensitive LIKE", "row": "15=ﬁle", "v1_candidates": [16, 17], "sequential_ids": [15, 16, 17], "does_not_rewrite_previous_k2_assessment": True}, evidence_ids=[run_observation, prereg["evidence"]["prior/filter01-proof-certificate.md"]], model={"failure_plane": "proof_certificate_scope", "mechanism": "true SQL row rejected before heap recheck"})

    narrowed_claim = "claim:trgm-filter-02:narrowed-deterministic-certificate:v2"
    narrowed_assessment = "assessment:trgm-filter-02:narrowed-deterministic-certificate:k3"
    tg.record([obj("ClaimVersion", narrowed_claim, {"statement": "Under UTF8, deterministic collation, case-sensitive LIKE and the registered syntax/key restrictions, every retained key is necessary and deleting other conjuncts is conservative.", "prediction": False, "proof_artifact": prereg["certificate"]})], [rel("derived_from", narrowed_claim, prereg["certificate"])], metadata={"operation": "trgm_filter_02_register_narrowed_certificate_claim"})
    tg.assess(narrowed_assessment, narrowed_claim, status="proved_under", scope={"assumptions": "proof-certificate-v2.md sections 2-5", "encoding": "UTF8", "collation": "deterministic only for selective retention", "strategy": "case-sensitive LIKE", "not_proved": "nondeterministic selective retention, arbitrary Unicode closure, arbitrary encodings, similarity/KNN, production performance"}, evidence_ids=[prereg["evidence"]["protocol/proof-certificate-v2.md"], run_observation], model={"source_level_algebra": True, "runtime_checks_complement_not_replace_proof": True, "nondeterministic_context": "full fallback"})

    diagnostic_observation = "observation:trgm-filter-02:evaluator-ascii-representation-correction"
    diagnostic_activity = "activity:trgm-filter-02:post-observation-evaluator-correction"
    diagnostic_claim = "claim:trgm-filter-02:diagnostic:ascii-show-trgm-representation:v1"
    diagnostic_assessment = "assessment:trgm-filter-02:diagnostic:ascii-show-trgm-representation:k3"
    tg.record([
        obj("Excitation", diagnostic_activity, {"kind": "post-observation evaluator representation correction", "changes_predictions": False, "changes_oracles": False}),
        obj("Observation", diagnostic_observation, {"experiment": "TRGM-FILTER-02", "valid": True, "projection": "evaluator inputs and representation, not a new runtime trajectory", "initial_false_refutation": "0x677265 was compared with gre", "correction": "decode printable ASCII keys before show_trgm comparison", "runtime_observation": run_observation}),
        obj("ClaimVersion", diagnostic_claim, {"statement": "The initial res-postgre refutation was an evaluator representation error; printable ASCII show_trgm keys must be compared as trigram text, not 0x-prefixed hexadecimal.", "prediction": False, "post_observation_diagnostic": True, "changes_preregistered_prediction": False}),
    ], [
        rel("generated_by", diagnostic_observation, diagnostic_activity),
        rel("derived_from", diagnostic_observation, run_observation),
        rel("derived_from", diagnostic_observation, evidence["failures/evaluator-v1-ascii-representation/evaluation.json"]["id"]),
        rel("derived_from", diagnostic_observation, evidence["analysis/evaluation.json"]["id"]),
        rel("derived_from", diagnostic_claim, diagnostic_observation),
    ], metadata={"operation": "trgm_filter_02_preserve_evaluator_interpretation_failure"})
    tg.assess(diagnostic_assessment, diagnostic_claim, status="supported_in", scope={"diagnostic_only": True, "not_a_new_prediction": True, "initial_evaluator_preserved": True}, evidence_ids=[diagnostic_observation, evidence["revisions/evaluator-revision-v2.json"]["id"]], model={"frozen_prediction_remains": prereg["predictions"]["res-postgre-is-rechecked-false-positive"], "oracles_changed": False})

    all_assessments = [*assessments.values(), old_certificate_assessment, narrowed_assessment, diagnostic_assessment]
    tg.new_knowledge_version(knowledge_id, all_assessments, previous_id=prereg["previous_knowledge"], reason="Eight atomic FILTER-02 predictions are supported by the valid old-index run. The general FILTER-01 certificate is refuted by nondeterministic LIKE without deleting its prior assessment. The narrowed deterministic UTF8 certificate is proved only under explicit assumptions. Three acquisition failures and one evaluator representation failure remain non-semantic history.")
    verification = tg.store.verify()
    report = {
        "schema": "trgm-filter-02-finalization-v1", "evaluation_valid": True,
        "all_predictions_supported": all(status == "supported_in" for status in statuses),
        "supported_predictions": statuses.count("supported_in"), "refuted_predictions": statuses.count("refuted_in"),
        "observation": run_observation, "diagnostic_observation": diagnostic_observation,
        "physical_index_state": physical_state, "data_distribution": distribution,
        "loaded_images": [item["id"] for item in loaded_objects],
        "invalid_observations": invalid_observations, "assessments": assessments,
        "previous_certificate_assessment": prereg["previous_certificate_assessment"],
        "old_certificate_new_assessment": old_certificate_assessment,
        "narrowed_certificate_claim": narrowed_claim, "narrowed_certificate_assessment": narrowed_assessment,
        "diagnostic_assessment": diagnostic_assessment,
        "knowledge": knowledge_id, "previous_knowledge": prereg["previous_knowledge"],
        "failed_attempts": len(manifest["attempts"]), "collector_failures": len(collector_failures), "evaluator_failures": 1,
        "head": verification["head"], "store_summary": tg.store.summary(), "automatic_open_world_discovery": False,
    }
    dump(ROOT / "finalization.json", report)
    dump(ROOT / "filter02-timegraph.json", tg.store.export())
    shutil.copyfile(args.database, ROOT / "filter02-timegraph.db")
    print(json.dumps({"head": report["head"], "supported": report["supported_predictions"], "refuted": report["refuted_predictions"], "failed_attempts": report["failed_attempts"], "objects": report["store_summary"]["objects"], "relations": report["store_summary"]["relations"]}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
