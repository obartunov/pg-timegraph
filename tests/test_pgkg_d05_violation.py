from __future__ import annotations

import importlib.util
import json
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
ROOT = PROJECT / "experiments/PGKG-D05"
_spec = importlib.util.spec_from_file_location("pgkg_d05_violation_analysis", ROOT / "analysis_violation.py")
_analysis = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_analysis)
evaluate = _analysis.evaluate


def intact_fixture():
    runs = {}
    for run_id, checks in (("intact-sequential-duplicate", 1), ("intact-concurrent-unique", 2), ("intact-concurrent-distinct", 1)):
        runs[run_id] = {"trace": {"target_entry_counts": {"_bt_check_unique": checks}}}
    evaluation = {"all_runs_valid": True,
                  "predictions": {"unique-semantics": {"status": "supported_in"},
                                  "unique-wait-and-negative-control": {"status": "supported_in"}}}
    return evaluation, runs


def synthetic_mutants(protocol):
    runs = {}
    for planned in protocol["run_order"]:
        workload = planned["workload"]
        distinct = workload == "concurrent-distinct"
        unique = workload == "concurrent-unique"
        counts = {"_bt_check_unique": 1, "WaitOnLock": int(unique), "ProcSleep": int(unique), "_bt_insertonpg": int(unique)}
        runs[planned["run_id"]] = {
            **planned, "build_name": "mutant", "valid": True,
            "result": {"success": distinct or unique, "sqlstate": None if distinct or unique else "23505",
                       "returned_ids": [2] if distinct else ([1] if unique else [])},
            "final_rows": ([{"id": 1}, {"id": 2}] if distinct else ([{"id": 1}, {"id": 1}] if unique else [{"id": 1}])),
            "wait_guard": unique, "completed_before_first_commit": distinct, "first_commit_sent": distinct or unique,
            "trace": {"entry_count": sum(counts.values()), "target_entry_counts": counts},
        }
    return runs


class D05ViolationOracleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.protocol = json.loads((ROOT / "violation-protocol.json").read_text(encoding="utf-8"))

    def setUp(self):
        self.intact, self.intact_runs = intact_fixture()

    def test_shape_preserving_violation_supports_scoped_necessity(self):
        result = evaluate(synthetic_mutants(self.protocol), self.protocol, self.intact, self.intact_runs)
        self.assertEqual([value["status"] for value in result["predictions"].values()], ["supported_in"] * 2)
        self.assertEqual(result["candidate_necessity"]["status"], "supported_in")

    def test_mutant_unique_error_refutes_predicted_violation(self):
        runs = synthetic_mutants(self.protocol)
        run = runs["mutant-concurrent-unique"]
        run["result"] = {"success": False, "sqlstate": "23505", "returned_ids": []}
        run["final_rows"] = [{"id": 1}]
        result = evaluate(runs, self.protocol, self.intact, self.intact_runs)
        self.assertEqual(result["predictions"]["mutation-scope"]["status"], "supported_in")
        self.assertEqual(result["predictions"]["synthetic-violation"]["status"], "refuted_in")
        self.assertEqual(result["candidate_necessity"]["status"], "refuted_in")

    def test_missing_wait_guard_refutes_mutation_scope(self):
        runs = synthetic_mutants(self.protocol)
        runs["mutant-concurrent-unique"]["wait_guard"] = False
        result = evaluate(runs, self.protocol, self.intact, self.intact_runs)
        self.assertEqual(result["predictions"]["mutation-scope"]["status"], "refuted_in")
        self.assertEqual(result["candidate_necessity"]["status"], "refuted_in")

    def test_invalid_missing_mutant_result_is_unknown(self):
        runs = synthetic_mutants(self.protocol)
        run = runs["mutant-concurrent-unique"]
        run["valid"] = False
        run["result"] = None
        run["final_rows"] = None
        result = evaluate(runs, self.protocol, self.intact, self.intact_runs)
        self.assertEqual([value["status"] for value in result["predictions"].values()], ["unknown_in"] * 2)
        self.assertEqual(result["candidate_necessity"]["status"], "unknown_in")

    def test_sequential_control_is_not_collateral_damage(self):
        runs = synthetic_mutants(self.protocol)
        run = runs["mutant-sequential-duplicate"]
        run["result"] = {"success": True, "sqlstate": None, "returned_ids": [1]}
        run["final_rows"] = [{"id": 1}, {"id": 1}]
        result = evaluate(runs, self.protocol, self.intact, self.intact_runs)
        self.assertEqual(result["predictions"]["synthetic-violation"]["status"], "refuted_in")

    def test_exact_intact_two_to_one_contrast_is_required(self):
        self.intact_runs["intact-concurrent-unique"]["trace"]["target_entry_counts"]["_bt_check_unique"] = 1
        result = evaluate(synthetic_mutants(self.protocol), self.protocol, self.intact, self.intact_runs)
        self.assertEqual(result["candidate_necessity"]["status"], "refuted_in")


class D05ViolationRealEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = PROJECT / "demo/d05-violation-report.json"
        if not path.is_file():
            raise unittest.SkipTest("D05 mutant evidence has not been collected")
        cls.report = json.loads(path.read_text(encoding="utf-8"))

    def test_real_mutant_matrix_and_scoped_candidate(self):
        self.assertEqual(len(self.report["runs"]), 3)
        self.assertTrue(self.report["verification"]["predictions_unchanged"])
        self.assertTrue(self.report["verification"]["no_mutant_observations_at_prereg"])
        self.assertTrue(self.report["verification"]["store"]["valid"])
        self.assertTrue(self.report["verification"]["evidence"]["valid"])
        self.assertFalse(self.report["scope"]["universal_necessity_proof"])
        self.assertFalse(self.report["scope"]["automatic_open_world_discovery"])


if __name__ == "__main__":
    unittest.main()
