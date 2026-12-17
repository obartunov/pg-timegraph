#!/usr/bin/env python3
"""Evaluate frozen PGKG-T02 oracles without modifying their statements."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUN = ROOT / "evidence/runs/base-gin-context"


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def dump(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def partition_fingerprint(partition: dict) -> dict:
    return {
        "scan": [entry["pointer"] for entry in partition["scan_entries"]],
        "required": [entry["pointer"] for entry in partition["required_entries"]],
        "additional": [entry["pointer"] for entry in partition["additional_entries"]],
    }


def stored_key_sets(trace_path: Path, tag: str) -> dict[str, set[int]]:
    result: dict[str, set[int]] = {}
    pending: dict[str, str] = {}
    for row in rows(trace_path):
        if row.get("tag") != tag or row.get("name") != "generate_trgm":
            continue
        if row.get("phase") == "enter":
            pending[row["tag"]] = row["data"]["hex"]
        elif row.get("phase") == "leave":
            source_hex = pending.pop(row["tag"])
            source = bytes.fromhex(source_hex).decode("utf-8")
            # gin_extract_query returns the numeric packed key. T01's
            # uint32_le labels the three in-memory bytes in reverse order;
            # int(hex, 16) is the matching numeric representation.
            result[source] = {int(entry["hex"], 16) for entry in row["data"]["trgm"]["keys"]}
    return result


def evaluate_files(root: Path = ROOT) -> dict:
    protocol = load(root / "protocol.json")
    run = load(root / "evidence/runs/base-gin-context/run.json")
    results = load(root / "evidence/runs/base-gin-context/results.json")
    trace = rows(root / "evidence/runs/base-gin-context/trace.enriched.jsonl")
    workload_analysis = {}
    for name, spec in protocol["workloads"].items():
        tag = name + "-gin"
        events = [row for row in trace if row.get("tag") == tag and row.get("name") == "gin_trgm_triconsistent" and row.get("phase") == "enter"]
        organization = [row for row in events if row["data"]["phase"] == "scan_organization"]
        candidates = [row for row in events if row["data"]["phase"].startswith("candidate_")]
        exact_candidates = [row for row in candidates if row["data"]["phase"] == "candidate_exact_or_page"]
        mapping = results[name]["ctid_to_id"]
        candidate_ids = [mapping.get(row["data"]["tid"]["ctid"]) for row in exact_candidates]
        start_leaves = [row for row in trace if row.get("tag") == tag and row.get("name") == "startScanKey" and row.get("phase") == "leave"]
        partitions_valid = len(start_leaves) == 1
        expected_fingerprint = None
        if partitions_valid:
            partition = start_leaves[0]["data"]["partition"]
            expected_fingerprint = partition_fingerprint(partition)
            scan = set(expected_fingerprint["scan"])
            required = set(expected_fingerprint["required"])
            additional = set(expected_fingerprint["additional"])
            partitions_valid = (
                partition["nrequired"] + partition["nadditional"] == partition["nentries"]
                and required.isdisjoint(additional)
                and required | additional == scan
                and len(required) == partition["nrequired"]
                and len(additional) == partition["nadditional"]
            )
            for row in exact_candidates:
                if partition_fingerprint(row["data"]["partition"]) != expected_fingerprint:
                    partitions_valid = False
        workload_analysis[name] = {
            "sql_reproduced": results[name]["seq"] == spec["expected_seq"] and results[name]["gin"] == spec["expected_gin"] and results[name]["plan_uses_required_index"],
            "first_callback_is_scan_organization": bool(events) and events[0]["data"]["phase"] == "scan_organization",
            "organization_valid": len(organization) == 1 and organization[0]["data"]["tid"] is None and 2 in organization[0]["data"]["check_codes"] and organization[0]["data"]["caller"]["resolved_function"] == "startScanKey",
            "lost_id_absent_from_candidates": spec["lost_id"] not in candidate_ids,
            "returned_ids_have_candidate_calls": set(candidate_ids) == set(spec["expected_gin"]),
            "candidate_maps_exact": bool(exact_candidates) and len(exact_candidates) == len(candidates) and all(2 not in row["data"]["check_codes"] and row["data"]["tid"]["exact"] for row in exact_candidates),
            "partitions_valid": partitions_valid,
            "candidate_ids": candidate_ids,
            "events": [
                {
                    "call_id": row["data"]["call_id"], "phase": row["data"]["phase"],
                    "check_codes": row["data"]["check_codes"], "tid": row["data"]["tid"],
                    "id": None if row["data"]["tid"] is None else mapping.get(row["data"]["tid"]["ctid"]),
                    "caller": row["data"]["caller"],
                }
                for row in events
            ],
            "partition_fingerprint": expected_fingerprint,
        }

    # Compose observed stored and query key sets to derive what a per-document
    # map would be if the lost document were presented. This is a static derived
    # contrast, explicitly not an observed callback.
    stored_sources = {
        "sigma": stored_key_sets(root / "evidence/t01-traces/base-sigma.jsonl", "build-gin"),
        "turkish": stored_key_sets(root / "evidence/t01-traces/additional-cases.jsonl", "turkish-build-gin"),
        "nondet": stored_key_sets(root / "evidence/t01-traces/additional-cases.jsonl", "nondet-build-gin"),
    }
    lost_strings = {"sigma-like": "ΟΔΟΣΑ", "sigma-regex": "ΟΔΟΣ", "turkish-ilike": "İSTANBUL", "nondet-equality": "ﬁle", "nondet-like": "ﬁle"}
    source_names = {"sigma-like": "sigma", "sigma-regex": "sigma", "turkish-ilike": "turkish", "nondet-equality": "nondet", "nondet-like": "nondet"}
    for name in protocol["workloads"]:
        tag = name + "-gin"
        extracts = [row for row in trace if row.get("tag") == tag and row.get("name") == "gin_extract_query_trgm" and row.get("phase") == "leave"]
        query_keys = extracts[-1]["data"]["entries_uint32_le"]
        stored = stored_sources[source_names[name]][lost_strings[name]]
        hypothetical = [int(key in stored) for key in query_keys]
        workload_analysis[name]["derived_not_observed_lost_document_check"] = hypothetical
        workload_analysis[name]["query_keys"] = query_keys
        workload_analysis[name]["stored_keys_for_lost_document"] = sorted(stored)

    t01_additional = load(root / "evidence/extraction/t01-additional.json")
    t01_sigma = load(root / "evidence/extraction/t01-sigma.json")
    t02_extraction = load(root / "evidence/extraction/t02-context.json")
    prereg = load(root / "preregistration.json")
    extraction_t01_insufficient = all(item["status"] == "insufficient_evidence" and not item["candidates"] for item in (t01_additional, t01_sigma))
    extraction_t02_valid = (
        t02_extraction["status"] == "candidate_emitted"
        and len(t02_extraction["candidates"]) == 1
        and t02_extraction["candidates"][0]["id"] == prereg["preextraction_candidate"]
        and prereg["preextraction_candidate_absent"]
        and t02_extraction["guided_by_external_review"]
        and not t02_extraction["automatic_open_world_discovery"]
    )

    oracle = {
        "scan-organization-is-not-document-check": all(item["first_callback_is_scan_organization"] and item["organization_valid"] for item in workload_analysis.values()),
        "lost-row-never-reaches-candidate-consistent": all(item["sql_reproduced"] and item["lost_id_absent_from_candidates"] and item["returned_ids_have_candidate_calls"] for item in workload_analysis.values()),
        "candidate-maps-are-exact-in-this-scope": all(item["candidate_maps_exact"] for item in workload_analysis.values()),
        "required-additional-partition-is-observable": all(item["partitions_valid"] for item in workload_analysis.values()),
        "t01-per-tid-gin-claims-require-retraction": all(item["organization_valid"] and item["lost_id_absent_from_candidates"] for item in workload_analysis.values()),
        "t01-bool-traces-cannot-support-new-ternary-extraction": extraction_t01_insufficient,
        "t02-contrast-extracts-unregistered-obligation": extraction_t02_valid,
    }
    predictions = {name: {"status": "supported_in" if passed else "refuted_in", "oracle_passed": passed} for name, passed in oracle.items()}
    return {
        "schema": "pgkg-t02-evaluation-v1",
        "valid": run["valid"] and all(oracle.values()),
        "run_valid": run["valid"],
        "predictions": predictions,
        "workloads": workload_analysis,
        "extraction": {"t01_insufficient": extraction_t01_insufficient, "t02_valid": extraction_t02_valid, "candidate": prereg["preextraction_candidate"]},
        "scope": protocol["limits"],
    }


def main() -> int:
    evaluation = evaluate_files()
    dump(ROOT / "evaluation.json", evaluation)
    dump(ROOT / "evidence/analysis/evaluation.json", evaluation)
    dump(ROOT / "workload-analysis.json", evaluation["workloads"])
    print(json.dumps({"valid": evaluation["valid"], "predictions": evaluation["predictions"], "derived_not_observed": {name: item["derived_not_observed_lost_document_check"] for name, item in evaluation["workloads"].items()}, "candidate_ids": {name: item["candidate_ids"] for name, item in evaluation["workloads"].items()}}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if evaluation["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
