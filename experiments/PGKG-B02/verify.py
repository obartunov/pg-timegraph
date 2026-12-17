#!/usr/bin/env python3
"""Verify PGKG-B02 source/build identity and bounded machine execution controls."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any


RUNS = ("mixed", "add-only-large", "add-only-small")
POSITIVE = "add-only-small"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def subsequence_positions(values: list[int], expected: list[int]) -> list[dict]:
    result = []
    for index in range(0, len(values) - len(expected) + 1):
        if values[index:index + len(expected)] == expected:
            result.append({"first_sequence": index, "sequences": list(range(index, index + len(expected)))})
    return result


def rebuild_runs(messages: list[dict]) -> list[dict]:
    enters = [item for item in messages if item.get("kind") == "enter"]
    leaves = [item for item in messages if item.get("kind") == "leave"]
    runs = []
    for enter in enters:
        run_id = enter["runId"]
        blocks = [
            dict(block)
            for item in messages
            if item.get("kind") == "blocks" and item.get("runId") == run_id
            for block in item["blocks"]
        ]
        for sequence, block in enumerate(blocks):
            block["sequence"] = sequence
        runs.append({
            "run_id": run_id,
            "thread_id": enter["threadId"],
            "leaf": enter["leaf"],
            "entered": True,
            "left": any(item.get("runId") == run_id for item in leaves),
            "ordered_blocks": blocks,
        })
    return runs


def verify_binary(root: Path, build: dict) -> dict:
    binary = root / build["binary"]["path"]
    require(sha256(binary) == build["binary"]["sha256"], "postgres binary hash mismatch")
    header = subprocess.check_output(["readelf", "-h", str(binary)], text=True)
    notes = subprocess.check_output(["readelf", "-n", str(binary)], text=True)
    symbols = subprocess.check_output(["readelf", "-sW", str(binary)], text=True)
    require("Type:" in header and "DYN " in header, "postgres binary is not ET_DYN PIE")
    require(build["binary"]["build_id"] in notes, "ELF build-id mismatch")
    target = build["target"]
    symbol_lines = [line for line in symbols.splitlines() if line.rstrip().endswith(" " + target["name"])]
    require(len(symbol_lines) == 1, "target symbol is absent or ambiguous")
    fields = symbol_lines[0].split()
    require(int(fields[1], 16) == target["rva"], "target RVA mismatch")
    require(int(fields[2]) == target["size"], "target size mismatch")
    original = root / build["target_object"]["path"]
    rebuilt = root / build["rebuilt_object"]["path"]
    require(sha256(original) == build["target_object"]["sha256"], "original object hash mismatch")
    require(sha256(rebuilt) == build["rebuilt_object"]["sha256"], "rebuilt object hash mismatch")
    require(original.read_bytes() == rebuilt.read_bytes(), "CFG rebuild changed object bytes")
    return {
        "binary_sha256": build["binary"]["sha256"],
        "build_id": build["binary"]["build_id"],
        "elf_type": "ET_DYN",
        "target": target,
        "object_rebuild_byte_identical": True,
    }


def verify_runtime(root: Path, name: str, static: dict, expected_path: list[int]) -> dict:
    directory = root / "runtime" / name
    runtime_path = directory / "runtime.json"
    runtime = load(runtime_path)
    require(runtime["schema"] == "pgkg-b02-runtime-v1", f"unsupported runtime schema: {name}")
    require(runtime["source"]["commit"] == static["source"]["commit"], f"source mismatch: {name}")
    require(runtime["build"]["sha256"] == static["build"]["binary"]["sha256"], f"binary hash mismatch: {name}")
    require(runtime["build"]["build_id"] == static["build"]["binary"]["build_id"], f"build-id mismatch: {name}")
    require(runtime["target"]["name"] == static["build"]["target"]["name"], f"target name mismatch: {name}")
    require(runtime["target"]["rva"] == static["build"]["target"]["rva"], f"target RVA mismatch: {name}")
    require(runtime["target"]["size"] == static["build"]["target"]["size"], f"target size mismatch: {name}")
    require(runtime["observer"]["compile_events_used"] is False, f"compile events used: {name}")
    require(runtime["observer"]["whole_system_trace"] is False, f"whole-system scope leaked: {name}")
    require(not runtime["agent_errors"], f"Frida agent errors: {name}")
    require(runtime["entry_count"] > 0, f"no target entries: {name}")
    require(runtime["entry_count"] == runtime["leave_count"], f"unbalanced target calls: {name}")

    raw_path = directory / runtime["raw_messages"]["path"]
    require(sha256(raw_path) == runtime["raw_messages"]["sha256"], f"raw message hash mismatch: {name}")
    messages = load(raw_path)
    require(rebuild_runs(messages) == runtime["runs"], f"runtime/raw trace mismatch: {name}")
    for filename, expected in runtime["evidence_sha256"].items():
        require(sha256(directory / filename) == expected, f"auxiliary evidence hash mismatch: {name}/{filename}")

    before = load(directory / runtime["sql"]["settings_before"])
    after = load(directory / runtime["sql"]["settings_after"])
    relation = load(directory / runtime["sql"]["relation_state"])
    require(isinstance(before, list) and isinstance(after, list), f"invalid settings rows: {name}")
    require(len(relation) == 1, f"ambiguous relation state: {name}")
    require(relation[0]["amname"] == "gin", f"not a GIN relation: {name}")
    require(relation[0]["relpersistence"] == "p", f"relation is not permanent: {name}")
    settings = {row["name"]: row for row in before}
    require(settings["wal_level"]["setting"] in {"replica", "logical"}, f"WAL prerequisite absent: {name}")
    require("RelationIsPermanent" in static["wal_prerequisite_macros"], "missing permanent-relation macro")
    require("wal_level >= WAL_LEVEL_REPLICA" in static["wal_prerequisite_macros"]["XLogIsNeeded"], "WAL macro semantics changed")

    hits = []
    blocks = 0
    for run in runtime["runs"]:
        require(run["left"], f"unterminated function run: {name}/{run['run_id']}")
        addresses = [block["startRva"] for block in run["ordered_blocks"]]
        blocks += len(addresses)
        for hit in subsequence_positions(addresses, expected_path):
            hits.append({"run_id": run["run_id"], **hit})
    observed = bool(hits)
    if name == POSITIVE:
        require(observed, "positive control did not execute guard-comparison-effect")
    else:
        require(not observed, f"negative control unexpectedly executed candidate path: {name}")
    return {
        "workload": runtime["sql"]["workload"],
        "runtime_sha256": sha256(runtime_path),
        "entries": runtime["entry_count"],
        "leaves": runtime["leave_count"],
        "ordered_blocks": blocks,
        "candidate_path_hits": hits,
        "execution_assessment": "observed-execution" if observed else "not-observed-not-refuted",
        "configuration_rows": len(before),
        "configuration_equal_before_after": before == after,
        "relation_state": relation[0],
        "wal_level": settings["wal_level"]["setting"],
        "observer": runtime["observer"],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).parent / "evidence")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    output = args.output or root / "verification.json"
    try:
        subprocess.run(
            [sys.executable, str(Path(__file__).with_name("extract_static.py")), "--root", str(root)],
            check=True, capture_output=True, text=True,
        )
        static = load(root / "static.json")
        require(static["schema"] == "pgkg-b02-static-v1", "unsupported static schema")
        binary = verify_binary(root, static["build"])
        for key, relative in static["source"]["files"].items():
            expected_key = {
                "target": "target_sha256", "constants": "constants_sha256",
                "relation_wal": "relation_wal_sha256", "xlog": "xlog_sha256",
            }.get(key)
            if expected_key:
                require(sha256(root / relative) == static["source"][expected_key], f"source hash mismatch: {relative}")
        bound = [item for item in static["candidates"] if "machine_path_rvas" in item]
        require(len(bound) == 1, f"expected one unambiguous machine-bound candidate, got {len(bound)}")
        candidate = bound[0]
        expected_path = candidate["machine_path_rvas"]
        require(len(expected_path) == 3 and len(set(expected_path)) == 3, "invalid machine candidate path")
        controls = {
            name: verify_runtime(root, name, static, expected_path) for name in RUNS
        }
        report = {
            "schema": "pgkg-b02-verification-v1",
            "valid": True,
            "source": {
                "repository": static["source"]["repository"],
                "commit": static["source"]["commit"],
                "tree": static["source"]["tree"],
                "version": static["build"]["version"],
            },
            "binary": binary,
            "candidate_extraction": {
                "scope": "manual target selection; automatic local CFG candidate enumeration",
                "guarded_candidates": len(static["candidates"]),
                "candidate": candidate,
                "caller_contexts": static["caller_contexts"],
            },
            "controls": controls,
            "limitations": static["limitations"] + [
                "Negative controls establish non-observation in those runs, never refutation of the source rule.",
                "One observed path is not a universal workload invariant.",
                "Combined SQL and VACUUM excitation does not by itself attribute an entry to a unique static caller.",
            ],
        }
    except (ValueError, KeyError, IndexError, subprocess.CalledProcessError, json.JSONDecodeError) as error:
        report = {"schema": "pgkg-b02-verification-v1", "valid": False, "error": str(error)}
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({
        "valid": report["valid"],
        "output": str(output),
        "error": report.get("error"),
        "controls": {
            name: {
                "assessment": item["execution_assessment"],
                "hits": len(item["candidate_path_hits"]),
            } for name, item in report.get("controls", {}).items()
        },
    }, indent=2))
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
