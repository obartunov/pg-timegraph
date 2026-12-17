from __future__ import annotations

import json
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
ROOT = PROJECT / "experiments/PGKG-T02"


def load(relative: str):
    return json.loads((ROOT / relative).read_text(encoding="utf-8"))


def trace():
    return [json.loads(line) for line in (ROOT / "evidence/runs/base-gin-context/trace.enriched.jsonl").read_text(encoding="utf-8").splitlines()]


class TestPgkgT02(unittest.TestCase):
    def test_preregistration_and_exact_build(self):
        prereg = load("preregistration.json")
        self.assertEqual(prereg["runtime_observations_recorded"], 0)
        self.assertEqual(len(prereg["predictions"]), 7)
        self.assertTrue(prereg["preextraction_candidate_absent"])
        self.assertTrue(prereg["build"]["exact_t01_binary_reproduction"])

    def test_raw_ternary_scan_organization(self):
        evaluation = load("evaluation.json")
        self.assertTrue(evaluation["valid"])
        expected = {
            "sigma-like": [2, 0],
            "sigma-regex": [0, 2],
            "turkish-ilike": [2, 2, 0, 2, 2, 2],
            "nondet-equality": [0, 2, 2, 2, 2],
            "nondet-like": [0, 2],
        }
        for name, check in expected.items():
            event = evaluation["workloads"][name]["events"][0]
            self.assertEqual(event["phase"], "scan_organization")
            self.assertEqual(event["check_codes"], check)
            self.assertIsNone(event["tid"])
            self.assertEqual(event["caller"]["resolved_function"], "startScanKey")

    def test_lost_ids_never_reach_candidate_phase(self):
        evaluation = load("evaluation.json")
        expected_candidates = {"sigma-like": [0], "sigma-regex": [1], "turkish-ilike": [9], "nondet-equality": [16, 17], "nondet-like": [16, 17]}
        for name, ids in expected_candidates.items():
            workload = evaluation["workloads"][name]
            self.assertEqual(workload["candidate_ids"], ids)
            self.assertTrue(workload["lost_id_absent_from_candidates"])
            self.assertTrue(workload["candidate_maps_exact"])

    def test_required_additional_partition(self):
        evaluation = load("evaluation.json")
        for workload in evaluation["workloads"].values():
            self.assertTrue(workload["partitions_valid"])
            fingerprint = workload["partition_fingerprint"]
            self.assertEqual(set(fingerprint["required"]) | set(fingerprint["additional"]), set(fingerprint["scan"]))
            self.assertFalse(set(fingerprint["required"]) & set(fingerprint["additional"]))

    def test_derived_maps_are_not_observed_callbacks(self):
        evaluation = load("evaluation.json")
        names = ("sigma-like", "sigma-regex", "turkish-ilike", "nondet-equality", "nondet-like")
        actual = [evaluation["workloads"][name]["derived_not_observed_lost_document_check"] for name in names]
        self.assertEqual(actual, [[1, 0], [0, 1], [1, 1, 0, 1, 1, 1], [0, 0, 0, 0, 1], [0, 0]])

    def test_guided_extraction_requires_new_evidence(self):
        old = load("evidence/extraction/t01-additional.json")
        new = load("evidence/extraction/t02-context.json")
        self.assertEqual(old["status"], "insufficient_evidence")
        self.assertFalse(old["candidates"])
        self.assertEqual(new["status"], "candidate_emitted")
        self.assertEqual(len(new["candidates"]), 1)
        self.assertTrue(new["guided_by_external_review"])
        self.assertFalse(new["automatic_open_world_discovery"])

    def test_retraction_archive_and_independent_verification(self):
        final = load("finalization.json")
        verification = load("independent-verification.json")
        self.assertEqual(final["evidence_relocations"], 4)
        self.assertTrue(verification["valid"])
        self.assertTrue(all(verification["checks"].values()))
        self.assertEqual(verification["archived_recoveries"], 4)
        self.assertGreaterEqual(verification["failed_attempts"], 12)


if __name__ == "__main__":
    unittest.main()
