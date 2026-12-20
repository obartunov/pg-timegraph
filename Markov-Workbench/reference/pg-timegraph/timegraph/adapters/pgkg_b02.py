"""Import exact-build PostgreSQL master evidence without open-world promotion."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from ..core import TimeGraph, obj, object_id, rel
from .postgresql import configuration_artifact, configuration_from_pg_settings


RUNS = ("mixed", "add-only-large", "add-only-small")
POSITIVE = "add-only-small"


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _media_type(path: Path) -> str:
    if path.suffix == ".json":
        return "application/json"
    if path.suffix in {".c", ".h", ".sql", ".txt", ".cfg", ".conf", ".log"}:
        return "text/plain"
    return "application/octet-stream"


def _hits(runtime: dict, path: list[int]) -> list[dict]:
    result = []
    for run in runtime["runs"]:
        addresses = [block["startRva"] for block in run["ordered_blocks"]]
        for index in range(len(addresses) - len(path) + 1):
            if addresses[index:index + len(path)] == path:
                result.append({
                    "run_id": run["run_id"],
                    "first_sequence": index,
                    "sequences": list(range(index, index + len(path))),
                })
    return result


def import_pgkg_b02(
    tg: TimeGraph, root: str | Path, *, recorded_at: str | None = None
) -> dict[str, Any]:
    root = Path(root).resolve()
    static_path = root / "static.json"
    verification_path = root / "verification.json"
    static = _load(static_path)
    verification = _load(verification_path)
    if static.get("schema") != "pgkg-b02-static-v1":
        raise ValueError("unsupported PGKG-B02 static schema")
    if verification.get("schema") != "pgkg-b02-verification-v1" or not verification.get("valid"):
        raise ValueError("PGKG-B02 evidence has not passed verification")

    evidence: dict[str, str] = {}
    objects: list[dict] = []
    relations: list[dict] = []
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        relative = path.relative_to(root).as_posix()
        digest = _sha256(path)
        identifier = object_id("evidence-pgkg-b02", [relative, digest])
        evidence[relative] = identifier
        objects.append(obj("Evidence", identifier, {
            "path": relative,
            "sha256": digest,
            "media_type": _media_type(path),
            "experiment": "PGKG-B02",
        }))

    source_info = static["source"]
    build_info = static["build"]
    commit = source_info["commit"]
    binary_sha = build_info["binary"]["sha256"]
    source_id = f"source:postgresql:{commit}"
    build_id = f"build:{binary_sha}"
    model_id = f"structure:pgkg-b02:{_sha256(static_path)}"
    target = build_info["target"]["name"]
    function_id = f"pgkg-b02:function:{commit}:{target}"
    objects.extend([
        obj("SourceRevision", source_id, {
            "repository": source_info["repository"],
            "branch": source_info["branch"],
            "commit": commit,
            "tree": source_info["tree"],
            "committed_at": source_info["committed_at"],
            "subject": source_info["subject"],
            "version": build_info["version"],
            "scope": source_info["scope"],
        }),
        obj("BuildArtifact", build_id, {
            **build_info,
            "scope": "exact packaged PostgreSQL master executable used by all three bounded runtime observations",
        }),
        obj("StructuralModel", model_id, {
            "schema": static["schema"],
            "target": target,
            "source_commit": commit,
            "build_sha256": binary_sha,
            "guarded_candidate_count": len(static["candidates"]),
            "machine_binding": "exact-build DWARF/disassembly; independent of runtime traces",
            "limitations": static["limitations"],
        }),
        obj("pgkg.source-function", function_id, {
            "name": target,
            "path": source_info["files"]["target"],
            "source_sha256": source_info["target_sha256"],
            "selection": "manual",
        }),
    ])
    relations.extend([
        rel("built_from", build_id, source_id, {"commit": commit}),
        rel("models", model_id, source_id),
        rel("derived_from", model_id, build_id, {"status": "exact-build"}),
        rel("derived_from", model_id, evidence["static.json"]),
        rel("derived_from", model_id, evidence[build_info["static_evidence"]["cfg"]]),
        rel("derived_from", model_id, evidence[build_info["static_evidence"]["disassembly"]]),
        rel("pgkg:model-member", model_id, function_id),
    ])
    for key, relative in source_info["files"].items():
        relations.append(rel("derived_from", source_id, evidence[relative], {"role": key}))
    for relative in (
        build_info["binary"]["path"], build_info["target_object"]["path"],
        build_info["rebuilt_object"]["path"], "build/build.json",
    ):
        relations.append(rel("derived_from", build_id, evidence[relative]))

    block_ids: dict[int, str] = {}
    condition_by_block = {item["block"]: item for item in static["cfg"]["conditions"]}
    for block in static["cfg"]["blocks"]:
        identifier = f"pgkg-b02:cfg:{commit[:12]}:{block['id']}"
        block_ids[block["id"]] = identifier
        objects.append(obj("pgkg.source-cfg-block", identifier, {
            **block,
            "condition": condition_by_block.get(block["id"]),
            "target": target,
        }))
        relations.append(rel("pgkg:model-member", model_id, identifier))
    for block in static["cfg"]["blocks"]:
        for successor in block["successors"]:
            relations.append(rel(
                "pgkg:cfg-structural-candidate", block_ids[block["id"]], block_ids[successor],
                {"status": "structural-candidate", "model": model_id},
            ))

    machine_ids: dict[int, str] = {}
    bound = [item for item in static["candidates"] if "machine_path_rvas" in item]
    if len(bound) != 1:
        raise ValueError("expected one machine-bound B02 candidate")
    selected = bound[0]
    for rva in selected["machine_path_rvas"]:
        identifier = f"pgkg-b02:machine-block:{binary_sha[:16]}:{rva:x}"
        machine_ids[rva] = identifier
        objects.append(obj("pgkg.machine-block", identifier, {
            "rva": rva,
            "function": target,
            "build_sha256": binary_sha,
        }))
        relations.append(rel("pgkg:build-entity", identifier, build_id))

    candidate_ids: dict[str, str] = {}
    for candidate in static["candidates"]:
        identifier = object_id("pgkg-b02-candidate", [commit, candidate["id"]])
        candidate_ids[candidate["id"]] = identifier
        objects.append(obj("pgkg.guarded-assignment", identifier, candidate))
        relations.extend([
            rel("pgkg:model-member", model_id, identifier),
            rel("depends_on", identifier, function_id),
            rel("derived_from", identifier, model_id),
        ])
        for block in candidate["structural_path"]:
            relations.append(rel(
                "pgkg:structural-path-member", identifier, block_ids[block],
                {"status": "structural-candidate"},
            ))
    selected_id = candidate_ids[selected["id"]]
    for role, instruction in selected["machine"].items():
        rva = instruction["block_start_rva"]
        relations.append(rel(
            "pgkg:machine-candidate", selected_id, machine_ids[rva],
            {"role": role, "instruction": instruction, "status": "structural-candidate"},
        ))

    for context in static["caller_contexts"]:
        identifier = object_id("pgkg-b02-caller-context", [commit, context])
        objects.append(obj("pgkg.caller-context", identifier, context))
        relations.extend([
            rel("pgkg:model-member", model_id, identifier),
            rel("pgkg:static-call-candidate", identifier, function_id, {
                "status": "structural-candidate", "guard": context["guard"],
            }),
        ])

    config_path = root / "config/postgresql.conf"
    artifact = configuration_artifact("config/postgresql.conf", config_path.read_bytes())
    objects.append(artifact)
    relations.append(rel("derived_from", artifact["id"], evidence["config/postgresql.conf"]))

    loaded_ids: dict[str, str] = {}
    runtime_observations: dict[str, str] = {}
    relation_observations: dict[str, str] = {}
    config_observations: dict[str, str] = {}
    configuration_states: dict[str, dict[str, str]] = {}
    for run_name in RUNS:
        prefix = f"runtime/{run_name}"
        runtime = _load(root / prefix / "runtime.json")
        if runtime["source"]["commit"] != commit or runtime["build"]["sha256"] != binary_sha:
            raise ValueError(f"runtime identity mismatch: {run_name}")
        base = runtime["module"]["base"]
        loaded_id = f"loaded:{binary_sha}:{base}:{run_name}"
        activity_id = f"activity:pgkg-b02:{run_name}"
        observation_id = f"observation:pgkg-b02:{run_name}:frida"
        relation_observation_id = f"observation:pgkg-b02:{run_name}:relation"
        config_observation_id = f"observation:pgkg-b02:{run_name}:settings-before"
        loaded_ids[run_name] = loaded_id
        runtime_observations[run_name] = observation_id
        relation_observations[run_name] = relation_observation_id
        config_observations[run_name] = config_observation_id
        relation_rows = _load(root / prefix / "relation-state.json")
        settings_before = _load(root / prefix / "pg_settings-before.json")
        settings_after = _load(root / prefix / "pg_settings-after.json")
        context = {"backend_pid": runtime["backend_pid"], "workload": run_name}
        before = configuration_from_pg_settings(
            settings_before, context={**context, "position": "before"},
            state_id=f"config:pgkg-b02:{run_name}:before",
        )
        after = configuration_from_pg_settings(
            settings_after, context={**context, "position": "after"},
            state_id=f"config:pgkg-b02:{run_name}:after",
        )
        configuration_states[run_name] = {"before": before["id"], "after": after["id"]}
        wal_level = before["payload"]["entries"]["wal_level"]["value"]
        objects.extend([
            obj("LoadedImage", loaded_id, {
                "module": runtime["module"], "backend_pid": runtime["backend_pid"],
                "workload": run_name, "binary_sha256": binary_sha,
            }),
            obj("Excitation", activity_id, {
                "kind": "postgresql-query-and-vacuum-workload",
                "workload": run_name, "sql": runtime["sql"],
                "scope": "one persistent psql backend",
            }),
            obj("Observation", relation_observation_id, {
                "projection": "postgresql-relation-state",
                "observer": {"kind": "SQL catalog probe"},
                "instrumentation": "pg_class joined to pg_am before excitation",
                "interval": {"position": "before"},
                "causal_position": context,
                "consistency": "local",
                "values": relation_rows,
            }),
            obj("Observation", config_observation_id, {
                "projection": "postgresql-effective-settings",
                "observer": {"kind": "pg_catalog.pg_settings probe"},
                "instrumentation": "single backend before excitation",
                "interval": {"position": "before"},
                "causal_position": context,
                "consistency": "local",
                "values": {"row_count": len(settings_before), "wal_level": wal_level},
            }),
            before, after,
            obj("Observation", observation_id, {
                "projection": "ordered-machine-execution",
                "observer": runtime["observer"],
                "instrumentation": runtime["observer"]["scope"],
                "interval": None,
                "causal_position": {"ordering": "Stalker sequence within one backend thread"},
                "consistency": "local",
                "compile_events_used": runtime["observer"]["compile_events_used"],
                "entry_count": runtime["entry_count"],
                "leave_count": runtime["leave_count"],
                "agent_errors": runtime["agent_errors"],
                "workload": run_name,
                "limitations": runtime["limitations"],
            }),
        ])
        relations.extend([
            rel("loads", loaded_id, build_id),
            rel("uses", activity_id, loaded_id),
            rel("uses", activity_id, before["id"]),
            rel("generated_by", after["id"], activity_id),
            rel("supersedes", after["id"], before["id"]),
            rel("generated_by", observation_id, activity_id),
            rel("observes", observation_id, loaded_id),
            rel("observes", relation_observation_id, loaded_id),
            rel("observes", config_observation_id, loaded_id),
            rel("derived_from", before["id"], config_observation_id),
            rel("derived_from", relation_observation_id, evidence[f"{prefix}/relation-state.json"]),
            rel("derived_from", config_observation_id, evidence[f"{prefix}/pg_settings-before.json"]),
            rel("derived_from", before["id"], evidence[f"{prefix}/pg_settings-before.json"]),
            rel("derived_from", after["id"], evidence[f"{prefix}/pg_settings-after.json"]),
        ])
        for relative, identifier in evidence.items():
            if relative.startswith(prefix + "/"):
                relations.append(rel("derived_from", observation_id, identifier))
        activation_count = 0
        for run in runtime["runs"]:
            previous = None
            for block in run["ordered_blocks"]:
                rva = block["startRva"]
                if rva not in machine_ids:
                    machine_ids[rva] = f"pgkg-b02:machine-block:{binary_sha[:16]}:{rva:x}"
                    objects.append(obj("pgkg.machine-block", machine_ids[rva], {
                        "rva": rva, "function": target,
                        "build_sha256": binary_sha,
                    }))
                    relations.append(rel("pgkg:build-entity", machine_ids[rva], build_id))
                relations.append(rel(
                    "pgkg:observed-activation", observation_id, machine_ids[rva],
                    {"run_id": run["run_id"], "sequence": block["sequence"], "status": "observed-execution"},
                ))
                if previous is not None:
                    relations.append(rel(
                        "pgkg:next-observed-in-module", previous, machine_ids[rva],
                        {"workload": run_name, "run_id": run["run_id"], "sequence": block["sequence"],
                         "status": "observed-ordering-not-direct-cfg-proof"},
                    ))
                previous = machine_ids[rva]
                activation_count += 1
        next(item for item in objects if item["id"] == observation_id)["payload"]["activation_count"] = activation_count
        hits = _hits(runtime, selected["machine_path_rvas"])
        relations.append(rel(
            "pgkg:observed-candidate-path" if hits else "pgkg:candidate-not-observed",
            observation_id, selected_id,
            {"hits": hits, "machine_path_rvas": selected["machine_path_rvas"],
             "status": "observed-execution" if hits else "not-observed-not-refuted"},
        ))

    # Deduplicate byte-equivalent identities but reject conflicting reuse.
    unique_objects: dict[str, dict] = {}
    for item in objects:
        if item["id"] in unique_objects and unique_objects[item["id"]] != item:
            raise ValueError(f"conflicting B02 object identity: {item['id']}")
        unique_objects[item["id"]] = item
    unique_relations: dict[str, dict] = {}
    for item in relations:
        if item["id"] in unique_relations and unique_relations[item["id"]] != item:
            raise ValueError(f"conflicting B02 relation identity: {item['id']}")
        unique_relations[item["id"]] = item
    tg.record(unique_objects.values(), unique_relations.values(), metadata={
        "operation": "import_pgkg_b02", "source_commit": commit,
        "binary_sha256": binary_sha, "verification": "passed",
    }, recorded_at=recorded_at)
    return {
        "source": source_id, "build": build_id, "model": model_id,
        "function": function_id, "candidate": selected_id,
        "candidate_local_id": selected["id"],
        "loaded_images": loaded_ids, "runtime_observations": runtime_observations,
        "relation_observations": relation_observations,
        "configuration_observations": config_observations,
        "configuration_states": configuration_states,
        "evidence": evidence,
        "static_candidate_count": len(static["candidates"]),
        "postgresql_server_executed": True,
        "postgresql_version": build_info["version"],
        "automatic_open_world_discovery": False,
    }


def register_pgkg_b02_knowledge(
    tg: TimeGraph, imported: dict[str, Any], *, recorded_at: str | None = None
) -> dict[str, Any]:
    selected = tg.store.get(imported["candidate"])
    if selected is None:
        raise ValueError("imported B02 candidate is missing")
    candidate = selected["payload"]
    variable = candidate["variable"]
    direct = next(
        guard for guard in candidate["guards"]
        if guard["left"] == variable and guard["operator"] == "==" and guard["right_constant_names"]
    )
    size = next(guard for guard in candidate["guards"] if guard["block"] != direct["block"])
    from_name = direct["right_constant_names"][0]
    to_name = candidate["assignment"]["constant_names"][0]
    static_claim = "claim:pgkg-b02:additems-recompress:structural:v1"
    runtime_claim = "claim:pgkg-b02:additems-recompress:observed:v1"
    wal_claim = "claim:pgkg-b02:wal-prerequisites:observed:v1"
    static_assessment = "assessment:pgkg-b02:additems-recompress:structural:k0"
    runtime_assessment = "assessment:pgkg-b02:additems-recompress:observed:k0"
    tg.record([
        obj("ClaimVersion", static_claim, {
            "statement": (
                f"Structural candidate in {imported['function']}: {variable} == {from_name} and "
                f"{size['left_expansion']} {size['operator']} {size['right_expansion']} "
                f"leads to {variable} = {to_name}."
            ),
            "quantifier": "structural-candidate",
            "automatic_open_world_discovery": False,
        }),
        obj("ClaimVersion", runtime_claim, {
            "statement": "The add-only-small run observed the candidate's guard, comparison and effect machine regions in order.",
            "quantifier": "observed-execution-in-one-run",
            "universal_workload_invariant": False,
        }),
        obj("ClaimVersion", wal_claim, {
            "statement": "Each packaged run observed a permanent GIN relation and wal_level=replica; XLogIsNeeded is therefore true under the exact source macros.",
            "quantifier": "three-local-configuration-and-relation-snapshots",
        }),
    ], [
        rel("depends_on", static_claim, imported["candidate"]),
        rel("applies_to", static_claim, imported["source"]),
        rel("applies_to", runtime_claim, imported["loaded_images"][POSITIVE]),
        rel("applies_to", wal_claim, imported["source"]),
    ], metadata={"operation": "register_pgkg_b02_claims"}, recorded_at=recorded_at)
    tg.assess(
        static_assessment, static_claim, status="supported_in",
        scope={"source": imported["source"], "build": imported["build"], "model": imported["model"]},
        evidence_ids=[imported["model"], imported["evidence"]["static.json"]],
        recorded_at=recorded_at,
    )
    tg.assess(
        runtime_assessment, runtime_claim, status="supported_in",
        scope={"loaded_image": imported["loaded_images"][POSITIVE], "workload": POSITIVE},
        evidence_ids=[imported["runtime_observations"][POSITIVE], imported["evidence"]["verification.json"]],
        recorded_at=recorded_at,
    )
    wal_assessments = []
    for run_name in RUNS:
        identifier = f"assessment:pgkg-b02:wal-prerequisites:{run_name}:k0"
        tg.assess(
            identifier, wal_claim, status="supported_in",
            scope={"loaded_image": imported["loaded_images"][run_name], "workload": run_name},
            evidence_ids=[
                imported["relation_observations"][run_name],
                imported["configuration_observations"][run_name],
                imported["evidence"]["source/rel.h"], imported["evidence"]["source/xlog.h"],
            ],
            recorded_at=recorded_at,
        )
        wal_assessments.append(identifier)
    knowledge = "knowledge:pgkg-b02:k0"
    tg.new_knowledge_version(
        knowledge, [static_assessment, runtime_assessment, *wal_assessments],
        reason="Exact-build structural candidate, one observed path, three scoped WAL prerequisite snapshots; negative controls are not refutations.",
        recorded_at=recorded_at,
    )
    return {
        "static_claim": static_claim, "runtime_claim": runtime_claim, "wal_claim": wal_claim,
        "static_assessment": static_assessment, "runtime_assessment": runtime_assessment,
        "wal_assessments": wal_assessments, "knowledge": knowledge,
    }


def verify_pgkg_b02_evidence(tg: TimeGraph, root: str | Path) -> dict[str, Any]:
    root = Path(root).resolve()
    checked = []
    missing = []
    mismatched = []
    for item in tg.store.objects("Evidence"):
        payload = item["payload"]
        if payload.get("experiment") != "PGKG-B02":
            continue
        path = root / payload["path"]
        if not path.is_file():
            missing.append({"id": item["id"], "path": payload["path"]})
            continue
        actual = _sha256(path)
        if actual != payload["sha256"]:
            mismatched.append({"id": item["id"], "path": payload["path"],
                               "expected": payload["sha256"], "actual": actual})
        else:
            checked.append(item["id"])
    return {
        "valid": not missing and not mismatched,
        "checked": len(checked), "missing": missing, "mismatched": mismatched,
        "build_binaries_verified": (root / "build/postgres").is_file() and not mismatched,
        "note": "All packaged evidence including the exact loaded postgres executable is rehashed; runtime semantic checks live in experiments/PGKG-B02/verify.py.",
    }
