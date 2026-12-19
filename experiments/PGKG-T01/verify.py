#!/usr/bin/env python3
"""Independently recompute T01 oracles and verify evidence and hash chains."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parents[1]
sys.path.insert(0, str(PROJECT))
sys.path.insert(0, str(ROOT))
from analysis import evaluate_files  # noqa: E402
from timegraph.core import TimeGraph  # noqa: E402


def sha256(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def main() -> int:
    evaluation = evaluate_files()
    tg = TimeGraph(PROJECT / "demo/t01-timegraph.db")
    chain = tg.store.verify()
    finalization = json.loads((ROOT / "finalization.json").read_text(encoding="utf-8"))
    prereg_export = json.loads((PROJECT / "demo/t01-preregistration-export.json").read_text(encoding="utf-8"))
    missing, mismatched = [], []
    checked = 0
    for item in tg.store.objects("Evidence"):
        if item["payload"].get("experiment") != "PGKG-T01":
            continue
        path = ROOT / "evidence" / item["payload"]["path"]
        if not path.is_file():
            missing.append(item["payload"]["path"])
        elif sha256(path) != item["payload"]["sha256"]:
            mismatched.append(item["payload"]["path"])
        else:
            checked += 1
    assessments = {item["id"]: item for item in tg.store.objects("Assessment")}
    assessment_status = {}
    for name, claim_id in json.loads((ROOT / "preregistration.json").read_text(encoding="utf-8"))["predictions"].items():
        found = [item for item in assessments.values() for edge in tg.store.relations(kind="assesses", source=item["id"]) if edge["target"] == claim_id]
        status = sorted({item["payload"]["status"] for item in found})
        assessment_status[name] = status
    failure_manifest = json.loads((ROOT / "failed-attempts/manifest.json").read_text(encoding="utf-8"))
    failures_preserved = all((ROOT / "failed-attempts" / item["path"]).exists() for item in failure_manifest["failures"])
    recheck = tg.recheck_set(finalization["changes"]["fb1a"])
    checks = {
        "evaluation_valid": evaluation["valid"],
        "hash_chain_valid": chain["valid"],
        "final_head_matches": chain["head"] == finalization["head"],
        "preregistration_had_zero_observations": not any(item["kind"] == "Observation" for item in prereg_export["objects"]),
        "all_evidence_hashes_valid": not missing and not mismatched,
        "all_prediction_assessments_supported": all(value == ["supported_in"] for value in assessment_status.values()),
        "failed_attempts_preserved": failures_preserved,
        "registered_recheck_available": len(recheck["claims"]) >= len(assessment_status),
        "reconstruction_not_blind": prereg_export["objects"] and json.loads((ROOT / "protocol.json").read_text(encoding="utf-8"))["blinding_executed"] is False,
    }
    report = {
        "schema": "pgkg-t01-independent-verification-v1", "valid": all(checks.values()), "checks": checks,
        "evidence_checked": checked, "missing": missing, "mismatched": mismatched,
        "assessment_status": assessment_status, "head": chain["head"],
        "recheck_claims": len(recheck["claims"]), "failed_attempts": len(failure_manifest["failures"]),
    }
    (ROOT / "independent-verification.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
