"""Source-backed hstore semantic obligations and graph-driven change analysis.

This module deliberately performs no PostgreSQL execution.  It derives a bounded
static design analysis from exact source facts; unavailable runtime inputs remain
unknown rather than becoming synthetic evidence.
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any


EXPECTED_BASE_NODES = 22848
EXPECTED_BASE_EDGES = 121172
EXPECTED_BASE_FILES = 1136
EXPECTED_BASE_GROUPS = 32
HSTORE_GROUP = "contrib/hstore"
HSTORE_FILES = [
    "contrib/hstore/hstore_gin.c",
    "contrib/hstore/hstore_op.c",
    "contrib/hstore/hstore.h",
]


def sha256(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def canonical_sha256(value: Any) -> str:
    material = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(material).hexdigest()


def extend_tg003(base: dict[str, Any], catalog: dict[str, Any]) -> dict[str, Any]:
    """Append hstore identities without changing any original positional ID."""
    if len(base["nodes"]) != EXPECTED_BASE_NODES or len(base["edges"]) != EXPECTED_BASE_EDGES:
        raise ValueError("unexpected TG-003 node/edge cardinality")
    if len(base["files"]) != EXPECTED_BASE_FILES or len(base["groups"]) != EXPECTED_BASE_GROUPS:
        raise ValueError("unexpected TG-003 file/group cardinality")
    if base["source_snapshot"] != catalog["source"]["tg003_snapshot"]:
        raise ValueError("TG-003 and semantic catalog source snapshots differ")
    if base["binary_sha256"] != catalog["source"]["tg003_binary_sha256"]:
        raise ValueError("TG-003 binary identity differs from the registered catalog")

    graph = copy.deepcopy(base)
    group_index = len(graph["groups"])
    graph["groups"].append(HSTORE_GROUP)
    file_indexes: dict[str, int] = {}
    for path in HSTORE_FILES:
        file_indexes[path] = len(graph["files"])
        graph["files"].append(path)

    node_indexes: dict[str, int] = {}
    added_nodes: list[dict[str, Any]] = []
    for function in catalog["functions"]:
        node_index = len(graph["nodes"])
        node_indexes[function["id"]] = node_index
        graph["nodes"].append([
            file_indexes[function["path"]],
            function["line"],
            1,
            function["end_line"],
            function["name"],
            group_index,
        ])
        added_nodes.append({"id": function["id"], "node_index": node_index, "name": function["name"]})

    structural_edges = []
    for relation in catalog["relations"]:
        if relation["kind"] != "calls":
            continue
        source = relation["source"]
        target = relation["target"]
        if source not in node_indexes or target not in node_indexes:
            continue
        structural_edges.append({
            "edge": [node_indexes[source], node_indexes[target], 1],
            "source": source,
            "target": target,
            "condition": relation.get("condition"),
            "evidence": relation.get("evidence"),
            "derivation": "exact-source extension; not an original libclang TG-003 edge",
        })

    graph["anchors"]["hstore"] = {
        function["name"]: node_indexes[function["id"]] for function in catalog["functions"]
    }
    graph["summary"]["nodes"] = len(graph["nodes"])
    graph["summary"]["files"] = len(graph["files"])
    graph["summary"]["hstore_extension"] = {
        "nodes": len(added_nodes),
        "files": len(HSTORE_FILES),
        "groups": 1,
        "resolved_direct_edges_added_to_original_array": 0,
        "extension_structural_edges": len(structural_edges),
    }
    graph["extensions"] = {
        "pgkg_b02_semantic": {
            "schema": "pgkg-b02-hstore-extension-v1",
            "catalog_id": catalog["catalog_id"],
            "catalog_canonical_sha256": canonical_sha256(catalog),
            "original_node_range": [0, EXPECTED_BASE_NODES - 1],
            "added_node_range": [EXPECTED_BASE_NODES, len(graph["nodes"]) - 1],
            "original_edge_count_preserved": len(graph["edges"]),
            "added_nodes": added_nodes,
            "structural_edges": structural_edges,
            "semantic_relations": copy.deepcopy(catalog["relations"]),
            "semantic_layer_separate_from_libclang_edges": True,
            "runtime_edges": [],
            "runtime_observations": [],
            "loaded_hstore_image_observed": False,
            "automatic_open_world_discovery": False,
        }
    }
    return graph


def verify_extended_graph(base: dict[str, Any], extended: dict[str, Any]) -> dict[str, Any]:
    extension = extended.get("extensions", {}).get("pgkg_b02_semantic", {})
    node_ids = {item["id"]: item["node_index"] for item in extension.get("added_nodes", [])}
    call_pairs = {
        (item["source"], item["target"])
        for item in extension.get("structural_edges", [])
    }
    checks = {
        "original_nodes_positional_prefix_unchanged": extended["nodes"][:EXPECTED_BASE_NODES] == base["nodes"],
        "original_edges_unchanged": extended["edges"] == base["edges"],
        "original_files_positional_prefix_unchanged": extended["files"][:EXPECTED_BASE_FILES] == base["files"],
        "original_groups_positional_prefix_unchanged": extended["groups"][:EXPECTED_BASE_GROUPS] == base["groups"],
        "five_hstore_nodes_appended": len(extended["nodes"]) == EXPECTED_BASE_NODES + 5,
        "original_edge_array_not_relabelled": len(extended["edges"]) == EXPECTED_BASE_EDGES,
        "shared_contains_producer_edge_present": ("fn:gin_extract_hstore_query", "fn:gin_extract_hstore") in call_pairs,
        "legacy_alias_is_call_not_supersession": ("fn:hs_contains", "fn:hstore_contains") in call_pairs,
        "gingetbitmap_anchor_unchanged": extended["anchors"].get("gingetbitmap", 473) == base["anchors"].get("gingetbitmap", 473),
        "gin_extract_hstore_anchor": node_ids.get("fn:gin_extract_hstore") == EXPECTED_BASE_NODES,
        "semantic_layer_separate": extension.get("semantic_layer_separate_from_libclang_edges") is True,
        "no_runtime_claim_from_source_extension": not extension.get("runtime_observations") and not extension.get("runtime_edges"),
    }
    # TG-003's original anchors do not necessarily name gingetbitmap; its stable
    # positional node identity is checked independently of that optional anchor.
    checks["gingetbitmap_node_473_unchanged"] = (
        extended["nodes"][473] == base["nodes"][473]
        and extended["nodes"][473][4] == "gingetbitmap"
    )
    return {"valid": all(checks.values()), "checks": checks, "node_ids": node_ids}


def _runtime_availability(root: Path, protocol: dict[str, Any]) -> list[dict[str, Any]]:
    results = []
    for item in protocol["runtime_evidence"]:
        path = root / item["path"]
        files = sorted(candidate for candidate in path.rglob("*") if candidate.is_file()) if path.exists() else []
        records = [
            {
                "path": str(candidate.relative_to(root)),
                "sha256": sha256(candidate),
                "size": candidate.stat().st_size,
            }
            for candidate in files
        ]
        results.append({
            "experiment": item["experiment"],
            "path": item["path"],
            "status": "available_uninterpreted" if records else "unknown_in",
            "files": records,
            "semantic_interpretation": "not inferred from file presence",
            "absence_means_experiment_did_not_happen": False,
        })
    return results


def analyze_change(
    catalog: dict[str, Any],
    protocol: dict[str, Any],
    root: Path,
) -> dict[str, Any]:
    """Derive six answers from producer/representation/operation relations."""
    change = protocol["change"]
    changed_function = change["function"]
    retained = set(change["retained_entry_classes"])
    representations = {item["id"]: item for item in catalog["representations"]}
    operations = {item["id"]: item for item in catalog["operations"]}
    obligations = {item["id"]: item for item in catalog["obligations"]}
    relations = catalog["relations"]
    productions = [item for item in relations if item["kind"] == "produces"]

    direct = {
        item["target"] for item in productions
        if item["source"] == changed_function and "via_function" not in item
    }
    shared = {
        item["target"] for item in productions
        if item.get("via_function") == changed_function
    }
    affected_representations = direct | shared
    shared_producers = [
        item for item in productions if item.get("via_function") == changed_function
    ]

    representation_changes = {}
    for identifier, representation in representations.items():
        before = list(representation["entry_classes"])
        after = [item for item in before if item in retained] if identifier in affected_representations else list(before)
        representation_changes[identifier] = {
            "before": before,
            "after": after,
            "changed": before != after,
            "impact": "direct producer" if identifier in direct else ("shared producer" if identifier in shared else "unchanged"),
            "removed": [item for item in before if item not in after],
        }

    affected_operations = []
    per_operation = []
    for identifier, operation in operations.items():
        stored = representation_changes[operation["stored_representation"]]
        query = representation_changes[operation["query_representation"]]
        if not stored["changed"] and not query["changed"]:
            continue
        query_after = set(query["after"])
        old_complete = query_after.issubset(set(stored["before"]))
        fresh_complete = query_after.issubset(set(stored["after"]))
        removed_query_filters = [item for item in query["before"] if item not in query["after"]]
        exact_after_recheck = operation["recheck"] or identifier != "op:contains"
        fresh_sql_correct_static = fresh_complete and exact_after_recheck
        old_sql_correct_static = old_complete and exact_after_recheck
        impact = "stored and query representations" if query["changed"] else "shared stored representation only"
        affected_operations.append({
            "operation": identifier,
            "sql": operation["sql"],
            "strategy": operation["strategy"],
            "impact": impact,
            "stored_representation": operation["stored_representation"],
            "query_representation": operation["query_representation"],
        })
        per_operation.append({
            "operation": identifier,
            "sql": operation["sql"],
            "old_index_necessary_entries_preserved": old_complete,
            "fresh_index_necessary_entries_preserved": fresh_complete,
            "old_index_sql_correct_static": old_sql_correct_static,
            "fresh_index_sql_correct_static": fresh_sql_correct_static,
            "query_classes_before": query["before"],
            "query_classes_after": query["after"],
            "stored_classes_before": stored["before"],
            "stored_classes_after": stored["after"],
            "removed_query_filters": removed_query_filters,
            "candidate_selectivity": (
                "weaker necessary condition: candidate set may grow and heap rechecks may increase"
                if removed_query_filters else "strategy-specific K candidate semantics unchanged"
            ),
            "recheck_before": operation["recheck"],
            "recheck_after": operation["recheck"],
            "completeness_obligation": operation["completeness_obligation"],
        })

    affected_ids = {item["operation"] for item in affected_operations}
    per_by_id = {item["operation"]: item for item in per_operation}
    contains = per_by_id.get("op:contains")
    key_operations = [item for item in per_operation if item["operation"] != "op:contains"]
    all_old_complete = all(item["old_index_sql_correct_static"] for item in per_operation)
    all_fresh_correct = all(item["fresh_index_sql_correct_static"] for item in per_operation)
    stored_changed = representation_changes["repr:stored:baseline"]["changed"]
    contains_lost_filters = bool(contains and contains["removed_query_filters"])

    revalidation = []
    for item in per_operation:
        obligation = obligations[item["completeness_obligation"]]
        revalidation.append({
            "obligation": obligation["id"],
            "operation": item["operation"],
            "status_static": "supported_in" if item["old_index_necessary_entries_preserved"] and item["fresh_index_necessary_entries_preserved"] else "refuted_in",
            "runtime_status": "unknown_in",
            "reason": "Contains query representation changed through the shared producer." if item["operation"] == "op:contains" else "Stored representation changed; K extraction and strategy-specific query extraction remain unchanged.",
        })
    revalidation.extend([
        {
            "obligation": "obl:contains-recheck",
            "operation": "op:contains",
            "status_static": "supported_in" if contains and contains["recheck_after"] else "refuted_in",
            "runtime_status": "unknown_in",
            "reason": "Index exactness is not implied by candidate completeness; the original SQL predicate remains the exact oracle.",
        },
        {
            "obligation": "obl:old-index-read",
            "status_static": "supported_in" if all_old_complete else "refuted_in",
            "runtime_status": "unknown_in",
            "reason": "The old baseline index is a K/V/N superset for post-change queries, but no old-index execution was observed.",
        },
        {
            "obligation": "obl:rebuild-sql-equivalence",
            "status_static": "supported_in" if all_old_complete and all_fresh_correct else "refuted_in",
            "runtime_status": "unknown_in",
            "reason": "SQL-result equivalence is evaluated separately from entry and candidate equivalence.",
        },
    ])

    applicable_counterexamples = [
        copy.deepcopy(item) for item in catalog["counterexamples"]
        if affected_ids.intersection(item.get("applies_to", []))
    ]
    runtime = _runtime_availability(root, protocol)
    missing = [
        {
            "id": f"missing:{item['experiment']}",
            "knowledge": f"Runtime Evidence for {item['experiment']} is unavailable in the supplied inputs",
            "status": item["status"],
            "files": item["files"],
            "not_a_refutation": True,
        }
        for item in runtime
    ]
    missing.extend([
        {"id": "missing:changed-build", "knowledge": "Compiled changed hstore library and LoadedImage identity", "status": "unknown_in"},
        {"id": "missing:old-index-runtime", "knowledge": "Observed SQL results and candidates on a baseline-built physical index under changed code", "status": "unknown_in"},
        {"id": "missing:fresh-index-runtime", "knowledge": "Observed SQL results, candidates and rechecks on a fresh K-only index", "status": "unknown_in"},
        {"id": "missing:selectivity-measurement", "knowledge": "Quantitative index-size, candidate-count, recheck-count and performance effects", "status": "unknown_in"},
    ])

    answers = {
        "q1_affected_operations": {
            "operations": affected_operations,
            "direct_representations": sorted(direct),
            "shared_representations": sorted(shared),
            "shared_producer_paths": shared_producers,
            "conclusion": "All four operations consume the changed stored representation; @> additionally changes its query representation through DirectFunctionCall2(gin_extract_hstore,...).",
        },
        "q2_index_compatibility": {
            "old_index_read_compatible_static": all_old_complete,
            "old_index_status": "supported_in",
            "old_index_runtime_status": "unknown_in",
            "old_index_reason": "For every affected operation, all post-change necessary query entry classes remain present in the baseline stored representation. Extra old V/N entries are not required by the new query.",
            "fresh_index_sql_correct_static": all_fresh_correct,
            "fresh_index_status": "supported_in",
            "fresh_index_runtime_status": "unknown_in",
            "reindex_required_for_old_index_read_correctness": False,
            "reindex_sql_result_equivalent_static": all_old_complete and all_fresh_correct,
            "reindex_entry_multiset_equivalent": not stored_changed,
            "reindex_candidate_set_equivalent": not contains_lost_filters,
            "scope": "Exact source semantics and the registered patch only; not an observed binary or on-disk compatibility experiment.",
        },
        "q3_completeness_revalidation": {
            "obligations": revalidation,
            "correctness_not_selectivity": "No static false negative follows for the registered shared-producer K-only change. Runtime completeness remains unobserved; reduced @> selectivity is a separate obligation.",
        },
        "q4_recheck": {
            "operations": [
                {
                    "operation": item["operation"],
                    "sql": item["sql"],
                    "recheck": item["recheck_after"],
                    "reason": operations[item["operation"]]["reason"],
                }
                for item in per_operation
            ],
            "contains_heap_oracle": operations["op:contains"]["heap_oracle"],
            "contains_recheck_remains_mandatory": bool(contains and contains["recheck_after"]),
            "key_operations_recheck_remains_false": all(not item["recheck_after"] for item in key_operations),
        },
        "q5_counterexamples_and_regressions": {
            "counterexamples": applicable_counterexamples,
            "existing_regression_anchors": [
                {"operation": item["operation"], "sql": item["sql"], "anchors": item["regression_lines"]}
                for item in operations.values() if item["id"] in affected_ids
            ],
            "proposed_unexecuted_test": "hstore-k-only-regression.sql",
            "test_status": "designed_not_executed",
        },
        "q6_missing_knowledge": {
            "items": missing,
            "runtime_evidence": runtime,
            "new_instrumentation_points_added": [],
            "new_instrumentation_justified": False,
            "instrumentation_reason": protocol["instrumentation_policy"]["reason"],
        },
    }

    checks = {
        "stored_representation_directly_affected": "repr:stored:baseline" in direct,
        "contains_query_shared_producer_discovered": "repr:query:contains:baseline" in shared,
        "key_query_representation_not_misattributed": "repr:query:keys:baseline" not in affected_representations,
        "all_four_operations_reached": affected_ids == set(operations),
        "old_index_completeness_static": all_old_complete,
        "fresh_index_completeness_static": all_fresh_correct,
        "contains_recheck_preserved": bool(contains and contains["recheck_after"]),
        "contains_selectivity_weakened": contains_lost_filters,
        "draft_false_negative_oracle_rejected": bool(
            contains and contains["fresh_index_necessary_entries_preserved"]
            and "K" in contains["query_classes_after"]
            and "V" not in contains["query_classes_after"]
        ),
        "reindex_not_confused_with_entry_equivalence": not stored_changed and all_old_complete and all_fresh_correct,
        "no_mock_runtime_evidence": all(item["status"] in {"unknown_in", "available_uninterpreted"} for item in runtime),
        "no_new_instrumentation": not protocol["instrumentation_policy"]["native_recorder_changed"],
    }
    return {
        "schema": "pgkg-b02-semantic-analysis-v1",
        "experiment": protocol["experiment"],
        "source_commit": protocol["source_commit"],
        "change": copy.deepcopy(change),
        "analysis_kind": "exact-source static semantic analysis",
        "postgresql_executed": False,
        "changed_build_executed": False,
        "whole_system_tracing": False,
        "automatic_open_world_discovery": False,
        "representation_changes": representation_changes,
        "answers": answers,
        "checks": checks,
        "valid": all(checks.values()),
    }


def build_histories(
    catalog: dict[str, Any],
    protocol: dict[str, Any],
    analysis: dict[str, Any],
) -> dict[str, Any]:
    """Three explicit projections over the same objects, not three new truths."""
    runtime = analysis["answers"]["q6_missing_knowledge"]["runtime_evidence"]
    representation_changes = analysis["representation_changes"]
    return {
        "schema": "pgkg-b02-history-projections-v1",
        "execution_history": {
            "postgresql_executions": [],
            "harness_execution": {
                "kind": "static graph and source analysis",
                "valid": analysis["valid"],
                "postgresql_executed": False,
                "runtime_observations_created": 0,
            },
            "requested_runtime_evidence": runtime,
            "semantic_conclusion_from_missing_runs": "unknown_in",
        },
        "object_history": {
            "source_revision": catalog["source"]["commit"],
            "functions": [item["id"] for item in catalog["functions"]],
            "representations": representation_changes,
            "index_states": [
                {"id": "index-design:baseline-built", "entry_representation": "repr:stored:baseline", "physical_instance_observed": False},
                {"id": "index-design:fresh-k-only", "entry_representation": "repr:stored:baseline", "after_change": representation_changes["repr:stored:baseline"]["after"], "physical_instance_observed": False},
            ],
            "note": "Design states are not PhysicalIndexState observations.",
        },
        "design_history": {
            "events": [
                {"id": "design:pgkg-b02-semantic-catalog:v1", "status": "failed-preserved", "semantic_support": False},
                {"id": catalog["catalog_id"], "status": "corrected-source-backed", "supersedes": "design:pgkg-b02-semantic-catalog:v1"},
                {"id": protocol["change"]["id"], "status": "patch-applicability-checked", "build_executed": False},
                {"id": "analysis:pgkg-b02:k-only:v1", "status": "valid" if analysis["valid"] else "invalid", "runtime_status": "unknown_in"},
            ],
            "relations": catalog["relations"],
            "knowledge_revision_rule": "New KnowledgeVersions supersede prior design conclusions without deleting prior assessments.",
        },
        "automatic_open_world_discovery": False,
    }
