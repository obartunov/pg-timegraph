from __future__ import annotations

import json
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
ROOT = PROJECT / "experiments/PGKG-T03"


def load(relative: str):
    return json.loads((ROOT / relative).read_text(encoding="utf-8"))


class TestPgkgT03(unittest.TestCase):
    def test_preregistration_exact_build_and_unchanged_extractor(self):
        prereg = load("preregistration.json")
        evaluation = load("evaluation.json")
        self.assertEqual(prereg["runtime_observations_recorded"], 0)
        self.assertEqual(len(prereg["predictions"]), 7)
        self.assertTrue(prereg["build"]["exact_t02_binary_reproduction"])
        self.assertTrue(evaluation["contexts"]["extraction"]["unchanged_from_t02"])
        self.assertFalse(evaluation["extractor_modified_after_observation"])

    def test_pending_direct_boolean_and_prefilter(self):
        context = load("evaluation.json")["contexts"]["pending-direct"]
        self.assertEqual(context["callback_results"], {"1": 1, "2": 0})
        self.assertEqual(context["prefilter_false_ids"], [3])
        self.assertEqual(context["main_candidate_ids"], [0])

    def test_pending_shim_maybe_is_wrapper_projection(self):
        context = load("evaluation.json")["contexts"]["pending-tri-only"]
        self.assertEqual(context["callback_results"], {"1": 2, "2": 0})
        self.assertEqual(context["shim_results"]["1"]["result_code"], 1)
        self.assertEqual(context["shim_results"]["1"]["recheck_cur_item_code"], 1)
        self.assertEqual(context["shim_results"]["2"]["result_code"], 0)

    def test_main_shim_enumerates_boolean_combinations(self):
        context = load("evaluation.json")["contexts"]["main-bool-only-shim"]
        self.assertEqual(context["shim_scan_organization"], 2)
        self.assertEqual(context["shim_exact_candidates"], 2)
        self.assertIn(16, context["inner_calls_per_wrapper"].values())

    def test_lossy_page_precheck_and_exact_trgm_control(self):
        evaluation = load("evaluation.json")
        lossy = evaluation["contexts"]["lossy-tsvector"]
        self.assertEqual(lossy["precheck_events"], 519)
        self.assertEqual(lossy["lossy_recheck_returns"], 519)
        for sample in lossy["sample_prechecks"]:
            self.assertIn(2, sample["check_codes"])
            self.assertTrue(sample["tid"]["lossy_page"])
            self.assertFalse(sample["tid"]["exact"])
            self.assertEqual(sample["tid"]["offset"], 65535)
            self.assertTrue(sample["caller"]["source_location"].endswith(":1201"))
        control = evaluation["contexts"]["exact-trgm-control"]
        self.assertTrue(control["all_exact"])
        self.assertEqual(control["lossy_events"], 0)

    def test_composite_keys_and_extraction_boundary(self):
        evaluation = load("evaluation.json")
        self.assertEqual(len(evaluation["contexts"]["composite"]["start_keys"]), 2)
        self.assertEqual(len(evaluation["contexts"]["composite"]["candidate_keys"]), 2)
        self.assertEqual(evaluation["contexts"]["composite"]["final_ids"], [0])
        candidates = evaluation["contexts"]["extraction"]["candidate_ids"]
        self.assertIn("obligation:pgkg-t02:callback-context:gin_trgm_triconsistent:v1", candidates)
        self.assertIn("obligation:pgkg-t02:callback-context:shimTriConsistentFn:v1", candidates)
        self.assertEqual(load("evidence/extraction/t01-additional.json")["status"], "insufficient_evidence")

    def test_failed_observer_is_not_semantic_support(self):
        verification = load("independent-verification.json")
        self.assertTrue(verification["valid"])
        self.assertTrue(verification["checks"]["invalid_run_not_semantic_support"])
        self.assertTrue(verification["checks"]["observer_revision_preserved"])
        self.assertEqual(verification["failed_attempts"], 4)
        self.assertEqual(verification["evidence_checked"], 70)
        self.assertTrue(all(verification["checks"].values()))


if __name__ == "__main__":
    unittest.main()
