"""Preregister and assess the exact-build PostgreSQL bgwriter prediction experiment."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
from pathlib import Path
from typing import Any

from ..core import TimeGraph, obj, object_id, rel
from .postgresql import configuration_artifact_from_file, configuration_from_pg_settings

EXPERIMENT = "PGKG-B03"
PREDICTIONS = (
    "hot-reuse-write-amplification",
    "high-churn-mechanism",
    "high-churn-foreground",
    "maxwritten-diagnostic",
)
SOURCE_FILES = (
    "src/backend/storage/buffer/bufmgr.c",
    "src/backend/storage/buffer/freelist.c",
    "src/backend/catalog/system_views.sql",
)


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
    if path.suffix in {".c", ".h", ".sql", ".txt", ".conf", ".log", ".stdout", ".stderr"}:
        return "text/plain"
    return "application/octet-stream"


def _evidence(relative: str, path: Path) -> dict[str, Any]:
    return obj("Evidence", object_id("evidence-pgkg-b03", [relative, sha256(path)]), {
        "path": relative,
        "sha256": sha256(path),
        "size": path.stat().st_size,
        "media_type": _media_type(path),
        "experiment": EXPERIMENT,
    })


def _build_id(binary: Path) -> str | None:
    output = subprocess.check_output(["readelf", "-n", str(binary)], text=True)
    for line in output.splitlines():
        if "Build ID:" in line:
            return line.split("Build ID:", 1)[1].strip()
    return None


def prepare_evidence(root: Path, install: Path, source: Path) -> dict[str, Any]:
    """Package immutable pre-workload inputs; this starts no PostgreSQL server."""
    evidence = root / "evidence"
    protocol = _load(root / "protocol.json")
    binary = install / "bin/postgres"
    packaged_binary = evidence / "build/postgres"
    packaged_binary.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(binary, packaged_binary)
    commit = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
    tree = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD^{tree}"], text=True).strip()
    if commit != protocol["source"]["commit"]:
        raise ValueError("source commit differs from the frozen protocol")
    version = subprocess.check_output([str(binary), "--version"], text=True).strip()
    if version != protocol["source"]["expected_version"]:
        raise ValueError("server version differs from the frozen protocol")
    for relative in SOURCE_FILES:
        target = evidence / "source" / Path(relative).name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / relative, target)
    for source_file in sorted(root.glob("*.py")):
        target = evidence / "protocol" / source_file.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source_file, target)
    shutil.copyfile(root / "protocol.json", evidence / "protocol/protocol.json")
    old_build = root.parent / "PGKG-B02/evidence/build/build.json"
    old_sha = _load(old_build)["binary"]["sha256"] if old_build.is_file() else None
    build = {
        "schema": "pgkg-b03-build-v1",
        "version": version,
        "source_commit": commit,
        "source_tree": tree,
        "configure": [
            "--prefix=/tmp/tg-pg-install", "--without-readline", "--without-zlib",
            "--without-icu", "--enable-debug", "--enable-cassert",
        ],
        "cflags": "-O0 -g -fno-omit-frame-pointer -fno-inline",
        "compiler": subprocess.check_output(["gcc", "--version"], text=True).splitlines()[0],
        "machine": platform.machine(),
        "binary": {
            "path": "build/postgres", "sha256": sha256(packaged_binary),
            "build_id": _build_id(packaged_binary), "size": packaged_binary.stat().st_size,
        },
        "b02_binary_sha256": old_sha,
        "byte_identical_to_b02": old_sha == sha256(packaged_binary),
        "note": "Same source revision and configure flags as B02; a distinct hash is a distinct BuildArtifact, not silently treated as the B02 binary.",
    }
    _write(evidence / "build/build.json", build)
    host = {
        "schema": "pgkg-b03-host-v1",
        "platform": platform.platform(),
        "uname": list(platform.uname()),
        "python": platform.python_version(),
        "cpu_count": os.cpu_count(),
        "memory_bytes": next((int(line.split()[1]) * 1024 for line in Path("/proc/meminfo").read_text().splitlines() if line.startswith("MemTotal:")), None),
        "root_mount": next((line.strip() for line in Path("/proc/mounts").read_text().splitlines() if " / " in line), None),
        "vdb_rotational": Path("/sys/block/vdb/queue/rotational").read_text().strip() if Path("/sys/block/vdb/queue/rotational").exists() else None,
        "vdb_scheduler": Path("/sys/block/vdb/queue/scheduler").read_text().strip() if Path("/sys/block/vdb/queue/scheduler").exists() else None,
        "limitations": ["Virtual host storage and two CPUs; no cross-host or production-general claim."],
    }
    _write(evidence / "host.json", host)
    return {"build": build, "host": host, "protocol": protocol}


def preregister(tg: TimeGraph, root: str | Path, install: str | Path, source: str | Path) -> dict[str, Any]:
    root = Path(root).resolve()
    prepared = prepare_evidence(root, Path(install), Path(source))
    evidence_root = root / "evidence"
    evidence: dict[str, dict[str, Any]] = {}
    for path in sorted(item for item in evidence_root.rglob("*") if item.is_file()):
        relative = path.relative_to(evidence_root).as_posix()
        evidence[relative] = _evidence(relative, path)
    build_info = prepared["build"]
    protocol = prepared["protocol"]
    commit = build_info["source_commit"]
    binary_sha = build_info["binary"]["sha256"]
    source_id = f"source:postgresql:{commit}"
    build_id = f"build:{binary_sha}"
    model_id = "structure:pgkg-b03:bgwriter-dynamics:v1"
    structural_claim = "claim:pgkg-b03:bgwriter-code-paths:v1"
    objects = list(evidence.values())
    if tg.store.get(source_id) is None:
        objects.append(obj("SourceRevision", source_id, {
            "repository": protocol["source"]["repository"], "branch": "master",
            "commit": commit, "tree": build_info["source_tree"], "version": build_info["version"],
            "scope": "Exact official PostgreSQL source revision used for the B03 build.",
        }))
    objects.extend([
        obj("BuildArtifact", build_id, {**build_info, "scope": "Exact executable planned for every B03 run."}),
        obj("StructuralModel", model_id, {
            "status": "manual-dynamic-candidate",
            "source_commit": commit,
            "build_sha256": binary_sha,
            "nodes": ["background cleaning", "clean victim buffers", "backend eviction write", "foreground latency", "page re-dirtying", "write amplification"],
            "candidate_edges": [
                ["aggressive bgwriter", "background cleaning", "+"],
                ["background cleaning", "backend eviction write", "-"],
                ["backend eviction write", "foreground latency", "+"],
                ["background cleaning", "page re-dirtying", "premature-write candidate"],
                ["page re-dirtying", "write amplification", "+"],
            ],
            "limitations": [
                "Source inspection establishes code paths, not the sign or magnitude of a workload result.",
                "The graph is manually scoped to bgwriter and buffer replacement; it is not open-world discovery.",
                "Latency additionally depends on WAL, CPU, concurrency and storage state.",
            ],
        }),
        obj("ClaimVersion", structural_claim, {
            "statement": "The exact source contains a background dirty-buffer cleaning path, allocation-driven bgwriter wakeup, and a backend FlushBuffer path for dirty victim buffers.",
            "quantifier": "source-structural-candidate",
            "automatic_open_world_discovery": False,
        }),
    ])
    relations = [
        rel("built_from", build_id, source_id, {"commit": commit}),
        rel("models", model_id, source_id),
        rel("derived_from", model_id, build_id),
        rel("derived_from", model_id, evidence["source/bufmgr.c"]["id"]),
        rel("derived_from", model_id, evidence["source/freelist.c"]["id"]),
        rel("applies_to", structural_claim, source_id),
        rel("depends_on", structural_claim, model_id),
        rel("derived_from", build_id, evidence["build/build.json"]["id"]),
        rel("derived_from", build_id, evidence["build/postgres"]["id"]),
    ]
    tg.record(objects, relations, metadata={"operation": "pgkg_b03_preregister_identity", "experiment": EXPERIMENT})

    planned_configs: dict[str, str] = {}
    planned_workloads: dict[str, str] = {}
    objects = []
    relations = []
    for name, values in protocol["configurations"].items():
        identifier = f"config:pgkg-b03:{name}:planned"
        planned_configs[name] = identifier
        objects.append(obj("ConfigurationState", identifier, {
            "stage": "planned", "adapter": "postgresql", "entries": {
                **{key: {"value": value, "provenance": {"source": "protocol"}} for key, value in protocol["fixed_configuration"].items()},
                **{key: {"value": value, "provenance": {"source": "protocol"}} for key, value in values.items()},
            },
        }))
    for name, values in protocol["workloads"].items():
        identifier = f"activity:pgkg-b03:{name}:planned"
        planned_workloads[name] = identifier
        objects.append(obj("Excitation", identifier, {
            "stage": "planned", "kind": "pgbench-offered-load-update", **values,
            "clients": protocol["scope"]["clients"], "duration_seconds": protocol["scope"]["duration_seconds"],
        }))
    tg.record(objects, relations, metadata={"operation": "pgkg_b03_preregister_state_and_excitation"})
    tg.assess(
        "assessment:pgkg-b03:bgwriter-code-paths:k0", structural_claim,
        status="supported_in", scope={"source": source_id, "build": build_id},
        evidence_ids=[evidence["source/bufmgr.c"]["id"], evidence["source/freelist.c"]["id"], model_id],
    )
    tg.new_knowledge_version(
        "knowledge:pgkg-b03:k0", ["assessment:pgkg-b03:bgwriter-code-paths:k0"],
        reason="Pre-workload graph: code paths are source-supported; dynamic predictions remain unassessed.",
    )

    prediction_ids: dict[str, str] = {}
    objects = []
    relations = []
    for name in PREDICTIONS:
        oracle = protocol["oracles"][name]
        identifier = f"claim:pgkg-b03:prediction:{name}:v1"
        prediction_ids[name] = identifier
        workload = "hot-reuse" if name.startswith("hot") else "high-churn" if name.startswith("high") else "matrix"
        objects.append(obj("ClaimVersion", identifier, {
            "statement": oracle["statement"],
            "quantifier": oracle["quantifier"],
            "prediction": True,
            "preregistered": True,
            "oracle": {key: value for key, value in oracle.items() if key != "statement"},
            "observations_used_at_registration": 0,
        }))
        relations.extend([
            rel("depends_on", identifier, model_id),
            rel("applies_to", identifier, build_id),
            rel("derived_from", identifier, evidence["protocol/protocol.json"]["id"]),
        ])
        if workload == "matrix":
            for activity in planned_workloads.values():
                relations.append(rel("uses", identifier, activity))
            for config in planned_configs.values():
                relations.append(rel("uses", identifier, config))
        else:
            relations.append(rel("uses", identifier, planned_workloads[workload]))
            for config in planned_configs.values():
                relations.append(rel("uses", identifier, config))
    tg.record(objects, relations, metadata={
        "operation": "pgkg_b03_preregister_predictions",
        "runtime_observations_recorded": 0,
        "predictions": list(prediction_ids.values()),
    })
    verification = tg.store.verify()
    result = {
        "schema": "pgkg-b03-preregistration-v1",
        "source": source_id, "build": build_id, "model": model_id,
        "structural_claim": structural_claim,
        "knowledge": "knowledge:pgkg-b03:k0",
        "knowledge_assessment": "assessment:pgkg-b03:bgwriter-code-paths:k0",
        "planned_configurations": planned_configs,
        "planned_workloads": planned_workloads,
        "predictions": prediction_ids,
        "evidence": {key: item["id"] for key, item in evidence.items()},
        "protocol_sha256": sha256(root / "protocol.json"),
        "head": verification["head"], "commit_seq": verification["commits"],
        "store_summary": tg.store.summary(),
    }
    _write(root / "preregistration.json", result)
    return result


def import_observations(tg: TimeGraph, root: str | Path, prereg: dict[str, Any]) -> dict[str, Any]:
    root = Path(root).resolve()
    evidence_root = root / "evidence"
    protocol = _load(root / "protocol.json")
    current_head = tg.store.verify()["head"]
    if current_head != prereg["head"]:
        raise ValueError("the TimeGraph changed between preregistration and observation import")
    observations: dict[str, dict[str, str]] = {}
    estimates: dict[str, str] = {}
    base_dir = evidence_root / "base"
    base_evidence = []
    for path in sorted(item for item in base_dir.rglob("*") if item.is_file()):
        relative = path.relative_to(evidence_root).as_posix()
        base_evidence.append((relative, _evidence(relative, path)))
    base_observation = "observation:pgkg-b03:base-image"
    tg.record(
        [item for _, item in base_evidence] + [obj("Observation", base_observation, {
            "projection": "clean-base-cluster-and-dataset",
            "observer": {"kind": "initdb, SQL relation-size probe and clean shutdown"},
            "consistency": "local-stopped-image",
            "values": {"manifest": _load(base_dir / "base-manifest.json"), "dataset": _load(base_dir / "base-dataset.json")},
            "limitations": ["The manifest identifies the dataset and procedure, not a byte-level hash of every cluster file."],
        })],
        [rel("observes", base_observation, prereg["build"])] + [
            rel("derived_from", base_observation, item["id"], {"artifact": relative}) for relative, item in base_evidence
        ],
        metadata={"operation": "pgkg_b03_base_observation"},
    )
    for planned_run in protocol["run_order"]:
        run_id = planned_run["run_id"]
        run_dir = evidence_root / "runs" / run_id
        run = _load(run_dir / "run.json")
        if run["run_id"] != run_id or run["build"]["sha256"] != prereg["build"].split(":", 1)[1]:
            raise ValueError(f"run identity mismatch: {run_id}")
        run_evidence = []
        for path in sorted(item for item in run_dir.rglob("*") if item.is_file()):
            relative = path.relative_to(evidence_root).as_posix()
            run_evidence.append((relative, _evidence(relative, path)))
        loaded_id = f"loaded:pgkg-b03:{run_id}"
        activity_id = f"activity:pgkg-b03:{run_id}"
        config_observation_id = f"observation:pgkg-b03:{run_id}:configuration"
        runtime_observation_id = f"observation:pgkg-b03:{run_id}:runtime"
        settings = _load(run_dir / "pg_settings-before.json")
        config = configuration_from_pg_settings(
            settings, context={"run_id": run_id, "position": "before-workload"},
            state_id=f"config:pgkg-b03:{run_id}:effective",
        )
        objects = [item for _, item in run_evidence]
        objects.extend([
            obj("LoadedImage", loaded_id, {
                **run["loaded_image"], "binary_sha256": run["build"]["sha256"], "run_id": run_id,
                "scope": "postmaster executable identity; no instruction-level trace claimed",
            }),
            obj("Excitation", activity_id, {
                "kind": "pgbench-offered-load-update", "run_id": run_id,
                "workload": run["workload"], "configuration": run["configuration"],
                "duration_seconds": protocol["scope"]["duration_seconds"],
                "clients": protocol["scope"]["clients"], "script": run["script"],
            }),
            obj("Observation", config_observation_id, {
                "projection": "postgresql-effective-settings", "observer": {"kind": "pg_catalog.pg_settings probe"},
                "interval": {"position": "before-workload"}, "consistency": "local",
                "causal_position": {"run_id": run_id}, "values": {"row_count": len(settings)},
            }),
            config,
            obj("Observation", runtime_observation_id, {
                "projection": "foreground-latency-buffer-WAL-storage",
                "observer": {"kind": "pgbench plus SQL statistics and /proc/diskstats"},
                "interval": run["interval"], "consistency": "local-before-after",
                "causal_position": {"run_id": run_id, "workload": run["workload"], "configuration": run["configuration"]},
                "valid": run["valid"], "errors": run["errors"], "values": run["metrics"],
                "limitations": [
                    "Offered-load, not matched-TPS; achieved TPS and WAL are observations.",
                    "Short virtual-host pilot; no universal tuning recommendation.",
                    "pg_stat_io and pg_stat_bgwriter deltas do not identify individual page re-dirty events.",
                ],
            }),
        ])
        evidence_by_name = {relative: item["id"] for relative, item in run_evidence}
        prefix = f"runs/{run_id}/"
        relations = [
            rel("loads", loaded_id, prereg["build"]),
            rel("uses", activity_id, loaded_id),
            rel("uses", activity_id, config["id"]),
            rel("derived_from", activity_id, prereg["planned_workloads"][run["workload"]], {"stage": "instantiates"}),
            rel("derived_from", config["id"], prereg["planned_configurations"][run["configuration"]], {"stage": "effective-not-planned"}),
            rel("generated_by", runtime_observation_id, activity_id),
            rel("observes", runtime_observation_id, loaded_id),
            rel("observes", config_observation_id, loaded_id),
            rel("derived_from", config["id"], config_observation_id),
            rel("derived_from", config["id"], evidence_by_name[prefix + "pg_settings-before.json"]),
        ]
        for relative, identifier in evidence_by_name.items():
            relations.append(rel("derived_from", runtime_observation_id, identifier, {"artifact": relative[len(prefix):]}))
        tg.record(objects, relations, metadata={
            "operation": "pgkg_b03_observation", "run_id": run_id,
            "workload": run["workload"], "configuration": run["configuration"],
        })
        estimate_id = f"state-estimate:pgkg-b03:{run_id}"
        tg.derive_state_estimate(
            estimate_id, [config_observation_id, runtime_observation_id],
            {"valid": run["valid"], "disk_utilization": run["metrics"]["disk_utilization"], "workload": run["workload"], "configuration": run["configuration"]},
            consistency="local",
            coverage={"run": run_id, "whole_system": False, "note": "Local configuration and measurement-window estimate, not an atomic global-system cut."},
        )
        observations[run_id] = {"configuration": config_observation_id, "runtime": runtime_observation_id}
        estimates[run_id] = estimate_id
    return {"observations": observations, "state_estimates": estimates, "base_observation": base_observation}


def assess_predictions(tg: TimeGraph, root: str | Path, prereg: dict[str, Any], imported: dict[str, Any], evaluation: dict[str, Any]) -> dict[str, Any]:
    root = Path(root).resolve()
    protocol = _load(root / "protocol.json")
    run_evidence = [item["runtime"] for item in imported["observations"].values()]
    protocol_evidence = prereg["evidence"]["protocol/protocol.json"]
    assessments: dict[str, str] = {}
    for name in PREDICTIONS:
        result = evaluation["predictions"][name]
        identifier = f"assessment:pgkg-b03:{name}:k1"
        assessments[name] = identifier
        tg.assess(
            identifier, prereg["predictions"][name], status=result["status"],
            scope={
                "build": prereg["build"], "host_evidence": prereg["evidence"]["host.json"],
                "matrix": protocol["run_order"], "oracle": protocol["oracles"][name],
                "generalization": "none beyond this registered scope",
            },
            evidence_ids=[*run_evidence, protocol_evidence],
            model={"frozen_oracle_result": result, "prediction_modified_after_observation": False},
        )
    knowledge = "knowledge:pgkg-b03:k1"
    tg.new_knowledge_version(
        knowledge, [prereg["knowledge_assessment"], *assessments.values()], previous_id=prereg["knowledge"],
        reason="Graph-conditioned bgwriter predictions assessed against the completed offered-load matrix; conditional guards and scoped non-generalization retained.",
    )
    return {"assessments": assessments, "knowledge": knowledge}


def verify_evidence(tg: TimeGraph, root: str | Path) -> dict[str, Any]:
    root = Path(root).resolve()
    checked, missing, mismatched = [], [], []
    for item in tg.store.objects("Evidence"):
        payload = item["payload"]
        if payload.get("experiment") != EXPERIMENT:
            continue
        path = root / "evidence" / payload["path"]
        if not path.is_file():
            missing.append(payload["path"])
        elif sha256(path) != payload["sha256"]:
            mismatched.append(payload["path"])
        else:
            checked.append(payload["path"])
    return {"valid": not missing and not mismatched, "checked": len(checked), "missing": missing, "mismatched": mismatched}
