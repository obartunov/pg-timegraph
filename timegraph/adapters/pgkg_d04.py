"""Preregister, import and assess the PGKG-D04 obligation calibration."""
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
from .postgresql import configuration_from_pg_settings

EXPERIMENT = "PGKG-D04"
PREDICTIONS = (
    "activation-conditions",
    "retained-control",
    "invalidated-semantics",
    "obligation-candidate",
)
SOURCE_FILES = (
    "doc/src/sgml/mvcc.sgml",
    "src/backend/executor/README",
    "src/backend/executor/nodeModifyTable.c",
    "src/backend/executor/execMain.c",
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
    if path.suffix in {".c", ".h", ".sql", ".txt", ".conf", ".log", ".stdout", ".stderr", ".sgml", ".patch", ".js", ".py"} or path.name == "README":
        return "text/plain"
    return "application/octet-stream"


def _evidence(relative: str, path: Path) -> dict[str, Any]:
    return obj("Evidence", object_id("evidence-pgkg-d04", [relative, sha256(path)]), {
        "path": relative, "sha256": sha256(path), "size": path.stat().st_size,
        "media_type": _media_type(path), "experiment": EXPERIMENT,
    })


def _build_id(binary: Path) -> str | None:
    output = subprocess.check_output(["readelf", "-n", str(binary)], text=True)
    for line in output.splitlines():
        if "Build ID:" in line:
            return line.split("Build ID:", 1)[1].strip()
    return None


def _git(source: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(source), *args], text=True).strip()


def prepare_evidence(
    root: Path, intact_install: Path, intact_source: Path,
    mutant_install: Path, mutant_source: Path,
) -> dict[str, Any]:
    """Package immutable pre-workload inputs without starting PostgreSQL."""
    evidence = root / "evidence"
    if evidence.exists():
        raise RuntimeError("D04 evidence already exists; refusing to rewrite preregistration inputs")
    protocol = _load(root / "protocol.json")
    commit = protocol["source"]["commit"]
    for source in (intact_source, mutant_source):
        if _git(source, "rev-parse", "HEAD") != commit:
            raise ValueError("source commit differs from the frozen protocol")
    if _git(intact_source, "diff", "--name-only"):
        raise ValueError("intact source has tracked modifications")
    changed = _git(mutant_source, "diff", "--name-only").splitlines()
    if changed != ["src/backend/executor/execMain.c"]:
        raise ValueError(f"unexpected mutant source delta: {changed}")
    actual_patch = subprocess.check_output([
        "git", "-C", str(mutant_source), "diff", "--", "src/backend/executor/execMain.c",
    ])
    if actual_patch != (root / "skip-epq-recheck.patch").read_bytes():
        raise ValueError("packaged mutation patch differs from the mutant source")

    for source_file in sorted(root.glob("*.py")) + sorted(root.glob("*.js")) + sorted(root.glob("*.patch")):
        target = evidence / "protocol" / source_file.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source_file, target)
    shutil.copyfile(root / "protocol.json", evidence / "protocol/protocol.json")
    shutil.copyfile(Path(__file__), evidence / "protocol/pgkg_d04_adapter.py")
    for relative in SOURCE_FILES:
        target = evidence / "source" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(intact_source / relative, target)

    builds = {}
    for name, install in (("intact", intact_install), ("mutant", mutant_install)):
        binary = install / "bin/postgres"
        version = subprocess.check_output([str(binary), "--version"], text=True).strip()
        if version != protocol["source"]["version"]:
            raise ValueError(f"{name} server version differs from the protocol")
        packaged = evidence / "builds" / name / "postgres"
        packaged.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(binary, packaged)
        info = {
            "schema": "pgkg-d04-build-v1", "name": name, "version": version,
            "source_commit": commit, "source_tree": _git(intact_source, "rev-parse", "HEAD^{tree}"),
            "configure": [
                f"--prefix={install}", "--without-readline", "--without-zlib", "--without-icu",
                "--enable-debug", "--enable-cassert",
            ],
            "cflags": "-O0 -g -fno-omit-frame-pointer -fno-inline",
            "compiler": subprocess.check_output(["gcc", "--version"], text=True).splitlines()[0],
            "machine": platform.machine(),
            "binary": {
                "path": f"builds/{name}/postgres", "sha256": sha256(packaged),
                "build_id": _build_id(packaged), "size": packaged.stat().st_size,
            },
            "synthetic_violation": name == "mutant",
        }
        _write(evidence / "builds" / name / "build.json", info)
        builds[name] = info

    host = {
        "schema": "pgkg-d04-host-v1", "platform": platform.platform(),
        "uname": list(platform.uname()), "python": platform.python_version(),
        "cpu_count": os.cpu_count(),
        "memory_bytes": next((int(line.split()[1]) * 1024 for line in Path("/proc/meminfo").read_text().splitlines() if line.startswith("MemTotal:")), None),
        "limitations": ["One virtual host; no cross-version, cross-host or production-general claim."],
    }
    _write(evidence / "host.json", host)
    return {"builds": builds, "host": host, "protocol": protocol}


def preregister(
    tg: TimeGraph, root: str | Path,
    intact_install: str | Path, intact_source: str | Path,
    mutant_install: str | Path, mutant_source: str | Path,
) -> dict[str, Any]:
    root = Path(root).resolve()
    prepared = prepare_evidence(
        root, Path(intact_install), Path(intact_source), Path(mutant_install), Path(mutant_source),
    )
    evidence_root = root / "evidence"
    evidence = {}
    for path in sorted(item for item in evidence_root.rglob("*") if item.is_file()):
        relative = path.relative_to(evidence_root).as_posix()
        evidence[relative] = _evidence(relative, path)
    protocol = prepared["protocol"]
    commit = protocol["source"]["commit"]
    source_id = f"source:postgresql:{commit}"
    build_ids = {name: f"build:{info['binary']['sha256']}" for name, info in prepared["builds"].items()}
    model_id = "structure:pgkg-d04:read-committed-update:v1"
    documented_claim = "claim:pgkg-d04:documented-read-committed:v1"
    obligation_id = "obligation:pgkg-d04:re-evaluate-concurrent-update:v1"
    objects = list(evidence.values())
    objects.append(obj("SourceRevision", source_id, {
        "repository": protocol["source"]["repository"], "branch": "master",
        "commit": commit, "tree": prepared["builds"]["intact"]["source_tree"],
        "version": protocol["source"]["version"], "scope": "Exact official source revision for both D04 builds.",
    }))
    for name, build_id in build_ids.items():
        info = prepared["builds"][name]
        objects.append(obj("BuildArtifact", build_id, {
            **info, "scope": f"Exact {name} executable selected for the frozen D04 matrix.",
        }))
    objects.extend([
        obj("StructuralModel", model_id, {
            "status": "manual-calibration-candidate", "source_commit": commit,
            "nodes": [
                "statement snapshot", "candidate row", "concurrent updater", "tuple lock",
                "latest committed row version", "EvalPlanQual", "plan and WHERE re-evaluation",
                "new UPDATE version",
            ],
            "candidate_edges": [
                ["concurrent updater", "tuple lock", "blocks second updater"],
                ["tuple lock", "latest committed row version", "fetches after first commit"],
                ["latest committed row version", "EvalPlanQual", "candidate input"],
                ["EvalPlanQual", "plan and WHERE re-evaluation", "re-checks qualification"],
                ["plan and WHERE re-evaluation", "new UPDATE version", "only if still qualified"],
            ],
            "limitations": [
                "EvalPlanQual is a known positive control, not an automatically discovered mechanism.",
                "A structural edge or observed activation does not alone prove necessity.",
            ],
        }),
        obj("ClaimVersion", documented_claim, {
            "statement": protocol["external_oracle"]["statement"],
            "quantifier": "documented-source-semantics", "prediction": False,
        }),
        obj("ObligationCandidate", obligation_id, {
            "contract": {
                "assumptions": [
                    "READ COMMITTED", "the second statement initially selects the target row",
                    "the first updater commits while the second updater waits",
                    "the concurrent version may change whether WHERE matches",
                ],
                "transition": "the second UPDATE resumes with the latest committed target version",
                "guarantee": "re-evaluate qualification and do not update a newest version that no longer satisfies WHERE",
            },
            "candidate_mechanism": "EvalPlanQual in ExecUpdate",
            "status": "known-mechanism calibration; not a new discovery claim",
            "external_oracle": protocol["external_oracle"],
        }),
    ])
    relations = [
        rel("models", model_id, source_id),
        rel("applies_to", documented_claim, source_id),
        rel("derived_from", documented_claim, evidence["source/doc/src/sgml/mvcc.sgml"]["id"]),
        rel("derived_from", documented_claim, evidence["source/src/backend/executor/README"]["id"]),
        rel("applies_to", obligation_id, source_id),
        rel("depends_on", obligation_id, model_id),
        rel("derived_from", obligation_id, evidence["source/doc/src/sgml/mvcc.sgml"]["id"]),
        rel("derived_from", obligation_id, evidence["source/src/backend/executor/nodeModifyTable.c"]["id"]),
        rel("derived_from", obligation_id, evidence["source/src/backend/executor/execMain.c"]["id"]),
    ]
    for relative in (
        "source/src/backend/executor/nodeModifyTable.c",
        "source/src/backend/executor/execMain.c",
        "source/src/backend/executor/README",
    ):
        relations.append(rel("derived_from", model_id, evidence[relative]["id"]))
    for name, build_id in build_ids.items():
        relations.extend([
            rel("built_from", build_id, source_id, {"commit": commit}),
            rel("derived_from", build_id, evidence[f"builds/{name}/build.json"]["id"]),
            rel("derived_from", build_id, evidence[f"builds/{name}/postgres"]["id"]),
        ])
    relations.append(rel("derived_from", build_ids["mutant"], evidence["protocol/skip-epq-recheck.patch"]["id"]))
    tg.record(objects, relations, metadata={"operation": "pgkg_d04_preregister_identity", "experiment": EXPERIMENT})

    planned_workloads = {}
    objects = []
    relations = []
    planned_config = "config:pgkg-d04:fixed:planned"
    objects.append(obj("ConfigurationState", planned_config, {
        "stage": "planned", "adapter": "postgresql",
        "entries": {key: {"value": value, "provenance": {"source": "protocol"}} for key, value in protocol["fixed_configuration"].items()},
    }))
    for name, values in protocol["workloads"].items():
        identifier = f"activity:pgkg-d04:{name}:planned"
        planned_workloads[name] = identifier
        objects.append(obj("Excitation", identifier, {
            "stage": "planned", "kind": "two-backend-update-with-lock-synchronization" if values["first_update_sql"] else "single-backend-update",
            "workload": name, **values,
        }))
        relations.append(rel("uses", identifier, planned_config))
    tg.record(objects, relations, metadata={"operation": "pgkg_d04_preregister_excitation"})
    tg.assess(
        "assessment:pgkg-d04:documented-semantics:k0", documented_claim,
        status="supported_in", scope={"source": source_id, "runtime_assessment": False},
        evidence_ids=[evidence["source/doc/src/sgml/mvcc.sgml"]["id"], evidence["source/src/backend/executor/README"]["id"]],
    )
    tg.new_knowledge_version(
        "knowledge:pgkg-d04:k0", ["assessment:pgkg-d04:documented-semantics:k0"],
        reason="Pre-workload knowledge: documented semantics and a known mechanism candidate; no D04 runtime observations yet.",
    )

    prediction_ids = {}
    objects = []
    relations = []
    for name in PREDICTIONS:
        oracle = protocol["predictions"][name]
        identifier = f"claim:pgkg-d04:prediction:{name}:v1"
        prediction_ids[name] = identifier
        objects.append(obj("ClaimVersion", identifier, {
            "statement": oracle["statement"], "quantifier": oracle.get("quantifier", "scoped-preregistered-prediction"),
            "prediction": True, "preregistered": True,
            "oracle": {key: value for key, value in oracle.items() if key != "statement"},
            "observations_used_at_registration": 0,
            "automatic_open_world_discovery": False,
        }))
        relations.extend([
            rel("depends_on", identifier, model_id),
            rel("depends_on", identifier, obligation_id),
            rel("derived_from", identifier, evidence["protocol/protocol.json"]["id"]),
        ])
        for build_id in build_ids.values():
            relations.append(rel("applies_to", identifier, build_id))
        for activity in planned_workloads.values():
            relations.append(rel("uses", identifier, activity))
    tg.record(objects, relations, metadata={
        "operation": "pgkg_d04_preregister_predictions", "runtime_observations_recorded": 0,
        "predictions": list(prediction_ids.values()),
    })
    verification = tg.store.verify()
    result = {
        "schema": "pgkg-d04-preregistration-v1", "source": source_id,
        "builds": {
            name: {"id": build_ids[name], "binary_sha256": prepared["builds"][name]["binary"]["sha256"]}
            for name in build_ids
        },
        "model": model_id, "obligation": obligation_id,
        "documented_claim": documented_claim,
        "knowledge": "knowledge:pgkg-d04:k0",
        "knowledge_assessment": "assessment:pgkg-d04:documented-semantics:k0",
        "planned_configuration": planned_config, "planned_workloads": planned_workloads,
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
    registration_path = root / "collection-registration.json"
    registration = _load(registration_path) if registration_path.is_file() else prereg
    if tg.store.verify()["head"] != registration["head"]:
        raise ValueError("the TimeGraph changed after harness registration and before observation import")
    observations = {}
    estimates = {}
    for planned in protocol["run_order"]:
        run_id = planned["run_id"]
        run_dir = evidence_root / "runs" / run_id
        run = _load(run_dir / "run.json")
        build_name = planned["build"]
        expected_sha = prereg["builds"][build_name]["binary_sha256"]
        if run["run_id"] != run_id or run["build_name"] != build_name or run["build"]["sha256"] != expected_sha:
            raise ValueError(f"run identity mismatch: {run_id}")
        run_evidence = []
        for path in sorted(item for item in run_dir.rglob("*") if item.is_file()):
            relative = path.relative_to(evidence_root).as_posix()
            run_evidence.append((relative, _evidence(relative, path)))
        loaded_id = f"loaded:pgkg-d04:{run_id}"
        activity_id = f"activity:pgkg-d04:{run_id}"
        config_observation_id = f"observation:pgkg-d04:{run_id}:configuration"
        runtime_observation_id = f"observation:pgkg-d04:{run_id}:runtime"
        settings = _load(run_dir / "pg_settings-before.json")
        config = configuration_from_pg_settings(
            settings, context={"run_id": run_id, "position": "before-workload"},
            state_id=f"config:pgkg-d04:{run_id}:effective",
        )
        objects = [item for _, item in run_evidence]
        objects.extend([
            obj("LoadedImage", loaded_id, {
                **run["loaded_image"], "binary_sha256": expected_sha, "run_id": run_id,
                "scope": "postmaster executable identity; only the second updater backend was instrumented",
            }),
            obj("Excitation", activity_id, {
                "kind": "synchronized-concurrent-update" if run["workload"] != "sequential" else "single-backend-update",
                "run_id": run_id, "workload": run["workload"], "second_update": run["second_update"],
                "wait_guard": run["wait_guard"], "first_commit_sent_after_wait_guard": run["first_commit_sent_after_wait_guard"],
            }),
            obj("Observation", config_observation_id, {
                "projection": "postgresql-effective-settings", "observer": {"kind": "pg_catalog.pg_settings probe"},
                "interval": {"position": "before-workload"}, "consistency": "local",
                "causal_position": {"run_id": run_id}, "values": {"row_count": len(settings)},
            }),
            config,
            obj("Observation", runtime_observation_id, {
                "projection": "second-updater-lock-activation-and-SQL-result",
                "observer": {"kind": "Frida entry/exit plus pg_stat_activity and independent SQL result probes"},
                "interval": run["interval"], "consistency": "local-causal-order",
                "causal_position": {"run_id": run_id, "workload": run["workload"], "build": build_name},
                "valid": run["valid"], "validity_checks": run["validity_checks"], "errors": run["errors"],
                "values": {
                    "result": run["result"], "final_row": run["final_row"], "trace": run["trace"],
                    "wait_guard": run["wait_guard"],
                    "first_commit_sent_after_wait_guard": run["first_commit_sent_after_wait_guard"],
                },
                "limitations": [
                    "Function entry establishes activation, not necessity by itself.",
                    "Trace is limited to EvalPlanQual entry/exit in the second updater backend.",
                    "The mutant is a synthetic violation witness, not a universal correctness proof.",
                ],
            }),
        ])
        evidence_by_name = {relative: item["id"] for relative, item in run_evidence}
        prefix = f"runs/{run_id}/"
        relations = [
            rel("loads", loaded_id, prereg["builds"][build_name]["id"]),
            rel("uses", activity_id, loaded_id), rel("uses", activity_id, config["id"]),
            rel("derived_from", activity_id, prereg["planned_workloads"][run["workload"]], {"stage": "instantiates"}),
            rel("derived_from", config["id"], prereg["planned_configuration"], {"stage": "effective-not-planned"}),
            rel("generated_by", runtime_observation_id, activity_id),
            rel("observes", runtime_observation_id, loaded_id),
            rel("observes", config_observation_id, loaded_id),
            rel("derived_from", config["id"], config_observation_id),
            rel("derived_from", config["id"], evidence_by_name[prefix + "pg_settings-before.json"]),
        ]
        for relative, identifier in evidence_by_name.items():
            relations.append(rel("derived_from", runtime_observation_id, identifier, {"artifact": relative[len(prefix):]}))
        tg.record(objects, relations, metadata={
            "operation": "pgkg_d04_observation", "run_id": run_id,
            "workload": run["workload"], "build": build_name,
        })
        estimate_id = f"state-estimate:pgkg-d04:{run_id}"
        tg.derive_state_estimate(
            estimate_id, [config_observation_id, runtime_observation_id],
            {"valid": run["valid"], "workload": run["workload"], "build": build_name,
             "wait_guard": run["wait_guard"], "epq_entries": run["trace"]["entry_count"]},
            consistency="local",
            coverage={"run": run_id, "whole_system": False, "note": "Local causal sequence, not an atomic global-system cut."},
        )
        observations[run_id] = {"configuration": config_observation_id, "runtime": runtime_observation_id}
        estimates[run_id] = estimate_id
    return {"observations": observations, "state_estimates": estimates}


def assess_predictions(
    tg: TimeGraph, root: str | Path, prereg: dict[str, Any],
    imported: dict[str, Any], evaluation: dict[str, Any],
    *, revision: str = "k1", previous_knowledge: str | None = None,
    extra_evidence_ids: list[str] | None = None,
) -> dict[str, Any]:
    root = Path(root).resolve()
    protocol = _load(root / "protocol.json")
    run_evidence = [item["runtime"] for item in imported["observations"].values()]
    common_evidence = [
        prereg["evidence"]["protocol/protocol.json"],
        prereg["evidence"]["protocol/skip-epq-recheck.patch"],
        prereg["evidence"]["source/doc/src/sgml/mvcc.sgml"],
        prereg["evidence"]["source/src/backend/executor/nodeModifyTable.c"],
    ]
    assessments = {}
    for name in PREDICTIONS:
        result = evaluation["predictions"][name]
        identifier = f"assessment:pgkg-d04:{name}:{revision}"
        assessments[name] = identifier
        tg.assess(
            identifier, prereg["predictions"][name], status=result["status"],
            scope={
                "source": prereg["source"], "builds": prereg["builds"],
                "host_evidence": prereg["evidence"]["host.json"], "matrix": protocol["run_order"],
                "oracle": protocol["predictions"][name],
                "generalization": "none beyond this exact synthetic calibration scope",
                "newly_discovered_postgresql_mechanism": False,
            },
            evidence_ids=[*run_evidence, *common_evidence, *(extra_evidence_ids or [])],
            model={"frozen_oracle_result": result, "prediction_modified_after_observation": False},
        )
    knowledge = f"knowledge:pgkg-d04:{revision}"
    tg.new_knowledge_version(
        knowledge, [prereg["knowledge_assessment"], *assessments.values()],
        previous_id=previous_knowledge or prereg["knowledge"],
        reason="D04 calibration assessed with independent SQL semantics, explicit concurrency guards, intact controls and one synthetic violation; scope limits retained.",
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
