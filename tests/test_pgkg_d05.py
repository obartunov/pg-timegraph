from __future__ import annotations

import importlib.util
import json
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
ROOT = PROJECT / "experiments/PGKG-D05"
_spec = importlib.util.spec_from_file_location("pgkg_d05_analysis", ROOT / "analysis.py")
_analysis = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_analysis)
evaluate = _analysis.evaluate


def synthetic_runs(protocol):
    runs = {}
    for planned in protocol["run_order"]:
        run_id = planned["run_id"]
        workload = planned["workload"]
        distinct = workload == "concurrent-distinct"
        counts = {"ExecInsert": 1, "_bt_insert": 1 if distinct else 2}
        runs[run_id] = {
            **planned,
            "valid": True,
            "result": {
                "success": distinct,
                "sqlstate": None if distinct else "23505",
                "returned_ids": [2] if distinct else [],
            },
            "final_rows": ([{"id": 1, "note": "first"}, {"id": 2, "note": "second"}] if distinct
                           else [{"id": 1, "note": "existing" if workload == "sequential-duplicate" else "first"}]),
            "wait_guard": workload == "concurrent-unique",
            "completed_before_first_commit": distinct,
            "first_commit_sent": workload != "sequential-duplicate",
            "trace": {"entry_count": sum(counts.values()), "target_entry_counts": counts},
        }
    return runs


class D05OracleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.protocol = json.loads((ROOT / "protocol.json").read_text(encoding="utf-8"))

    def test_matching_matrix_supports_semantics_and_ordering(self):
        result = evaluate(synthetic_runs(self.protocol), self.protocol)
        self.assertEqual([item["status"] for item in result["predictions"].values()], ["supported_in"] * 2)
        self.assertTrue(result["all_runs_valid"])

    def test_sql_semantics_are_independent_of_activation_contrast(self):
        runs = synthetic_runs(self.protocol)
        runs["intact-concurrent-unique"]["trace"]["target_entry_counts"]["_bt_insert"] = 99
        result = evaluate(runs, self.protocol)
        self.assertEqual(result["predictions"]["unique-semantics"]["status"], "supported_in")
        self.assertEqual(result["predictions"]["unique-wait-and-negative-control"]["status"], "supported_in")
        self.assertIn("no target is promoted to necessity", result["runtime_contrast"]["note"])

    def test_two_committed_duplicate_rows_refute_semantics(self):
        runs = synthetic_runs(self.protocol)
        runs["intact-concurrent-unique"]["final_rows"] = [{"id": 1}, {"id": 1}]
        result = evaluate(runs, self.protocol)
        self.assertEqual(result["predictions"]["unique-semantics"]["status"], "refuted_in")
        self.assertEqual(result["predictions"]["unique-wait-and-negative-control"]["status"], "supported_in")

    def test_missing_lock_wait_with_valid_run_refutes_only_ordering(self):
        runs = synthetic_runs(self.protocol)
        runs["intact-concurrent-unique"]["wait_guard"] = False
        result = evaluate(runs, self.protocol)
        self.assertEqual(result["predictions"]["unique-semantics"]["status"], "supported_in")
        self.assertEqual(result["predictions"]["unique-wait-and-negative-control"]["status"], "refuted_in")

    def test_distinct_completion_after_commit_refutes_negative_control(self):
        runs = synthetic_runs(self.protocol)
        runs["intact-concurrent-distinct"]["completed_before_first_commit"] = False
        result = evaluate(runs, self.protocol)
        self.assertEqual(result["predictions"]["unique-semantics"]["status"], "supported_in")
        self.assertEqual(result["predictions"]["unique-wait-and-negative-control"]["status"], "refuted_in")

    def test_invalid_missing_result_is_unknown_not_an_exception(self):
        runs = synthetic_runs(self.protocol)
        runs["intact-concurrent-unique"]["valid"] = False
        runs["intact-concurrent-unique"]["result"] = None
        runs["intact-concurrent-unique"]["final_rows"] = None
        result = evaluate(runs, self.protocol)
        self.assertEqual([item["status"] for item in result["predictions"].values()], ["unknown_in"] * 2)

    def test_wrong_sqlstate_refutes_valid_semantic_observation(self):
        runs = synthetic_runs(self.protocol)
        runs["intact-sequential-duplicate"]["result"]["sqlstate"] = "00000"
        result = evaluate(runs, self.protocol)
        self.assertEqual(result["predictions"]["unique-semantics"]["status"], "refuted_in")


class D05RealEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = PROJECT / "demo/d05-report.json"
        if not path.is_file():
            raise unittest.SkipTest("D05 real evidence has not been collected")
        cls.report = json.loads(path.read_text(encoding="utf-8"))

    def test_real_matrix_and_verification(self):
        self.assertEqual(len(self.report["runs"]), 3)
        self.assertTrue(self.report["verification"]["predictions_unchanged"])
        self.assertTrue(self.report["verification"]["prediction_observation_assessment_order_valid"])
        self.assertTrue(self.report["verification"]["preregistration_observation_free"])
        self.assertTrue(self.report["verification"]["store"]["valid"])
        self.assertTrue(self.report["verification"]["evidence"]["valid"])
        if not self.report["verification"]["all_runs_valid"]:
            for value in self.report["evaluation"]["predictions"].values():
                self.assertEqual(value["status"], "unknown_in")

    def test_real_scope_does_not_promote_activation_to_discovery(self):
        scope = self.report["scope"]
        self.assertFalse(scope["automatic_open_world_discovery"])
        self.assertFalse(scope["newly_discovered_postgresql_mechanism"])
        self.assertFalse(scope["mechanism_candidate_formulated"])
        self.assertFalse(scope["synthetic_violation_executed"])
        self.assertFalse(scope["whole_system_trace"])


if __name__ == "__main__":
    unittest.main()
