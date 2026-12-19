from __future__ import annotations

import json
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
ROOT = PROJECT / "experiments/TRGM-FILTER-02"


def load(relative: str):
    return json.loads((ROOT / relative).read_text(encoding="utf-8"))


class TestTrgmFilter02(unittest.TestCase):
    def test_preregistration_boundary_and_binary_identities(self):
        prereg = load("preregistration.json")
        pre = load("preregistration-export.json")
        self.assertEqual(prereg["runtime_observations_recorded"], 0)
        self.assertEqual(len(prereg["predictions"]), 8)
        self.assertFalse(any(item["kind"] == "Observation" and item["payload"].get("experiment") == "TRGM-FILTER-02" for item in pre["objects"]))
        self.assertTrue(prereg["build"]["exact_filter01_baseline_reproduction"])
        self.assertTrue(prereg["build"]["exact_filter01_v1_reproduction"])
        self.assertTrue(prereg["build"]["postgres_executable_unchanged"])
        self.assertEqual(prereg["seeded_filter01_head"], "a69614667874c17b80c34cddd4489a1e0b0024f4a25688ed15f8f95615bfb873")

    def test_valid_run_loaded_images_and_old_indexes(self):
        run = load("evidence/runs/collation-guard/run.json")
        identity = load("evidence/runs/collation-guard/index-identity.json")
        self.assertTrue(run["valid"])
        self.assertEqual(run["events"], 1182)
        self.assertEqual(run["observer_errors"], [])
        self.assertTrue(run["plans_valid"])
        self.assertTrue(run["loaded_images_valid"])
        self.assertEqual(len(run["loaded_images"]), 6)
        self.assertTrue(run["baseline_clean_shutdown"])
        self.assertTrue(identity["unchanged"])
        self.assertEqual(len(identity["before"]), 4)
        self.assertFalse(run["sql_log_contains_reindex"])

    def test_v1_nondeterministic_like_loses_ligature_before_recheck(self):
        detail = load("evaluation.json")["details"]["v1-nondet-counterexample"]
        self.assertEqual(detail["extract"]["nentries"], 2)
        self.assertEqual(detail["extract"]["search_mode_name"], "GIN_SEARCH_MODE_DEFAULT")
        self.assertEqual(detail["recheck"]["candidates"]["ids"], [16, 17])
        self.assertEqual(detail["recheck"]["returned_ids"], [16, 17])
        self.assertNotIn(15, detail["recheck"]["candidates"]["ids"])

    def test_v2_guard_repairs_nondeterministic_like(self):
        evaluation = load("evaluation.json")
        detail = evaluation["details"]["v2-nondet-guard"]
        self.assertEqual(detail["extract"]["nentries"], 0)
        self.assertEqual(detail["extract"]["search_mode_name"], "GIN_SEARCH_MODE_ALL")
        self.assertEqual(detail["recheck"]["candidates"]["ids"], [15, 16, 17])
        self.assertEqual(detail["recheck"]["returned_ids"], [15, 16, 17])
        self.assertEqual(detail["recheck"]["removed_ids"], [])
        self.assertTrue(detail["gist_recheck_only"])
        self.assertEqual(evaluation["predictions"]["v2-nondet-like-falls-back-and-repairs"]["status"], "supported_in")

    def test_deterministic_safe_ascii_and_fallback_are_complete(self):
        evaluation = load("evaluation.json")
        self.assertEqual(evaluation["predictions"]["deterministic-safe-ascii-preserves-sql"]["status"], "supported_in")
        self.assertEqual(evaluation["predictions"]["fallback-remains-complete-on-expanded-rows"]["status"], "supported_in")
        for name in ("ascii-like", "greek-like", "mixed-like"):
            detail = evaluation["details"]["fallback"][name]
            self.assertEqual(detail["extract"]["nentries"], 0)
            self.assertEqual(detail["extract"]["search_mode_name"], "GIN_SEARCH_MODE_ALL")
            self.assertEqual(detail["recheck"]["candidates"]["ids"], [0, 1, 2, 3, 4, 5, 6, 7, 18])
            self.assertTrue(detail["recheck"]["removal_count_matches_plan"])

    def test_res_postgre_is_a_real_candidate_recheck_control(self):
        detail = load("evaluation.json")["details"]["res-postgre"]["ascii-like"]
        self.assertEqual(set(detail["query_keys_ascii"]), {"pos", "ost", "stg", "tgr", "gre", "res"})
        self.assertTrue(detail["all_keys_present_in_row18"])
        self.assertEqual(detail["recheck"]["candidates"]["ids"], [2, 3, 4, 18])
        self.assertEqual(detail["recheck"]["removed_ids"], [18])
        self.assertEqual(detail["recheck"]["returned_ids"], [2, 3, 4])
        self.assertEqual(detail["recheck"]["plan_rows_removed"], 1)

    def test_sigma_condition_is_evaluated_in_trigram_space(self):
        detail = load("evaluation.json")["details"]["trigram-space-witness"]
        self.assertTrue(detail["arrays_used"])
        self.assertFalse(detail["sql_like_conjunction_used"])
        self.assertEqual(len(detail["fragment_keys"]), 3)
        self.assertEqual(detail["ids"], [0, 1, 3, 4, 6])

    def test_knowledge_revision_refutes_general_and_bounds_narrowed_certificate(self):
        final = load("finalization.json")
        graph = load("filter02-timegraph.json")
        assessments = {item["id"]: item for item in graph["objects"] if item["kind"] == "Assessment"}
        self.assertEqual(final["supported_predictions"], 8)
        self.assertEqual(final["refuted_predictions"], 0)
        self.assertEqual(assessments[final["previous_certificate_assessment"]]["payload"]["status"], "proved_under")
        self.assertEqual(assessments[final["old_certificate_new_assessment"]]["payload"]["status"], "refuted_in")
        narrowed = assessments[final["narrowed_certificate_assessment"]]["payload"]
        self.assertEqual(narrowed["status"], "proved_under")
        self.assertEqual(narrowed["scope"]["collation"], "deterministic only for selective retention")
        self.assertTrue(any(edge["kind"] == "supersedes" and edge["source"] == final["knowledge"] and edge["target"] == final["previous_knowledge"] for edge in graph["relations"]))

    def test_failures_and_initial_evaluator_refutation_are_preserved(self):
        final = load("finalization.json")
        initial = load("failed-attempts/evaluator-v1-ascii-representation/evaluation.json")
        current = load("evaluation.json")
        self.assertEqual(final["failed_attempts"], 4)
        self.assertEqual(final["collector_failures"], 3)
        self.assertEqual(final["evaluator_failures"], 1)
        self.assertEqual(initial["predictions"]["res-postgre-is-rechecked-false-positive"]["status"], "refuted_in")
        self.assertEqual(current["predictions"]["res-postgre-is-rechecked-false-positive"]["status"], "supported_in")
        revision = load("evaluator-revision-v2.json")
        self.assertFalse(revision["predictions_changed"])
        self.assertFalse(revision["oracles_changed"])

    def test_similarity_and_independent_verification(self):
        evaluation = load("evaluation.json")
        verification = load("independent-verification.json")
        self.assertEqual(evaluation["predictions"]["similarity-remains-unchanged"]["status"], "supported_in")
        self.assertTrue(all(item["ok"] for item in evaluation["details"]["similarity"].values()))
        self.assertTrue(verification["valid"])
        self.assertTrue(all(verification["checks"].values()))
        self.assertEqual(verification["evidence_checked"], 195)
        self.assertEqual(verification["mismatched"], [])
        self.assertEqual(verification["missing"], [])
        self.assertEqual(verification["head"], "434436e48ae3b3b2220f523a2f2f9de892694804752dd350ccf053f1afe5eff1")


if __name__ == "__main__":
    unittest.main()
