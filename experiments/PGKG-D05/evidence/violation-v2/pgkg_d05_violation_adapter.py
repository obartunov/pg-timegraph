"""D05-V1 mutant observation import and scoped necessity assessment."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core import TimeGraph, obj, rel
from .pgkg_d05 import _evidence, _load
from .postgresql import configuration_from_pg_settings


def import_observations(tg: TimeGraph, root: str | Path, prereg: dict[str, Any]) -> dict[str, Any]:
    root = Path(root).resolve()
    protocol = _load(root / "violation-protocol.json")
    registration_path = root / "violation-collection-registration.json"
    registration = _load(registration_path) if registration_path.is_file() else prereg
    if tg.store.verify()["head"] != registration["head"]:
        raise ValueError("TimeGraph changed after violation/harness preregistration")
    evidence_root = root / "evidence"
    observations = {}
    estimates = {}
    for planned in protocol["run_order"]:
        run_id = planned["run_id"]
        run_dir = evidence_root / "violation-runs" / run_id
        run = _load(run_dir / "run.json")
        if run["run_id"] != run_id or run["build_name"] != "mutant" or run["build"]["sha256"] != prereg["build"]["binary_sha256"]:
            raise ValueError(f"mutant run identity mismatch: {run_id}")
        run_evidence = []
        for path in sorted(item for item in run_dir.rglob("*") if item.is_file()):
            relative = path.relative_to(evidence_root).as_posix()
            run_evidence.append((relative, _evidence(relative, path)))
        loaded_id = f"loaded:pgkg-d05:mutant:{run_id}"
        activity_id = f"activity:pgkg-d05:mutant:{run_id}"
        config_observation_id = f"observation:pgkg-d05:mutant:{run_id}:configuration"
        runtime_observation_id = f"observation:pgkg-d05:mutant:{run_id}:runtime"
        settings = _load(run_dir / "pg_settings-before.json")
        config = configuration_from_pg_settings(settings, context={"run_id": run_id, "position": "before-workload"},
                                                state_id=f"config:pgkg-d05:mutant:{run_id}:effective")
        objects = [item for _, item in run_evidence]
        objects.extend([
            obj("LoadedImage", loaded_id, {**run["loaded_image"], "run_id": run_id,
                "scope": "postmaster identity; second backend only was instrumented"}),
            obj("Excitation", activity_id, {"kind": "synchronized-concurrent-insert" if run["workload"] != "sequential-duplicate" else "sequential-duplicate-insert",
                "run_id": run_id, "build": "mutant", "workload": run["workload"], "second_insert": run["second_insert"],
                "wait_guard": run["wait_guard"], "completed_before_first_commit": run["completed_before_first_commit"]}),
            obj("Observation", config_observation_id, {"projection": "postgresql-effective-settings",
                "observer": {"kind": "pg_settings"}, "consistency": "local", "values": {"row_count": len(settings)}}),
            config,
            obj("Observation", runtime_observation_id, {
                "projection": "synthetic-violation-result-causal-order-and-broad-activation",
                "observer": {"kind": "SQLSTATE/final rows plus pg_stat_activity and broad Frida entry/exit"},
                "interval": run["interval"], "consistency": "local-causal-order", "valid": run["valid"],
                "validity_checks": run["validity_checks"], "errors": run["errors"],
                "values": {"result": run["result"], "final_rows": run["final_rows"], "wait_guard": run["wait_guard"],
                           "completed_before_first_commit": run["completed_before_first_commit"], "trace": run["trace"]},
                "limitations": ["A crash is not a SQL-semantic violation.", "Activation counts establish mutation shape, not necessity by themselves.",
                                "Trace covers the registered pool in the second backend only."],
            }),
        ])
        evidence_by_name = {relative: item["id"] for relative, item in run_evidence}
        prefix = f"violation-runs/{run_id}/"
        relations = [
            rel("loads", loaded_id, prereg["build"]["id"]), rel("uses", activity_id, loaded_id), rel("uses", activity_id, config["id"]),
            rel("derived_from", activity_id, prereg["planned_workloads"][run["workload"]], {"stage": "instantiates"}),
            rel("derived_from", config["id"], prereg["planned_configuration"], {"stage": "effective-not-planned"}),
            rel("generated_by", runtime_observation_id, activity_id), rel("observes", runtime_observation_id, loaded_id),
            rel("observes", config_observation_id, loaded_id), rel("derived_from", config["id"], config_observation_id),
            rel("derived_from", config["id"], evidence_by_name[prefix + "pg_settings-before.json"]),
        ]
        for relative, identifier in evidence_by_name.items():
            relations.append(rel("derived_from", runtime_observation_id, identifier, {"artifact": relative[len(prefix):]}))
        tg.record(objects, relations, metadata={"operation": "pgkg_d05_violation_observation", "run_id": run_id})
        estimate_id = f"state-estimate:pgkg-d05:mutant:{run_id}"
        tg.derive_state_estimate(estimate_id, [config_observation_id, runtime_observation_id],
            {"valid": run["valid"], "workload": run["workload"], "wait_guard": run["wait_guard"],
             "trace_entries": run["trace"]["entry_count"]}, consistency="local",
            coverage={"whole_system": False, "note": "Local causal sequence, not an atomic global cut."})
        observations[run_id] = {"configuration": config_observation_id, "runtime": runtime_observation_id}
        estimates[run_id] = estimate_id
    return {"observations": observations, "state_estimates": estimates}


def assess_predictions(tg: TimeGraph, root: str | Path, prereg: dict[str, Any], imported: dict[str, Any],
                       evaluation: dict[str, Any], semantic_report: dict[str, Any]) -> dict[str, Any]:
    protocol = _load(Path(root) / "violation-protocol.json")
    intact_runtime = [item["runtime"] for item in semantic_report["import"]["observations"].values()]
    mutant_runtime = [item["runtime"] for item in imported["observations"].values()]
    runtime = [*intact_runtime, *mutant_runtime]
    protocol_evidence = prereg.get("protocol_evidence", "violation/violation-protocol.json")
    patch_evidence = prereg.get("patch_evidence", "violation/skip-postwait-unique-recheck.patch")
    source_evidence = prereg.get("mutant_source_evidence") or next(key for key in prereg["evidence"] if key.startswith("source/mutant/"))
    common = [prereg["evidence"][protocol_evidence], prereg["evidence"][patch_evidence],
              prereg["evidence"][source_evidence]]
    assessments = {}
    for name, result in evaluation["predictions"].items():
        identifier = f"assessment:pgkg-d05:violation:{name}:k3"
        assessments[name] = identifier
        tg.assess(identifier, prereg["predictions"][name], status=result["status"],
                  scope={"build": prereg["build"], "matrix": protocol["run_order"],
                         "intact_semantic_head": protocol["intact_semantic_head"],
                         "oracle": protocol["predictions"][name], "generalization": "none beyond exact synthetic-violation scope"},
                  evidence_ids=[*runtime, *common],
                  model={"frozen_oracle_result": result, "prediction_modified_after_mutant_observation": False})
    candidate_assessment = "assessment:pgkg-d05:postwait-unique-recheck:k3"
    tg.assess(candidate_assessment, prereg["candidate_claim"], status=evaluation["candidate_necessity"]["status"],
              scope={"intact_build": semantic_report["preregistration"]["build"], "mutant_build": prereg["build"],
                     "rule": protocol["candidate_necessity_rule"], "generalization": "none; not a universal proof"},
              evidence_ids=[*runtime, *common, semantic_report["preregistration"]["evidence"]["protocol/symbol_pool.json"]],
              model={"frozen_oracle_result": evaluation["candidate_necessity"],
                     "activation_alone_is_necessity": False, "synthetic_violation": True})
    prior = [semantic_report["preregistration"]["knowledge_assessment"], *semantic_report["knowledge"]["assessments"].values()]
    knowledge = "knowledge:pgkg-d05:k3"
    tg.new_knowledge_version(knowledge, [*prior, *assessments.values(), candidate_assessment],
                             previous_id=prereg["prior_knowledge"],
                             reason="Post-wait UNIQUE recheck candidate assessed with shape-preserving synthetic violation and intact/negative controls.")
    return {"assessments": assessments, "candidate_assessment": candidate_assessment, "knowledge": knowledge}
