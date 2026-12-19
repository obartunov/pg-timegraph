from __future__ import annotations

import json
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
ROOT = PROJECT / "experiments/TRGM-FILTER-01"


def load(relative: str):
    return json.loads((ROOT / relative).read_text(encoding="utf-8"))


class TestTrgmFilter01(unittest.TestCase):
    def test_preregistration_and_artifact_boundaries(self):
        prereg = load("preregistration.json")
        verification = load("independent-verification.json")
        self.assertEqual(prereg["runtime_observations_recorded"], 0)
        self.assertEqual(len(prereg["predictions"]), 8)
        self.assertTrue(prereg["build"]["exact_t02_baseline_reproduction"])
        self.assertTrue(verification["checks"]["observer_revision_bounded"])
        self.assertTrue(verification["checks"]["collector_revision_bounded"])
        self.assertTrue(verification["checks"]["evaluator_revision_bounded"])

    def test_valid_run_and_old_index_identity(self):
        run = load("evidence/runs/old-index/run.json")
        identity = load("evidence/runs/old-index/index-identity.json")
        self.assertTrue(run["valid"])
        self.assertEqual(run["events"], 846)
        self.assertEqual(run["observer_errors"], [])
        self.assertTrue(run["plans_valid"])
        self.assertTrue(identity["unchanged"])
        self.assertEqual(len(identity["before"]), 6)
        self.assertFalse(run["sql_log_contains_reindex"])

    def test_fallback_repairs_all_covered_cases(self):
        evaluation = load("evaluation.json")
        status = evaluation["predictions"]["fallback-repairs-covered-strategies-without-reindex"]["status"]
        self.assertEqual(status, "supported_in")
        for name in ("ascii-like", "greek-like", "mixed-like"):
            detail = evaluation["details"]["fallback-cost"][name]
            self.assertEqual(detail["extract"]["nentries"], 0)
            self.assertEqual(detail["extract"]["search_mode_name"], "GIN_SEARCH_MODE_ALL")
            self.assertEqual(detail["recheck"]["candidates"]["ids"], list(range(8)))
            self.assertTrue(detail["recheck"]["removal_count_matches_plan"])

    def test_safe_ascii_candidate_prediction_is_refuted_not_rewritten(self):
        evaluation = load("evaluation.json")
        self.assertEqual(evaluation["predictions"]["safe-ascii-is-correct-and-selective"]["status"], "refuted_in")
        detail = evaluation["details"]["safe-ascii"]["ascii-like"]
        self.assertEqual(detail["extract"]["nentries"], 6)
        self.assertEqual(detail["recheck"]["candidates"]["ids"], [2, 3, 4])
        self.assertEqual(detail["recheck"]["returned_ids"], [2, 3, 4])
        self.assertEqual(load("refutation-diagnostics.json")["safe_ascii_candidate_oracle"]["missing"], ["gre"])

    def test_boolean_witness_is_refuted_by_sequential_oracle(self):
        evaluation = load("evaluation.json")
        self.assertEqual(evaluation["predictions"]["boolean-alternative-is-a-valid-narrow-witness"]["status"], "refuted_in")
        detail = evaluation["details"]["boolean-witness"]
        self.assertEqual(detail["seq"], [])
        self.assertEqual(detail["ids"], [])
        self.assertFalse(detail["bitmap_or_present"])

    def test_syntax_and_similarity_controls(self):
        evaluation = load("evaluation.json")
        self.assertEqual(evaluation["predictions"]["uncertified-syntax-falls-back"]["status"], "supported_in")
        for detail in evaluation["details"]["syntax"].values():
            self.assertEqual(detail["extract"]["nentries"], 0)
            self.assertEqual(detail["extract"]["search_mode_name"], "GIN_SEARCH_MODE_ALL")
        self.assertEqual(evaluation["predictions"]["unsupported-similarity-is-unchanged"]["status"], "supported_in")

    def test_knowledge_version_preserves_six_supported_and_two_refuted(self):
        final = load("finalization.json")
        self.assertEqual(final["supported_predictions"], 6)
        self.assertEqual(final["refuted_predictions"], 2)
        self.assertFalse(final["all_predictions_supported"])
        graph = load("filter-timegraph.json")
        assessments = {item["id"]: item for item in graph["objects"] if item["kind"] == "Assessment"}
        self.assertEqual(assessments[final["certificate_assessment"]]["payload"]["status"], "proved_under")
        for name in ("safe-ascii-is-correct-and-selective", "boolean-alternative-is-a-valid-narrow-witness"):
            self.assertEqual(assessments[final["assessments"][name]]["payload"]["status"], "refuted_in")

    def test_independent_verification_and_failed_runs(self):
        verification = load("independent-verification.json")
        self.assertTrue(verification["valid"])
        self.assertTrue(all(verification["checks"].values()))
        self.assertEqual(verification["failed_attempts"], 10)
        self.assertEqual(verification["evidence_checked"], 124)
        self.assertTrue(verification["checks"]["invalid_runs_not_semantic_support"])
        self.assertTrue(verification["checks"]["revisions_registered"])


if __name__ == "__main__":
    unittest.main()
