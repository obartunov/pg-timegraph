"""Semantic-first D05 preregistration, observation import and assessment."""
from __future__ import annotations

import hashlib
import json
import platform
import shutil
import subprocess
from pathlib import Path
from typing import Any

from ..core import TimeGraph, obj, object_id, rel
from .postgresql import configuration_from_pg_settings

EXPERIMENT = "PGKG-D05"
PREDICTIONS = ("unique-semantics", "unique-wait-and-negative-control")
SOURCE_DOCS = ("doc/src/sgml/ddl.sgml", "doc/src/sgml/ref/create_table.sgml")


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _media_type(path: Path) -> str:
    if path.suffix == ".json":
        return "application/json"
    if path.suffix in {".py", ".js", ".sql", ".sgml", ".conf", ".log", ".stdout", ".stderr"}:
        return "text/plain"
    return "application/octet-stream"


def _evidence(relative: str, path: Path) -> dict[str, Any]:
    return obj("Evidence", object_id("evidence-pgkg-d05", [relative, sha256(path)]), {
        "path": relative, "sha256": sha256(path), "size": path.stat().st_size,
        "media_type": _media_type(path), "experiment": EXPERIMENT,
    })


def prepare_evidence(root: Path, install: Path, source: Path) -> dict[str, Any]:
    evidence = root / "evidence"
    if evidence.exists():
        raise RuntimeError("D05 evidence already exists")
    protocol = _load(root / "protocol.json")
    pool = _load(root / "symbol_pool.json")
    binary = install / "bin/postgres"
    version = subprocess.check_output([str(binary), "--version"], text=True).strip()
    if version != protocol["source"]["version"]:
        raise ValueError("server version differs from the protocol")
    for name in ("*.py", "*.js"):
        for path in sorted(root.glob(name)):
            target = evidence / "protocol" / path.name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
    for name in ("protocol.json", "symbol_pool.json"):
        shutil.copyfile(root / name, evidence / "protocol" / name)
    shutil.copyfile(Path(__file__), evidence / "protocol/pgkg_d05_adapter.py")
    for relative in SOURCE_DOCS:
        target = evidence / "source" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / relative, target)
    packaged = evidence / "build/postgres"
    packaged.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(binary, packaged)
    build = {
        "schema": "pgkg-d05-build-v1", "version": version,
        "source_commit": protocol["source"]["commit"], "machine": platform.machine(),
        "configure": ["--prefix=/tmp/tg-pg-install", "--without-readline", "--without-zlib", "--without-icu", "--enable-debug", "--enable-cassert"],
        "cflags": "-O0 -g -fno-omit-frame-pointer -fno-inline",
        "compiler": subprocess.check_output(["gcc", "--version"], text=True).splitlines()[0],
        "binary": {"path": "build/postgres", "sha256": sha256(packaged), "build_id": pool["build_id"], "size": packaged.stat().st_size},
    }
    _write(evidence / "build/build.json", build)
    host = {"schema": "pgkg-d05-host-v1", "platform": platform.platform(), "python": platform.python_version(),
            "limitations": ["One virtual host and exact build; no cross-version or production generalization."]}
    _write(evidence / "host.json", host)
    return {"protocol": protocol, "pool": pool, "build": build, "host": host}


def preregister(tg: TimeGraph, root: str | Path, install: str | Path, source: str | Path) -> dict[str, Any]:
    root = Path(root).resolve()
    prepared = prepare_evidence(root, Path(install), Path(source))
    evidence_root = root / "evidence"
    evidence = {}
    for path in sorted(item for item in evidence_root.rglob("*") if item.is_file()):
        relative = path.relative_to(evidence_root).as_posix()
        evidence[relative] = _evidence(relative, path)
    protocol = prepared["protocol"]
    pool = prepared["pool"]
    commit = protocol["source"]["commit"]
    source_id = f"source:postgresql:{commit}"
    build_id = f"build:{prepared['build']['binary']['sha256']}"
    model_id = "structure:pgkg-d05:broad-symbol-pool:v1"
    obligation_id = "obligation:pgkg-d05:unique-concurrent:v1"
    documented_claim = "claim:pgkg-d05:documented-unique:v1"
    objects = list(evidence.values())
    objects.extend([
        obj("SourceRevision", source_id, {"repository": protocol["source"]["repository"], "commit": commit,
                                           "version": protocol["source"]["version"], "scope": "Exact source archive used for the intact build."}),
        obj("BuildArtifact", build_id, {**prepared["build"], "scope": "Exact intact executable for all D05 runs."}),
        obj("StructuralModel", model_id, {
            "status": "broad-candidate-pool-not-a-mechanism", "target_count": pool["target_count"],
            "selection": pool["selection"], "targets": pool["targets"],
            "limitations": pool["limitations"] + ["No target is designated as the UNIQUE mechanism before observation."],
        }),
        obj("ObligationCandidate", obligation_id, {**protocol["obligation"], "external_oracle": protocol["external_oracle"]}),
        obj("ClaimVersion", documented_claim, {"statement": protocol["external_oracle"]["statement"],
                                                "quantifier": "documented-constraint-semantics", "prediction": False}),
    ])
    relations = [
        rel("built_from", build_id, source_id), rel("models", model_id, build_id),
        rel("derived_from", model_id, evidence["protocol/symbol_pool.json"]["id"]),
        rel("derived_from", build_id, evidence["build/build.json"]["id"]),
        rel("derived_from", build_id, evidence["build/postgres"]["id"]),
        rel("applies_to", obligation_id, source_id), rel("depends_on", obligation_id, model_id),
        rel("applies_to", documented_claim, source_id),
        rel("derived_from", documented_claim, evidence["source/doc/src/sgml/ddl.sgml"]["id"]),
        rel("derived_from", documented_claim, evidence["source/doc/src/sgml/ref/create_table.sgml"]["id"]),
    ]
    tg.record(objects, relations, metadata={"operation": "pgkg_d05_preregister_identity", "mechanism_named": False})

    planned_workloads = {}
    planned_config = "config:pgkg-d05:fixed:planned"
    objects = [obj("ConfigurationState", planned_config, {"stage": "planned", "adapter": "postgresql",
        "entries": {key: {"value": value, "provenance": {"source": "protocol"}} for key, value in protocol["fixed_configuration"].items()}})]
    relations = []
    for name, values in protocol["workloads"].items():
        identifier = f"activity:pgkg-d05:{name}:planned"
        planned_workloads[name] = identifier
        objects.append(obj("Excitation", identifier, {"stage": "planned", "kind": "synchronized-concurrent-insert" if values["first_insert_sql"] else "sequential-duplicate-insert", "workload": name, **values}))
        relations.append(rel("uses", identifier, planned_config))
    tg.record(objects, relations, metadata={"operation": "pgkg_d05_preregister_excitation"})
    tg.assess("assessment:pgkg-d05:documented-unique:k0", documented_claim, status="supported_in",
              scope={"source": source_id, "runtime_assessment": False},
              evidence_ids=[evidence["source/doc/src/sgml/ddl.sgml"]["id"], evidence["source/doc/src/sgml/ref/create_table.sgml"]["id"]])
    tg.new_knowledge_version("knowledge:pgkg-d05:k0", ["assessment:pgkg-d05:documented-unique:k0"],
                             reason="Semantic UNIQUE obligation registered without an internal mechanism; runtime predictions remain unassessed.")

    prediction_ids = {}
    objects = []
    relations = []
    for name in PREDICTIONS:
        oracle = protocol["predictions"][name]
        identifier = f"claim:pgkg-d05:prediction:{name}:v1"
        prediction_ids[name] = identifier
        objects.append(obj("ClaimVersion", identifier, {"statement": oracle["statement"], "prediction": True,
            "preregistered": True, "quantifier": "scoped-semantic-prediction",
            "oracle": {key: value for key, value in oracle.items() if key != "statement"},
            "observations_used_at_registration": 0, "mechanism_named": False}))
        relations.extend([rel("depends_on", identifier, obligation_id), rel("depends_on", identifier, model_id),
                          rel("applies_to", identifier, build_id), rel("derived_from", identifier, evidence["protocol/protocol.json"]["id"])])
        for activity in planned_workloads.values():
            relations.append(rel("uses", identifier, activity))
    tg.record(objects, relations, metadata={"operation": "pgkg_d05_preregister_predictions", "runtime_observations_recorded": 0})
    verification = tg.store.verify()
    result = {
        "schema": "pgkg-d05-preregistration-v1", "source": source_id,
        "build": {"id": build_id, "binary_sha256": prepared["build"]["binary"]["sha256"]},
        "model": model_id, "obligation": obligation_id, "documented_claim": documented_claim,
        "knowledge": "knowledge:pgkg-d05:k0", "knowledge_assessment": "assessment:pgkg-d05:documented-unique:k0",
        "planned_configuration": planned_config, "planned_workloads": planned_workloads, "predictions": prediction_ids,
        "evidence": {key: item["id"] for key, item in evidence.items()},
        "protocol_sha256": sha256(root / "protocol.json"), "symbol_pool_sha256": sha256(root / "symbol_pool.json"),
        "head": verification["head"], "commit_seq": verification["commits"], "store_summary": tg.store.summary(),
    }
    _write(root / "preregistration.json", result)
    return result


def import_observations(tg: TimeGraph, root: str | Path, prereg: dict[str, Any]) -> dict[str, Any]:
    root = Path(root).resolve()
    protocol = _load(root / "protocol.json")
    registration_path = root / "collection-registration.json"
    registration = _load(registration_path) if registration_path.is_file() else prereg
    if tg.store.verify()["head"] != registration["head"]:
        raise ValueError("TimeGraph changed after preregistration/harness registration")
    evidence_root = root / "evidence"
    observations = {}
    estimates = {}
    for planned in protocol["run_order"]:
        run_id = planned["run_id"]
        run_dir = evidence_root / "runs" / run_id
        run = _load(run_dir / "run.json")
        if run["run_id"] != run_id or run["build"]["sha256"] != prereg["build"]["binary_sha256"]:
            raise ValueError(f"run identity mismatch: {run_id}")
        run_evidence = []
        for path in sorted(item for item in run_dir.rglob("*") if item.is_file()):
            relative = path.relative_to(evidence_root).as_posix()
            run_evidence.append((relative, _evidence(relative, path)))
        loaded_id = f"loaded:pgkg-d05:{run_id}"
        activity_id = f"activity:pgkg-d05:{run_id}"
        config_observation_id = f"observation:pgkg-d05:{run_id}:configuration"
        runtime_observation_id = f"observation:pgkg-d05:{run_id}:runtime"
        settings = _load(run_dir / "pg_settings-before.json")
        config = configuration_from_pg_settings(settings, context={"run_id": run_id, "position": "before-workload"}, state_id=f"config:pgkg-d05:{run_id}:effective")
        objects = [item for _, item in run_evidence]
        objects.extend([
            obj("LoadedImage", loaded_id, {**run["loaded_image"], "run_id": run_id, "scope": "postmaster identity; second backend only was instrumented"}),
            obj("Excitation", activity_id, {"kind": "synchronized-concurrent-insert" if run["workload"] != "sequential-duplicate" else "sequential-duplicate-insert", "run_id": run_id, "workload": run["workload"], "second_insert": run["second_insert"], "wait_guard": run["wait_guard"], "completed_before_first_commit": run["completed_before_first_commit"]}),
            obj("Observation", config_observation_id, {"projection": "postgresql-effective-settings", "observer": {"kind": "pg_settings"}, "consistency": "local", "values": {"row_count": len(settings)}}),
            config,
            obj("Observation", runtime_observation_id, {
                "projection": "constraint-result-causal-order-and-broad-activation",
                "observer": {"kind": "SQLSTATE/final rows plus pg_stat_activity and broad Frida entry/exit"},
                "interval": run["interval"], "consistency": "local-causal-order", "valid": run["valid"],
                "validity_checks": run["validity_checks"], "errors": run["errors"],
                "values": {"result": run["result"], "final_rows": run["final_rows"], "wait_guard": run["wait_guard"], "completed_before_first_commit": run["completed_before_first_commit"], "trace": run["trace"]},
                "limitations": ["Activation counts are descriptive and do not establish necessity.", "Trace covers the registered pool in the second backend only."],
            }),
        ])
        evidence_by_name = {relative: item["id"] for relative, item in run_evidence}
        prefix = f"runs/{run_id}/"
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
        tg.record(objects, relations, metadata={"operation": "pgkg_d05_observation", "run_id": run_id, "workload": run["workload"]})
        estimate_id = f"state-estimate:pgkg-d05:{run_id}"
        tg.derive_state_estimate(estimate_id, [config_observation_id, runtime_observation_id],
            {"valid": run["valid"], "workload": run["workload"], "wait_guard": run["wait_guard"], "trace_entries": run["trace"]["entry_count"]},
            consistency="local", coverage={"whole_system": False, "note": "Local causal sequence, not an atomic global cut."})
        observations[run_id] = {"configuration": config_observation_id, "runtime": runtime_observation_id}
        estimates[run_id] = estimate_id
    return {"observations": observations, "state_estimates": estimates}


def assess_predictions(tg: TimeGraph, root: str | Path, prereg: dict[str, Any], imported: dict[str, Any], evaluation: dict[str, Any]) -> dict[str, Any]:
    protocol = _load(Path(root) / "protocol.json")
    runtime = [item["runtime"] for item in imported["observations"].values()]
    assessments = {}
    for name in PREDICTIONS:
        result = evaluation["predictions"][name]
        identifier = f"assessment:pgkg-d05:{name}:k1"
        assessments[name] = identifier
        tg.assess(identifier, prereg["predictions"][name], status=result["status"],
                  scope={"build": prereg["build"], "matrix": protocol["run_order"], "oracle": protocol["predictions"][name], "generalization": "none beyond exact semantic-first scope"},
                  evidence_ids=[*runtime, prereg["evidence"]["protocol/protocol.json"], prereg["evidence"]["protocol/symbol_pool.json"]],
                  model={"frozen_oracle_result": result, "prediction_modified_after_observation": False})
    knowledge = "knowledge:pgkg-d05:k1"
    tg.new_knowledge_version(knowledge, [prereg["knowledge_assessment"], *assessments.values()], previous_id=prereg["knowledge"],
                             reason="UNIQUE semantics and causal controls assessed before internal mechanism formulation.")
    return {"assessments": assessments, "knowledge": knowledge}


def verify_evidence(tg: TimeGraph, root: str | Path) -> dict[str, Any]:
    root = Path(root).resolve()
    checked, missing, mismatched, alternate_checked = [], [], [], []
    for item in tg.store.objects("Evidence"):
        payload = item["payload"]
        if payload.get("experiment") != EXPERIMENT:
            continue
        path = root / "evidence" / payload["path"]
        alternate = root / "evidence/alternate-versions" / payload["sha256"] / Path(payload["path"]).name
        if path.is_file() and sha256(path) == payload["sha256"]:
            checked.append(payload["path"])
        elif alternate.is_file() and sha256(alternate) == payload["sha256"]:
            checked.append(payload["path"])
            alternate_checked.append({"path": payload["path"], "sha256": payload["sha256"],
                                      "alternate": alternate.relative_to(root / "evidence").as_posix()})
        elif not path.is_file():
            missing.append(payload["path"])
        else:
            mismatched.append(payload["path"])
    return {"valid": not missing and not mismatched, "checked": len(checked),
            "alternate_checked": alternate_checked, "missing": missing, "mismatched": mismatched}
