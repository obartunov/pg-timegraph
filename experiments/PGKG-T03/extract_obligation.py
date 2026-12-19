#!/usr/bin/env python3
"""Frozen callback-context-contrast-v1 extractor for PGKG-T02.

The semantic seed came from external review. This program tests whether the
observed evidence is sufficient to formalize it; it is not open-world discovery.
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

SCHEMA = "callback-context-contrast-v1"


def dump(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def extract(trace_path: Path) -> dict:
    rows = [json.loads(line) for line in trace_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    callbacks: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        data = row.get("data", {})
        if row.get("phase") != "enter":
            continue
        if "check_codes" in data or "check" in data:
            callbacks[row.get("name", "")].append(row)

    candidates = []
    insufficient = []
    negative_controls = []
    for function, events in sorted(callbacks.items()):
        raw_values = [data.get("check_codes") for event in events for data in [event.get("data", {})]]
        if not raw_values or any(values is None or any(isinstance(value, bool) or not isinstance(value, int) for value in values) for values in raw_values):
            insufficient.append({"function": function, "reason": "missing lossless raw ternary values"})
            continue
        if any(not event.get("data", {}).get("caller", {}).get("source_location") for event in events):
            insufficient.append({"function": function, "reason": "missing caller/source context"})
            continue
        organization = [event for event in events if event["data"].get("phase") == "scan_organization" and event["data"].get("tid") is None and 2 in event["data"]["check_codes"]]
        candidates_phase = [event for event in events if str(event["data"].get("phase", "")).startswith("candidate_") and event["data"].get("tid", {}) is not None and event["data"].get("tid", {}).get("exact")]
        contrasts = []
        for left in organization:
            for right in candidates_phase:
                left_caller = left["data"]["caller"]
                right_caller = right["data"]["caller"]
                if left_caller.get("module_relative") != right_caller.get("module_relative"):
                    contrasts.append((left, right))
        if not contrasts:
            negative_controls.append({"function": function, "reason": "no scan-organization/candidate contrast satisfying the frozen rule"})
            continue
        left, right = contrasts[0]
        candidates.append({
            "id": f"obligation:pgkg-t02:callback-context:{function}:v1",
            "kind": "ObligationCandidate",
            "statement": f"Interpretation of {function} entryRes and its verdict requires caller/source context. GIN_MAYBE=2 is not document presence; scan_organization has no document identity and must not be reported as a per-TID rejection.",
            "function": function,
            "extraction": SCHEMA,
            "semantic_seed": "external human review",
            "automatic_open_world_discovery": False,
            "provenance": {
                "scan_organization": {"tag": left["tag"], "call_id": left["data"]["call_id"], "check_codes": left["data"]["check_codes"], "caller": left["data"]["caller"]},
                "candidate": {"tag": right["tag"], "call_id": right["data"]["call_id"], "tid": right["data"]["tid"], "check_codes": right["data"]["check_codes"], "caller": right["data"]["caller"]},
            },
        })
    return {
        "schema": SCHEMA,
        "trace": str(trace_path),
        "status": "candidate_emitted" if candidates else "insufficient_evidence",
        "candidates": candidates,
        "insufficient": insufficient,
        "negative_controls": negative_controls,
        "guided_by_external_review": True,
        "automatic_open_world_discovery": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("trace", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = extract(args.trace)
    dump(args.output, result)
    print(json.dumps({"status": result["status"], "candidates": [item["id"] for item in result["candidates"]], "insufficient": result["insufficient"], "negative_controls": result["negative_controls"]}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
