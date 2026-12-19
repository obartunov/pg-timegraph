#!/usr/bin/env python3
"""Import T01 evidence, assess frozen claims and register dependency warnings."""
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
    prereg = load(ROOT / "preregistration.json")
    evaluation = load(ROOT / "evaluation.json")
    tg = TimeGraph(PROJECT / "demo/t01-timegraph.db")
    if tg.store.verify()["head"] != prereg["head"]:
        raise RuntimeError("graph changed between preregistration and finalization")

    # Preserve the exact harness used after setup fixes and the static history review.
    for name in ("collect.py", "collect_strategies.py", "collect_reindex.py", "trace.py", "trace_additional.py", "trace_turkish_db.py", "frida_agent.js", "analysis.py", "finalize.py"):
        target = ROOT / "evidence/harness" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, target)
    for source, target_name in (
        (ROOT / "history-dependencies.json", "history-dependencies.json"),
        (ROOT / "evaluation.json", "evaluation.json"),
        (ROOT / "candidate-models.json", "candidate-models.json"),
        (ROOT / "summary.json", "summary.json"),
        (ROOT / "failed-attempts/manifest.json", "failure-manifest.json"),
        (ROOT / "upstream/cf6454-status.json", "cf6454-status.json"),
    ):
        target = ROOT / "evidence/analysis" / target_name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    for path in (ROOT / "history").glob("*"):
        if path.is_file():
            target = ROOT / "evidence/history" / path.name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
    for variant in ("0001", "0001+0002", "history-before", "history-after"):
        for name in ("source-provenance.txt", "configure.log"):
            source = ROOT / "build" / variant / name
            target = ROOT / "evidence/build" / variant / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)

    evidence_root = ROOT / "evidence"
    def evidence_object(path: Path) -> dict:
        relative = path.relative_to(evidence_root).as_posix()
        return obj("Evidence", f"evidence:pgkg-t01:{sha256(path)}:{relative}", {
            "experiment": "PGKG-T01", "path": relative, "sha256": sha256(path), "size": path.stat().st_size,
        })
    evidence = {path.relative_to(evidence_root).as_posix(): evidence_object(path)
                for path in sorted(evidence_root.rglob("*")) if path.is_file()}

    rules = {
        "lowercase": "rule:pgkg-t01:lowercase-mapping",
        "boundaries": "rule:pgkg-t01:word-boundaries",
        "regex": "rule:pgkg-t01:regex-casefold-and-graph",
        "equality": "rule:pgkg-t01:collation-equality",
        "transform": "rule:pgkg-t01:trigram-key-transform",
        "similarity": "rule:pgkg-t01:similarity-and-knn-bounds",
    }
    rule_payloads = {
        "lowercase": "Whole-word, fragment and per-character lowercase mappings are distinct operations.",
        "boundaries": "Word classification and padding determine stored and query keys and positional bounds.",
        "regex": "REG_ICASE, character colors and monotone graph acceptance must remain conservative.",
        "equality": "Collation equality need not imply byte or trigram-set equality.",
        "transform": "Any T(s) change has old-index, REINDEX and cross-strategy obligations.",
        "similarity": "Similarity upper bounds and KNN distance lower bounds must hold independently.",
    }
    commit_for_run = {
        "base": "58aecdd064c5f156e04e96c3fa4074f4ae3e19ca",
        "0001": "58aecdd064c5f156e04e96c3fa4074f4ae3e19ca",
        "0001+0002": "58aecdd064c5f156e04e96c3fa4074f4ae3e19ca",
        "history-before": "d3aad4ac57c5592ade77916404e6d8a989a1d6a1",
        "history-after": "fb1a18810f07fc3b722392103d67ce8ed188b63d",
    }
    objects = list(evidence.values())
    relations = []
    for key, identifier in rules.items():
        objects.append(obj("SemanticRule", identifier, {"statement": rule_payloads[key], "registered_by": "PGKG-T01 static and runtime analysis"}))
    for run_name, commit in commit_for_run.items():
        source_id = f"source:postgresql:{commit}"
        if tg.store.get(source_id) is None:
            objects.append(obj("SourceRevision", source_id, {"repository": "https://github.com/postgres/postgres.git", "commit": commit}))
        if run_name == "base":
            continue
        run_build = load(ROOT / "evidence/runs" / run_name / "build.json")
        build_id = f"build:pgkg-t01:{run_name}:{run_build['postgres_sha256']}"
        objects.append(obj("BuildArtifact", build_id, {**run_build, "source_commit": commit, "base_source": prereg["source"]}))
        relations.append(rel("built_from", build_id, source_id))
        for patch_path in prereg["evidence"]:
            if run_name == "0001" and "v10-0001" in patch_path:
                relations.append(rel("derived_from", build_id, prereg["evidence"][patch_path]))
            if run_name == "0001+0002" and "v10-000" in patch_path:
                relations.append(rel("derived_from", build_id, prereg["evidence"][patch_path]))
    changes = {
        "fb1a": "changeset:postgresql:fb1a18810f07fc3b722392103d67ce8ed188b63d",
        "0001": "changeset:cf6454:v10-0001",
        "0002": "changeset:cf6454:v10-0002",
    }
    objects.extend([
        obj("ChangeSet", changes["fb1a"], {"revision": "fb1a18810f07fc3b722392103d67ce8ed188b63d", "parent": "d3aad4ac57c5592ade77916404e6d8a989a1d6a1", "subject": "Replace lowerstr with str_tolower(DEFAULT_COLLATION_OID)"}),
        obj("ChangeSet", changes["0001"], {"revision": "CF6454-v10-0001", "sha256": "dd59e8ccb39c8bc8c110e9a75cd8eac42619c65fbf1f6a3857e7853aad650548"}),
        obj("ChangeSet", changes["0002"], {"revision": "CF6454-v10-0002", "sha256": "d460c9f4db02bb4b3f4131b421ac25916c795a0d8da84f3d08b2bdb01f82185b"}),
    ])
    relations.extend([
        rel("affects", changes["fb1a"], rules["lowercase"]), rel("affects", changes["fb1a"], rules["regex"]), rel("affects", changes["fb1a"], rules["transform"]),
        rel("affects", changes["0001"], rules["lowercase"]), rel("affects", changes["0001"], rules["transform"]),
        rel("affects", changes["0002"], rules["boundaries"]), rel("affects", changes["0002"], rules["similarity"]), rel("affects", changes["0002"], rules["transform"]),
    ])
    # Frozen claims acquire additional dependency edges; their payloads and oracles are unchanged.
    for name, claim_id in prereg["predictions"].items():
        relations.append(rel("depends_on", claim_id, rules["transform"]))
        if name in ("sigma-lowercase", "sigma-base-like", "sigma-base-regex", "cf-0001-turkish-column", "cf-0001-not-universal", "history-fb1a-boundary"):
            relations.append(rel("depends_on", claim_id, rules["lowercase"]))
        if "regex" in name or name == "history-fb1a-boundary":
            relations.append(rel("depends_on", claim_id, rules["regex"]))
        if name == "cf-0001-not-universal":
            relations.append(rel("depends_on", claim_id, rules["equality"]))
    tg.record(objects, relations, metadata={"operation": "pgkg_t01_import_builds_rules_and_evidence"})

    observations = {}
    estimates = {}
    for run_name in ("base", "0001", "0001+0002", "history-before", "history-after"):
        run = load(ROOT / "evidence/runs" / run_name / "run.json")
        results = load(ROOT / "evidence/runs" / run_name / "results.json")
        loaded_id = f"loaded:pgkg-t01:{run_name}"
        activity_id = f"activity:pgkg-t01:actual:{run_name}"
        observation_id = f"observation:pgkg-t01:{run_name}"
        build_id = prereg["build"]["id"] if run_name == "base" else f"build:pgkg-t01:{run_name}:{run['build']['postgres_sha256']}"
        objects = [
            obj("LoadedImage", loaded_id, {"run": run_name, "loaded_image": run.get("loaded_image"), "build": run["build"]}),
            obj("Excitation", activity_id, {"run": run_name, "kind": "fresh-cluster-sql-and-verified-index-plans"}),
            obj("Observation", observation_id, {"projection": "SQL results, EXPLAIN and runtime ICU identity", "valid": run["valid"], "values": results, "limitations": ["Exact rows and builds only", "No production selectivity inference"]}),
        ]
        relations = [
            rel("loads", loaded_id, build_id), rel("uses", activity_id, loaded_id),
            rel("generated_by", observation_id, activity_id), rel("observes", observation_id, loaded_id),
            rel("derived_from", observation_id, evidence[f"runs/{run_name}/run.json"]["id"]),
            rel("derived_from", observation_id, evidence[f"runs/{run_name}/results.json"]["id"]),
        ]
        tg.record(objects, relations, metadata={"operation": "pgkg_t01_runtime_observation", "run": run_name})
        estimate_id = f"state-estimate:pgkg-t01:{run_name}"
        tg.derive_state_estimate(estimate_id, [observation_id], {"valid": run["valid"], "workloads": len(results)}, consistency="local", coverage={"whole_system": False})
        observations[run_name] = observation_id
        estimates[run_name] = estimate_id

    for run_name in ("all-strategies", "reindex-0001"):
        run = load(ROOT / "evidence/runs" / run_name / "run.json")
        observation_id = f"observation:pgkg-t01:{run_name}"
        activity_id = f"activity:pgkg-t01:actual:{run_name}"
        tg.record([
            obj("Excitation", activity_id, {"kind": "all-strategy-and-empty-fallback" if run_name == "all-strategies" else "old-index-reindex-contrast"}),
            obj("Observation", observation_id, {"projection": run_name, "valid": run["valid"], "values": load(ROOT / "evidence/runs" / run_name / "results.json"), "multipage": run.get("multipage")}),
        ], [
            rel("generated_by", observation_id, activity_id),
            rel("derived_from", observation_id, evidence[f"runs/{run_name}/run.json"]["id"]),
            rel("derived_from", observation_id, evidence[f"runs/{run_name}/results.json"]["id"]),
        ], metadata={"operation": "pgkg_t01_auxiliary_observation", "run": run_name})
        observations[run_name] = observation_id

    trace_observations = {}
    for trace_name in ("base-sigma", "additional-cases", "turkish-db"):
        summary = load(ROOT / "evidence/traces" / trace_name / "trace-summary.json")
        observation_id = f"observation:pgkg-t01:trace:{trace_name}"
        activity_id = f"activity:pgkg-t01:trace:{trace_name}"
        tg.record([
            obj("Excitation", activity_id, {"kind": "bounded-frida-and-regex-debug-observer"}),
            obj("Observation", observation_id, {"projection": "registered function transitions, key bytes and filter verdicts", "valid": summary["valid"], "summary": summary, "results": load(ROOT / "evidence/traces" / trace_name / "results.json")}),
        ], [
            rel("generated_by", observation_id, activity_id),
            rel("derived_from", observation_id, evidence[f"traces/{trace_name}/trace.jsonl"]["id"]),
            rel("derived_from", observation_id, evidence[f"traces/{trace_name}/trace-summary.json"]["id"]),
        ], metadata={"operation": "pgkg_t01_trace_observation", "trace": trace_name})
        trace_observations[trace_name] = observation_id

    assessments = {}
    for name, claim_id in prereg["predictions"].items():
        result = evaluation["predictions"][name]
        assessment_id = f"assessment:pgkg-t01:{name}:k1"
        evidence_ids = [observations[key] for key in observations]
        if name.startswith("sigma") or name == "history-fb1a-boundary":
            evidence_ids.append(trace_observations["base-sigma"])
        if name == "cf-0001-turkish-column" or name == "cf-0001-not-universal":
            evidence_ids.append(trace_observations["additional-cases"])
        tg.assess(assessment_id, claim_id, status=result["status"], scope=evaluation["scope"], evidence_ids=evidence_ids, model={"frozen_oracle_result": result, "prediction_modified_after_observation": False})
        assessments[name] = assessment_id
    knowledge = "knowledge:pgkg-t01:k1"
    tg.new_knowledge_version(knowledge, list(assessments.values()), reason="Frozen ICU, sigma, CF 6454 and historical-boundary predictions evaluated on valid evidence; failed harness attempts remain separate.")

    history = load(ROOT / "history-dependencies.json")
    history_assessments = []
    for index, entry in enumerate(history["entries"]):
        claim_id = f"claim:pgkg-t01:history:{index:02d}:v1"
        assessment_id = f"assessment:pgkg-t01:history:{index:02d}:k1"
        revision = entry["revision"]
        evidence_path = f"history/{revision}.txt" if revision.startswith(("6", "9", "b", "f")) and len(revision) == 40 else "history/pg18-reindex.json"
        if evidence_path not in evidence:
            evidence_path = "analysis/history-dependencies.json"
        objects = [obj("ClaimVersion", claim_id, {"statement": entry["required_property"], "consumer": entry["consumer"], "revision": revision, "prediction": False, "regression_test": entry["regression_test"]})]
        relations = [rel("depends_on", claim_id, rules["transform"]), rel("derived_from", claim_id, evidence[evidence_path]["id"])]
        if revision == "935f6666502250abde8615bc7805a6e5aa05a066":
            relations.append(rel("depends_on", claim_id, rules["equality"]))
        elif revision.startswith("CF6454-v10-0002"):
            relations.append(rel("depends_on", claim_id, rules["boundaries"]))
        elif revision.startswith("CF6454"):
            relations.append(rel("depends_on", claim_id, rules["lowercase"]))
        elif revision.startswith(("3", "6", "9", "1")):
            relations.append(rel("depends_on", claim_id, rules["regex"]))
        else:
            relations.append(rel("depends_on", claim_id, rules["lowercase"]))
        tg.record(objects, relations, metadata={"operation": "pgkg_t01_history_claim", "revision": revision})
        status = "proved_under" if revision.startswith("fb1a") else "supported_in"
        support = [observations["history-before"], observations["history-after"]] if status == "proved_under" else [evidence[evidence_path]["id"]]
        tg.assess(assessment_id, claim_id, status=status, scope={"revision": revision, "universal_runtime_proof": False}, evidence_ids=support)
        history_assessments.append(assessment_id)
    tg.new_knowledge_version("knowledge:pgkg-t01:k2", [*assessments.values(), *history_assessments], previous_id=knowledge, reason="Registered historical obligations and their regression consumers; static support is not promoted to universal runtime proof.")

    warning = tg.recheck_set(changes["fb1a"])
    dump(PROJECT / "demo/t01-recheck-fb1a.json", warning)
    report = {
        "schema": "pgkg-t01-finalization-v1", "evaluation_valid": evaluation["valid"],
        "observations": observations, "trace_observations": trace_observations,
        "state_estimates": estimates, "assessments": assessments, "history_assessments": history_assessments,
        "knowledge": "knowledge:pgkg-t01:k2", "changes": changes,
        "recheck_claims": len(warning["claims"]),
        "head": tg.store.verify()["head"], "store_summary": tg.store.summary(),
        "automatic_open_world_discovery": False,
    }
    dump(ROOT / "finalization.json", report)
    dump(PROJECT / "demo/t01-timegraph.json", tg.store.export())
    print(json.dumps({"head": report["head"], "commits": report["store_summary"]["commits"], "objects": report["store_summary"]["objects"], "assessments": len(assessments) + len(history_assessments), "recheck_claims": len(warning["claims"])}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
