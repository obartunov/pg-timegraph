"""Generic TimeGraph operations; no PostgreSQL-specific fields live here."""

from __future__ import annotations

import json
from collections import deque
from pathlib import Path
from typing import Any, Iterable

from .store import Store, ValidationError, digest


ASSESSMENT_STATUSES = {"proved_under", "refuted_in", "supported_in", "unknown_in"}
CONSISTENT_CUTS = {"atomic", "consistent-cut"}
PROVENANCE_RELATIONS = {
    "applies_to",
    "assesses",
    "built_from",
    "contains",
    "depends_on",
    "derived_from",
    "generated_by",
    "loads",
    "models",
    "observes",
    "supersedes",
    "supported_by",
    "uses",
}
DEPENDENCY_RELATIONS = {"applies_to", "depends_on", "derived_from", "supported_by"}


def object_id(namespace: str, value: Any) -> str:
    return f"{namespace}:{digest(value)[:24]}"


def obj(kind: str, object_id_value: str, payload: dict[str, Any]) -> dict[str, Any]:
    return {"id": object_id_value, "kind": kind, "payload": payload}


def rel(
    kind: str,
    source: str,
    target: str,
    payload: dict[str, Any] | None = None,
    *,
    relation_id: str | None = None,
) -> dict[str, Any]:
    payload = payload or {}
    relation_id = relation_id or object_id("relation", [kind, source, target, payload])
    return {
        "id": relation_id,
        "kind": kind,
        "source": source,
        "target": target,
        "payload": payload,
    }


class TimeGraph:
    def __init__(self, path: str | Path):
        self.store = Store(path)

    def record(
        self,
        objects: Iterable[dict[str, Any]] = (),
        relations: Iterable[dict[str, Any]] = (),
        *,
        metadata: dict[str, Any] | None = None,
        recorded_at: str | None = None,
    ) -> dict[str, Any]:
        return self.store.record(
            objects, relations, metadata=metadata, recorded_at=recorded_at
        )

    def derive_state_estimate(
        self,
        estimate_id: str,
        observation_ids: list[str],
        values: dict[str, Any],
        *,
        consistency: str = "unknown",
        certificate: dict[str, Any] | None = None,
        coverage: dict[str, Any] | None = None,
        recorded_at: str | None = None,
    ) -> dict[str, Any]:
        if not observation_ids:
            raise ValidationError("a state estimate requires at least one observation")
        for observation_id in observation_ids:
            found = self.store.get(observation_id)
            if found is None or found["kind"] != "Observation":
                raise ValidationError(f"not an Observation: {observation_id}")
        if consistency in CONSISTENT_CUTS and not certificate:
            raise ValidationError(f"{consistency} requires an explicit certificate")
        estimate = obj(
            "StateEstimate",
            estimate_id,
            {
                "values": values,
                "consistency": consistency,
                "certificate": certificate,
                "coverage": coverage or {"observations": len(observation_ids)},
                "note": "an estimate derived from observations, not the system state itself",
            },
        )
        relations = [rel("derived_from", estimate_id, item) for item in observation_ids]
        self.record([estimate], relations, metadata={"operation": "derive_state_estimate"}, recorded_at=recorded_at)
        return estimate

    def global_state_value(self, estimate_id: str, key: str) -> dict[str, Any]:
        estimate = self.store.get(estimate_id)
        if estimate is None or estimate["kind"] != "StateEstimate":
            raise ValidationError(f"not a StateEstimate: {estimate_id}")
        consistency = estimate["payload"]["consistency"]
        if consistency not in CONSISTENT_CUTS:
            return {
                "status": "unknown",
                "reason": f"state estimate consistency is {consistency}",
                "estimate": estimate_id,
                "key": key,
            }
        values = estimate["payload"]["values"]
        if key not in values:
            return {
                "status": "unknown",
                "reason": "key is outside the observed projection",
                "estimate": estimate_id,
                "key": key,
            }
        return {"status": "observed", "value": values[key], "estimate": estimate_id, "key": key}

    def assess(
        self,
        assessment_id: str,
        claim_version_id: str,
        *,
        status: str,
        scope: dict[str, Any],
        evidence_ids: list[str],
        model: dict[str, Any] | None = None,
        recorded_at: str | None = None,
    ) -> dict[str, Any]:
        if status not in ASSESSMENT_STATUSES:
            raise ValidationError(f"invalid assessment status: {status}")
        claim = self.store.get(claim_version_id)
        if claim is None or claim["kind"] != "ClaimVersion":
            raise ValidationError(f"not a ClaimVersion: {claim_version_id}")
        for evidence_id in evidence_ids:
            if self.store.get(evidence_id) is None:
                raise ValidationError(f"missing evidence object: {evidence_id}")
        assessment = obj(
            "Assessment",
            assessment_id,
            {
                "status": status,
                "scope": scope,
                "model": model,
                "note": "assessment is scoped; evidence and epistemic status are distinct",
            },
        )
        relations = [rel("assesses", assessment_id, claim_version_id)]
        relations.extend(rel("supported_by", assessment_id, item) for item in evidence_ids)
        self.record([assessment], relations, metadata={"operation": "assess"}, recorded_at=recorded_at)
        return assessment

    def new_knowledge_version(
        self,
        version_id: str,
        assessment_ids: list[str],
        *,
        previous_id: str | None = None,
        reason: str,
        recorded_at: str | None = None,
    ) -> dict[str, Any]:
        for assessment_id in assessment_ids:
            found = self.store.get(assessment_id)
            if found is None or found["kind"] != "Assessment":
                raise ValidationError(f"not an Assessment: {assessment_id}")
        if previous_id is not None:
            previous = self.store.get(previous_id)
            if previous is None or previous["kind"] != "KnowledgeVersion":
                raise ValidationError(f"not a KnowledgeVersion: {previous_id}")
        version = obj("KnowledgeVersion", version_id, {"reason": reason})
        relations = [rel("contains", version_id, item) for item in assessment_ids]
        if previous_id is not None:
            relations.append(rel("supersedes", version_id, previous_id))
        self.record([version], relations, metadata={"operation": "knowledge_revision"}, recorded_at=recorded_at)
        return version

    def why(self, start_id: str) -> dict[str, Any]:
        """Return a bounded provenance closure, not an assertion of truth."""
        start = self.store.get(start_id)
        if start is None:
            raise ValidationError(f"unknown object: {start_id}")
        queue: deque[str] = deque([start_id])
        if start["kind"] == "ClaimVersion":
            queue.extend(item["source"] for item in self.store.relations(kind="assesses", target=start_id))
        if start["kind"] == "KnowledgeVersion":
            queue.extend(item["target"] for item in self.store.relations(kind="contains", source=start_id))
        visited: set[str] = set()
        nodes: dict[str, dict[str, Any]] = {}
        edges: dict[str, dict[str, Any]] = {}
        missing: set[str] = set()
        while queue:
            current = queue.popleft()
            if current in visited:
                continue
            visited.add(current)
            found = self.store.get(current)
            if found is None:
                missing.add(current)
                continue
            nodes[current] = found
            for edge in self.store.relations(source=current):
                if edge["kind"] not in PROVENANCE_RELATIONS:
                    continue
                edges[edge["id"]] = edge
                if edge["target"] not in visited:
                    queue.append(edge["target"])
        return {
            "start": start_id,
            "objects": [nodes[key] for key in sorted(nodes)],
            "relations": [edges[key] for key in sorted(edges)],
            "missing": sorted(missing),
        }

    def recheck_set(self, change_id: str) -> dict[str, Any]:
        """Conservative reverse dependency closure for a registered change."""
        change = self.store.get(change_id)
        if change is None or change["kind"] != "ChangeSet":
            raise ValidationError(f"not a ChangeSet: {change_id}")
        affecting = [
            edge
            for kind in ("affects", "invalidates", "mapping_unknown")
            for edge in self.store.relations(kind=kind, source=change_id)
        ]
        affected = {edge["target"] for edge in affecting}
        results: list[dict[str, Any]] = []
        for claim in self.store.objects("ClaimVersion"):
            paths = self._dependency_paths(claim["id"], affected)
            if not paths:
                continue
            transfer = [
                edge
                for edge in self.store.relations(kind="transfer_validated", source=claim["id"])
                if edge["payload"].get("change") == change_id
            ]
            results.append(
                {
                    "claim_version": claim["id"],
                    "classification": "transfer_justified" if transfer else "recheck_required",
                    "dependency_paths": paths,
                    "transfer_evidence": [edge["target"] for edge in transfer],
                }
            )
        return {
            "change": change_id,
            "affected_objects": sorted(affected),
            "claims": sorted(results, key=lambda item: item["claim_version"]),
            "semantics": "registered dependency closure; unknown mappings expand recheck, but completeness depends on registered affects/dependencies",
        }

    def _dependency_paths(self, start: str, affected: set[str]) -> list[list[dict[str, str]]]:
        if start in affected:
            return [[]]
        queue: deque[tuple[str, list[dict[str, str]]]] = deque([(start, [])])
        visited = {start}
        paths: list[list[dict[str, str]]] = []
        while queue:
            current, path = queue.popleft()
            if current in affected and path:
                paths.append(path)
                continue
            for edge in self.store.relations(source=current):
                if edge["kind"] not in DEPENDENCY_RELATIONS or edge["target"] in visited:
                    continue
                visited.add(edge["target"])
                step = {
                    "from": current,
                    "relation": edge["kind"],
                    "to": edge["target"],
                }
                queue.append((edge["target"], path + [step]))
        return paths

    def diff_configuration(self, left_id: str, right_id: str) -> dict[str, Any]:
        left = self.store.get(left_id)
        right = self.store.get(right_id)
        for found, identifier in ((left, left_id), (right, right_id)):
            if found is None or found["kind"] != "ConfigurationState":
                raise ValidationError(f"not a ConfigurationState: {identifier}")
        left_entries = left["payload"].get("entries", {})
        right_entries = right["payload"].get("entries", {})
        added = sorted(right_entries.keys() - left_entries.keys())
        removed = sorted(left_entries.keys() - right_entries.keys())
        value_delta: dict[str, Any] = {}
        provenance_delta: dict[str, Any] = {}
        for key in sorted(left_entries.keys() & right_entries.keys()):
            a = left_entries[key]
            b = right_entries[key]
            if a.get("value") != b.get("value"):
                value_delta[key] = {"before": a.get("value"), "after": b.get("value")}
            if a.get("provenance", {}) != b.get("provenance", {}):
                provenance_delta[key] = {
                    "before": a.get("provenance", {}),
                    "after": b.get("provenance", {}),
                }
        return {
            "left": left_id,
            "right": right_id,
            "added": added,
            "removed": removed,
            "value_delta": value_delta,
            "provenance_delta": provenance_delta,
            "equal_effective_values": not value_delta and not added and not removed,
        }

    def export_dot(self) -> str:
        def quote(value: str) -> str:
            return json.dumps(value, ensure_ascii=False)

        lines = ["digraph TimeGraph {", "  rankdir=LR;", "  node [shape=box,fontsize=9];"]
        for item in self.store.objects():
            label = f"{item['kind']}\\n{item['id']}"
            lines.append(f"  {quote(item['id'])} [label={quote(label)}];")
        for edge in self.store.relations():
            lines.append(
                f"  {quote(edge['source'])} -> {quote(edge['target'])} "
                f"[label={quote(edge['kind'])},fontsize=8];"
            )
        lines.append("}")
        return "\n".join(lines) + "\n"
