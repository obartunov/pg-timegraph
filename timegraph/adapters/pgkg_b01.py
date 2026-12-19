"""Loss-bounded PGKG-B01 importer with explicit static/runtime separation."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from ..core import TimeGraph, obj, rel


def _load(path: Path) -> tuple[dict[str, Any], str]:
    raw = path.read_bytes()
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


def _without(value: dict[str, Any], *keys: str) -> dict[str, Any]:
    return {key: item for key, item in value.items() if key not in keys}


def import_pgkg_b01(
    tg: TimeGraph, root: str | Path, *, recorded_at: str | None = None
) -> dict[str, Any]:
    root = Path(root).resolve()
    runtime_graph, runtime_graph_sha = _load(root / "runtime/graph.json")
    if runtime_graph.get("schema") != "pgkg-b01-runtime-graph":
        raise ValueError("unsupported runtime graph schema")

    source_path = root / "fixture.c"
    source_sha = hashlib.sha256(source_path.read_bytes()).hexdigest()
    source_id = f"source:{source_sha}"
    objects: list[dict[str, Any]] = [
        obj(
            "SourceRevision",
            source_id,
            {
                "path": "fixture.c",
                "sha256": source_sha,
                "scope": "PGKG-B01 reduced C fixture; not a PostgreSQL server source revision",
            },
        )
    ]
    relations: list[dict[str, Any]] = []
    static_models: dict[str, str] = {}
    static_file_hashes: set[str] = set()
    source_functions: dict[str, str] = {}
    source_function_names: dict[str, list[str]] = {}

    for optimization in ("O0", "O2"):
        static_path = root / optimization / "graph.json"
        static, static_file_sha = _load(static_path)
        if static.get("schema") != "pgkg-b01" or static.get("sha256") != source_sha:
            raise ValueError(f"static source identity mismatch: {static_path}")
        model_id = f"structure:{optimization}:{static_file_sha}"
        static_models[optimization] = model_id
        static_file_hashes.add(static_file_sha)
        evidence_id = f"evidence:static-graph:{optimization}:{static_file_sha}"
        objects.extend(
            [
                obj(
                    "Evidence",
                    evidence_id,
                    {
                        "path": str(static_path.relative_to(root)),
                        "sha256": static_file_sha,
                        "media_type": "application/json",
                    },
                ),
                obj(
                    "StructuralModel",
                    model_id,
                    {
                        "schema": static["schema"],
                        "source_sha256": source_sha,
                        "source_graph_sha256": static_file_sha,
                        "compiler": static["clang"],
                        "optimization_evidence": optimization,
                        "limitations": static.get("limitations", []),
                    },
                ),
            ]
        )
        relations.extend(
            [
                rel("models", model_id, source_id),
                rel("derived_from", model_id, evidence_id),
            ]
        )
        for function in static["functions"]:
            function_id = f"pgkg-source:function:{function['id']}"
            source_functions[function["id"]] = function_id
            named = source_function_names.setdefault(function["name"], [])
            if function_id not in named:
                named.append(function_id)
            objects.append(obj("pgkg.source-function", function_id, function))
            relations.append(rel("pgkg:model-member", model_id, function_id))
        for predicate in static["predicates"]:
            predicate_id = f"pgkg-source:predicate:{predicate['id']}"
            objects.append(
                obj(
                    "pgkg.source-predicate",
                    predicate_id,
                    _without(predicate, "observations"),
                )
            )
            relations.extend(
                [
                    rel("pgkg:model-member", model_id, predicate_id),
                    rel(
                        "pgkg:predicate-of",
                        predicate_id,
                        source_functions[predicate["function"]],
                    ),
                ]
            )
        for call in static["calls"]:
            targets = source_function_names.get(call["target"], [])
            if len(targets) == 1:
                relations.append(
                    rel(
                        "pgkg:static-call-candidate",
                        source_functions[call["function"]],
                        targets[0],
                        {
                            "source_range": call["source_range"],
                            "status": "structural-candidate",
                        },
                    )
                )
        for function_index, function in enumerate(static["cfg"]):
            block_ids: dict[int, str] = {}
            for block in function["blocks"]:
                block_id = (
                    f"pgkg-source:cfg:{static_file_sha[:16]}:"
                    f"{function_index}:{block['id']}"
                )
                block_ids[block["id"]] = block_id
                objects.append(
                    obj(
                        "pgkg.source-cfg-block",
                        block_id,
                        {
                            "function_signature": function["signature"],
                            **_without(block, "successors"),
                        },
                    )
                )
                relations.append(rel("pgkg:model-member", model_id, block_id))
            for block in function["blocks"]:
                for successor in block["successors"]:
                    relations.append(
                        rel(
                            "pgkg:cfg-structural-candidate",
                            block_ids[block["id"]],
                            block_ids[successor],
                            {"status": "structural-candidate", "model": model_id},
                        )
                    )
        for case_index in range(4):
            case = f"case{case_index}"
            raw_path = root / optimization / f"{case}.json"
            _, raw_sha = _load(raw_path)
            raw_evidence_id = f"evidence:llvm:{optimization}:{case}:{raw_sha[:16]}"
            activity_id = f"activity:llvm:{optimization}:{case}"
            observation_id = f"observation:llvm:{optimization}:{case}"
            outcomes = {
                predicate["id"]: predicate["observations"][case]
                for predicate in static["predicates"]
                if case in predicate.get("observations", {})
            }
            objects.extend(
                [
                    obj(
                        "Evidence",
                        raw_evidence_id,
                        {
                            "path": str(raw_path.relative_to(root)),
                            "sha256": raw_sha,
                            "media_type": "application/json",
                        },
                    ),
                    obj(
                        "Excitation",
                        activity_id,
                        {
                            "kind": "process-execution-for-source-coverage",
                            "case": case,
                            "optimization_evidence": optimization,
                            "loaded_image": "unknown",
                        },
                    ),
                    obj(
                        "Observation",
                        observation_id,
                        {
                            "projection": "source-predicate-coverage",
                            "observer": {"kind": "LLVM source coverage"},
                            "instrumentation": "compiler source coverage; exact loaded binary identity unavailable",
                            "interval": None,
                            "causal_position": {"case": case},
                            "consistency": "local",
                            "predicate_outcomes": outcomes,
                            "case": case,
                        },
                    ),
                ]
            )
            relations.extend(
                [
                    rel("generated_by", observation_id, activity_id),
                    rel("derived_from", observation_id, raw_evidence_id),
                    rel("pgkg:source-model", observation_id, model_id),
                ]
            )

    builds = runtime_graph["builds"]
    build_by_prefix = {build["id"]: build for build in builds}
    for build in builds:
        optimization = build["optimization"]
        if build["staticProvenance"]["sourceSha256"] != source_sha:
            raise ValueError(f"runtime source identity mismatch: {build['id']}")
        if build["staticProvenance"]["graphSha256"] not in static_file_hashes:
            raise ValueError(f"runtime static graph identity mismatch: {build['id']}")
        build_id = f"build:{build['binarySha256']}"
        objects.append(
            obj(
                "BuildArtifact",
                build_id,
                {
                    **_without(build, "staticProvenance"),
                    "source_sha256": source_sha,
                    "scope": "exact GCC runtime build; not equivalent to Clang static analyzer build",
                },
            )
        )
        relations.extend(
            [
                rel(
                    "built_from",
                    build_id,
                    source_id,
                    {"status": "recorded-source-hash-match"},
                ),
                rel(
                    "pgkg:static-model-provenance",
                    build_id,
                    static_models[optimization],
                    {"status": "shared-source-only-not-build-equivalent"},
                ),
            ]
        )

    runtime_object_ids: dict[str, str] = {}
    for node in runtime_graph["nodes"]:
        runtime_id = f"pgkg-runtime:{node['id']}"
        runtime_object_ids[node["id"]] = runtime_id
        objects.append(obj(f"pgkg.{node['kind']}", runtime_id, node))
        relations.append(
            rel("pgkg:build-entity", runtime_id, f"build:{build_by_prefix[node['build']]['binarySha256']}")
        )
        source_relation = node.get("sourceRelation")
        if source_relation and source_relation.get("sourceFunction") in source_functions:
            relations.append(
                rel(
                    "pgkg:candidate-source-relation",
                    runtime_id,
                    source_functions[source_relation["sourceFunction"]],
                    {"status": source_relation["status"]},
                )
            )

    case_index = {(case["optimization"], case["case"]): case for case in runtime_graph["cases"]}
    imported_cases: list[str] = []
    for (optimization, case), case_info in sorted(case_index.items()):
        path = root / case_info["path"]
        runtime, actual_sha = _load(path)
        if actual_sha != case_info["sha256"]:
            raise ValueError(f"runtime case hash mismatch: {path}")
        build = next(
            item for item in builds if item["binarySha256"] == runtime["build"]["binarySha256"]
        )
        if build["id"] != runtime["build"]["binarySha256"][:16]:
            raise ValueError(f"runtime build prefix mismatch: {path}")
        build_id = f"build:{build['binarySha256']}"
        loaded_id = f"loaded:{build['binarySha256']}:{runtime['runtime']['module']['base']}:{case}"
        activity_id = f"activity:frida:{optimization}:{case}"
        evidence_id = f"evidence:frida:{optimization}:{case}:{actual_sha[:16]}"
        observation_id = f"observation:frida:{optimization}:{case}"
        prefix = build["id"]
        activation: list[dict[str, Any]] = []
        activation_relations: list[dict[str, Any]] = []
        for event in runtime["executionTrace"]:
            if event["kind"] != "block" or not event.get("inModule"):
                continue
            original_node = f"{prefix}:block:{event['startRva']:x}"
            runtime_id = runtime_object_ids[original_node]
            activation.append({"sequence": event["sequence"], "node": runtime_id})
            activation_relations.append(
                rel(
                    "pgkg:observed-activation",
                    observation_id,
                    runtime_id,
                    {"sequence": event["sequence"], "status": "observed-execution"},
                )
            )
        calls = []
        for call in runtime["dynamicCallEdges"]:
            calls.append(
                {
                    **call,
                    "caller_node": runtime_object_ids[f"{prefix}:function:{call['caller']}"],
                    "target_node": runtime_object_ids[f"{prefix}:function:{call['target']}"],
                }
            )
        objects.extend(
            [
                obj(
                    "LoadedImage",
                    loaded_id,
                    {
                        "module": runtime["runtime"]["module"],
                        "case": case,
                        "platform": runtime["runtime"]["platform"],
                        "machine": runtime["runtime"]["machine"],
                    },
                ),
                obj(
                    "Excitation",
                    activity_id,
                    {
                        "kind": "owned-process-invocation",
                        "argv": runtime["argv"],
                        "case": case,
                        "optimization_evidence": optimization,
                    },
                ),
                obj(
                    "Evidence",
                    evidence_id,
                    {
                        "path": case_info["path"],
                        "sha256": actual_sha,
                        "media_type": "application/json",
                    },
                ),
                obj(
                    "Observation",
                    observation_id,
                    {
                        "projection": "ordered-machine-execution",
                        "observer": {
                            "kind": "Frida Stalker",
                            "version": runtime["runtime"]["fridaVersion"],
                        },
                        "instrumentation": runtime["observation"]["scope"],
                        "interval": None,
                        "causal_position": {
                            "ordering": "Stalker sequence within observed main thread"
                        },
                        "consistency": "local",
                        "compile_events_used": runtime["observation"]["compileEventsUsed"],
                        "event_counts": runtime["observation"]["rawEventCounts"],
                        "activation": activation,
                        "dynamic_calls": calls,
                        "agent_errors": runtime["runtime"]["agentErrors"],
                        "limitations": runtime["limitations"],
                        "case": case,
                    },
                ),
            ]
        )
        relations.extend(
            [
                rel("loads", loaded_id, build_id),
                rel("uses", activity_id, loaded_id),
                rel("generated_by", observation_id, activity_id),
                rel("observes", observation_id, loaded_id),
                rel("derived_from", observation_id, evidence_id),
                *activation_relations,
            ]
        )
        imported_cases.append(observation_id)

    for edge in runtime_graph["callEdges"]:
        relations.append(
            rel(
                "pgkg:observed-call-summary",
                runtime_object_ids[edge["caller"]],
                runtime_object_ids[edge["target"]],
                {
                    "count": edge["count"],
                    "cases": edge["cases"],
                    "call_sites": edge["callSites"],
                    "status": "observed-execution",
                },
            )
        )
    for edge in runtime_graph["orderedTransitions"]:
        relations.append(
            rel(
                "pgkg:next-observed-in-module",
                runtime_object_ids[edge["from"]],
                runtime_object_ids[edge["to"]],
                {
                    "case": edge["case"],
                    "direct_machine_edge": edge["directMachineEdge"],
                    "reason": edge["reason"],
                    "status": "observed-ordering-not-direct-cfg-proof",
                },
            )
        )

    # O0 and O2 may describe byte-identical source entities. Deduplicate only
    # byte-equivalent records; conflicting identities must fail before commit.
    unique_objects: dict[str, dict[str, Any]] = {}
    for item in objects:
        previous = unique_objects.get(item["id"])
        if previous is not None and previous != item:
            raise ValueError(f"conflicting PGKG object identity: {item['id']}")
        unique_objects[item["id"]] = item
    unique_relations: dict[str, dict[str, Any]] = {}
    for item in relations:
        previous = unique_relations.get(item["id"])
        if previous is not None and previous != item:
            raise ValueError(f"conflicting PGKG relation identity: {item['id']}")
        unique_relations[item["id"]] = item

    tg.record(
        unique_objects.values(),
        unique_relations.values(),
        metadata={
            "operation": "import_pgkg_b01",
            "runtime_graph_sha256": runtime_graph_sha,
            "source_root": str(root),
        },
        recorded_at=recorded_at,
    )
    return {
        "source": source_id,
        "static_models": static_models,
        "builds": [f"build:{build['binarySha256']}" for build in builds],
        "runtime_observations": imported_cases,
        "objects": len(tg.store.objects()),
        "relations": len(tg.store.relations()),
    }


def verify_pgkg_b01_evidence(tg: TimeGraph, root: str | Path) -> dict[str, Any]:
    """Rehash imported evidence and source; absent build binaries stay unverified."""
    root = Path(root).resolve()
    checked: list[str] = []
    missing: list[dict[str, str]] = []
    mismatched: list[dict[str, str]] = []
    for evidence in tg.store.objects("Evidence"):
        relative = evidence["payload"].get("path")
        expected = evidence["payload"].get("sha256")
        if not relative or not expected:
            continue
        path = root / relative
        if not path.is_file():
            missing.append({"id": evidence["id"], "path": relative})
            continue
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != expected:
            mismatched.append(
                {"id": evidence["id"], "path": relative, "expected": expected, "actual": actual}
            )
        else:
            checked.append(evidence["id"])
    source = root / "fixture.c"
    source_ids = {
        item["id"]: item["payload"]["sha256"]
        for item in tg.store.objects("SourceRevision")
        if item["payload"].get("path") == "fixture.c"
    }
    if source_ids:
        if not source.is_file():
            missing.append({"id": "fixture.c", "path": "fixture.c"})
        else:
            actual = hashlib.sha256(source.read_bytes()).hexdigest()
            for identifier, expected in source_ids.items():
                if actual != expected:
                    mismatched.append(
                        {"id": identifier, "path": "fixture.c", "expected": expected, "actual": actual}
                    )
                else:
                    checked.append(identifier)
    return {
        "valid": not missing and not mismatched,
        "checked": len(checked),
        "missing": missing,
        "mismatched": mismatched,
        "build_binaries_verified": False,
        "note": "recorded build identities are retained, but original /tmp binaries are not evidence files in this package",
    }
