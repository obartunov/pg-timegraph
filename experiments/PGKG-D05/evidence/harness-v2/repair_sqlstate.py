#!/usr/bin/env python3
"""Preserve collector-v1 derivations and reparse SQLSTATE from unchanged raw files."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    if (ROOT / "collection-registration.json").exists():
        raise RuntimeError("refusing to repair after harness registration")
    protocol = load(ROOT / "protocol.json")
    harness = ROOT / "evidence/harness-v2"
    harness.mkdir(exist_ok=True)
    repairs = []
    for planned in protocol["run_order"]:
        run_dir = ROOT / "evidence/runs" / planned["run_id"]
        path = run_dir / "run.json"
        run = load(path)
        if run["valid"]:
            continue
        if run["validity_checks"] != {**run["validity_checks"], "sql_result_observed": False}:
            raise RuntimeError(f"unexpected validity state: {planned['run_id']}")
        if any(not value for key, value in run["validity_checks"].items() if key != "sql_result_observed"):
            raise RuntimeError(f"parser repair must not hide another failure: {planned['run_id']}")
        stderr_path = run_dir / "second-inserter.stderr"
        stderr = stderr_path.read_text(encoding="utf-8")
        match = re.search(r"SQLSTATE:\s*([0-9A-Z]{5})", stderr)
        if match is None:
            match = re.search(r"^ERROR:\s*([0-9A-Z]{5})", stderr, re.MULTILINE)
        if match is None:
            raise RuntimeError(f"raw SQLSTATE is still unavailable: {planned['run_id']}")
        original_path = run_dir / "run.derived-v1.json"
        if original_path.exists():
            raise RuntimeError(f"original derivation already preserved: {original_path}")
        raw_paths = [run_dir / "second-inserter.stdout", stderr_path,
                     run_dir / "frida-messages.json", run_dir / "final-rows.json"]
        raw_before = {item.name: sha256(item) for item in raw_paths}
        shutil.copyfile(path, original_path)
        original = load(original_path)
        if original["result"]["sqlstate"] is not None:
            raise RuntimeError("repair is limited to collector-v1 missing SQLSTATE")
        run["result"]["sqlstate"] = match.group(1)
        run["result"]["completion"] = "error"
        run["validity_checks"]["sql_result_observed"] = True
        run["valid"] = all(run["validity_checks"].values())
        run["validity_derivation"] = {
            "version": "v2",
            "original_derived_file": "run.derived-v1.json",
            "reason": "Collector v1 expected 'SQLSTATE:' but psql VERBOSITY verbose emitted 'ERROR:  23505:'.",
            "rule": "Parse SQLSTATE from unchanged stderr; retain every other validity guard and all raw observations.",
            "raw_files_modified": False,
            "raw_sha256": raw_before,
            "workload_rerun": False,
            "predictions_modified": False,
        }
        write(path, run)
        raw_after = {item.name: sha256(item) for item in raw_paths}
        if raw_before != raw_after:
            raise RuntimeError("raw evidence changed during parser repair")
        repairs.append({"run_id": run["run_id"], "before": original["result"],
                        "after": run["result"], "valid_before": original["valid"],
                        "valid_after": run["valid"], "raw_sha256": raw_before})
    if len(repairs) != 2:
        raise RuntimeError(f"expected exactly two parser repairs, got {len(repairs)}")
    log = {
        "schema": "pgkg-d05-sqlstate-repair-v1",
        "repairs": repairs,
        "raw_workloads_rerun": 0,
        "predictions_modified": False,
        "uncontrolled_mechanism_disclosure": "psql verbose stderr contains LOCATION: _bt_check_unique; blinding was not executed.",
    }
    write(harness / "sqlstate-repair.json", log)
    print(json.dumps({"repaired_runs": [item["run_id"] for item in repairs],
                      "raw_workloads_rerun": 0, "predictions_modified": False}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
