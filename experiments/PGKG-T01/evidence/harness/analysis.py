#!/usr/bin/env python3
"""Evaluate frozen T01 predictions without modifying their oracles."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def dump(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def evaluate_files(root: Path = ROOT) -> dict:
    protocol = load(root / "protocol.json")
    runs = {name: load(root / "evidence/runs" / name / "results.json") for name in ("base", "0001", "0001+0002", "history-before", "history-after")}
    run_meta = {name: load(root / "evidence/runs" / name / "run.json") for name in runs}
    env = load(root / "evidence/runs/base/runtime-environment.json")
    lower = load(root / "evidence/runs/base/lowercase.json")
    checks = {}

    checks["icu-runtime-identity"] = {
        "passed": all(any(soname in line for line in env["icu_maps"]) for soname in ("libicuuc.so.72.1", "libicui18n.so.72.1")) and env["icu_package"] == "libicu72 72.1-3+deb12u1 amd64",
        "observed": {"icu_maps": env["icu_maps"], "package": env["icu_package"], "icu_unicode_version_not_release": env["icu_unicode_version"]},
    }
    checks["sigma-lowercase"] = {
        "passed": lower["ΟΔΟΣ"]["lower"] == "οδος" and lower["ΟΔΟΣΑ"]["lower"] == "οδοσα" and "U+03C2" in lower["ΟΔΟΣ"]["lower_codepoints"] and "U+03C3" in lower["ΟΔΟΣΑ"]["lower_codepoints"],
        "observed": lower,
    }
    for name, workload in (("sigma-base-like", "sigma-like"), ("sigma-base-regex", "sigma-regex")):
        expected = protocol["predictions"][name]["oracle"]
        observed = {method: runs["base"][workload][method]["ids"] for method in ("seq", "gin", "gist")}
        checks[name] = {"passed": observed == expected, "expected": expected, "observed": observed}
    expected = protocol["predictions"]["cf-0001-turkish-column"]["oracle"]
    observed = {variant: {method: runs[variant]["turkish-column-ilike"][method]["ids"] for method in ("seq", "gin", "gist")} for variant in ("base", "0001")}
    checks["cf-0001-turkish-column"] = {"passed": observed == expected, "expected": expected, "observed": observed}
    not_universal_observed = {}
    for variant in ("0001", "0001+0002"):
        not_universal_observed[variant] = {
            "sigma-like-index": [runs[variant]["sigma-like"][method]["ids"] for method in ("gin", "gist")],
            "sigma-regex-index": [runs[variant]["sigma-regex"][method]["ids"] for method in ("gin", "gist")],
            "nondet-equality-index": [runs[variant]["nondeterministic-equality"][method]["ids"] for method in ("gin", "gist")],
        }
    not_universal_passed = all(
        item["sigma-like-index"] == [[0], [0]] and item["sigma-regex-index"] == [[1], [1]] and item["nondet-equality-index"] == [[16, 17], [16, 17]]
        for item in not_universal_observed.values()
    )
    checks["cf-0001-not-universal"] = {"passed": not_universal_passed, "observed": not_universal_observed}
    history_observed = {}
    for variant in ("history-before", "history-after"):
        history_observed[variant] = {workload: {method: runs[variant][workload][method]["ids"] for method in ("seq", "gin", "gist")} for workload in ("sigma-like", "sigma-regex")}
    history_passed = (
        all(history_observed["history-before"][w][m] == [0, 1] for w in ("sigma-like", "sigma-regex") for m in ("seq", "gin", "gist"))
        and all(history_observed["history-after"][w]["seq"] == [0, 1] for w in ("sigma-like", "sigma-regex"))
        and all(history_observed["history-after"]["sigma-like"][m] == [0] for m in ("gin", "gist"))
        and all(history_observed["history-after"]["sigma-regex"][m] == [1] for m in ("gin", "gist"))
    )
    checks["history-fb1a-boundary"] = {"passed": history_passed, "observed": history_observed}
    predictions = {name: {"status": "supported_in" if item["passed"] else "refuted_in", **item} for name, item in checks.items()}
    return {
        "schema": "pgkg-t01-evaluation-v1",
        "valid": all(item["valid"] for item in run_meta.values()) and all(item["passed"] for item in checks.values()),
        "mode": protocol["mode"], "predictions_modified_after_observation": False,
        "predictions": predictions,
        "scope": {"builds": list(runs), "host": "one Linux/ICU 72.1 environment", "generalization": "none beyond registered workloads"},
    }


def main() -> int:
    evaluation = evaluate_files()
    dump(ROOT / "evaluation.json", evaluation)
    strategies = load(ROOT / "evidence/runs/all-strategies/results.json")
    multipage = load(ROOT / "evidence/runs/all-strategies/multipage-gist.json")
    reindex = load(ROOT / "evidence/runs/reindex-0001/results.json")
    candidate_models = {
        "schema": "pgkg-t01-candidate-models-v1",
        "status": "analytical models over observed keys; not claimed as new runtime index executions",
        "sigma-like": {
            "observed_stored_keys": {
                "0": ["οδο", "δος"], "1": ["οδο", "δοσ"]
            },
            "current_required": ["οδο", "δος"], "current_candidates": [0],
            "prefix_only_required": ["οδο"], "prefix_only_candidates": [0, 1],
            "or_required": "οδο AND (δος OR δοσ)", "or_candidates": [0, 1],
            "full_fallback_candidates": [0, 1],
            "incremental_candidates": 1,
            "limits": ["The example does not prove οδο safe for arbitrary Unicode contexts.", "No selectivity or latency extrapolation."],
        },
        "nondeterministic-equality": {
            "current_candidates": [16, 17], "full_fallback_candidates": [15, 16, 17], "incremental_candidates": 1,
            "reason": "ICU equality accepts ﬁle but its observed key set differs from file; no query-only subset is certified here.",
        },
        "turkish-0001": {
            "old_index_candidates": reindex["old_index"]["t01_gin"]["index"],
            "after_reindex_candidates": reindex["after_reindex"]["t01_gin"]["index"],
            "reindex_required_for_stored_transform_fix": True,
        },
    }
    dump(ROOT / "candidate-models.json", candidate_models)
    failures = []
    for path in sorted((ROOT / "failed-attempts").glob("*")):
        if path.is_dir():
            failures.append({"path": path.name, "preserved": True, "kind": "harness-or-observer-failure", "accepted_as_semantic_refutation": False})
    manifest = {"schema": "pgkg-t01-failure-manifest-v1", "failures": failures, "predictions_modified": False, "note": "Failed instrumentation, invalid plans and setup failures are preserved separately from valid semantic observations."}
    dump(ROOT / "failed-attempts/manifest.json", manifest)
    summary = {
        "schema": "pgkg-t01-summary-v1", "evaluation_valid": evaluation["valid"],
        "prediction_statuses": {name: item["status"] for name, item in evaluation["predictions"].items()},
        "strategy_losses": {name: {method: item[method]["losses"] for method in ("gin", "gist")} for name, item in strategies.items() if "gin" in item},
        "distance_order_equal": {name: item["same_distance_order"] for name, item in strategies.items() if name.startswith(("2-", "8-", "10-"))},
        "multipage_gist": multipage,
        "old_index_reindex": {phase: {table: value["index"] for table, value in reindex[phase].items()} for phase in ("old_index", "after_reindex")},
        "failed_attempts": len(failures),
    }
    dump(ROOT / "summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if evaluation["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
