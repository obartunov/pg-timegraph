from __future__ import annotations

import importlib.util
import json
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
ROOT = PROJECT / "experiments/PGKG-D02"
_spec = importlib.util.spec_from_file_location("pgkg_d02_analysis", ROOT / "analysis.py")
_analysis = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_analysis)
evaluate = _analysis.evaluate


def synthetic_runs(protocol):
    runs = {}
    for planned in protocol["run_order"]:
        build = planned["build"]
        workload = planned["workload"]
        intact = build == "intact"
        if workload == "sequential":
            returned, final, entries = [10], {"id": 1, "eligible": True, "v": 10}, 0
        elif workload == "concurrent-retained":
            returned, final, entries = [11], {"id": 1, "eligible": True, "v": 11}, 1 if intact else 0
        else:
            returned = [] if intact else [11]
            final = {"id": 1, "eligible": False, "v": 1}
            entries = 1 if intact else 0
        runs[planned["run_id"]] = {
            **planned, "build_name": build, "valid": True,
            "result": {"returned_v": returned}, "final_row": final,
            "trace": {"entry_count": entries},
            "wait_guard": workload != "sequential",
            "first_commit_sent_after_wait_guard": workload != "sequential",
        }
    return runs


class D02OracleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.protocol = json.loads((ROOT / "protocol.json").read_text(encoding="utf-8"))

    def test_matching_matrix_supports_scoped_obligation(self):
        result = evaluate(synthetic_runs(self.protocol), self.protocol)
        self.assertEqual([item["status"] for item in result["predictions"].values()], ["supported_in"] * 4)

    def test_activation_alone_does_not_support_obligation(self):
        runs = synthetic_runs(self.protocol)
        run = runs["mutant-concurrent-invalidated"]
        run["result"]["returned_v"] = []
        result = evaluate(runs, self.protocol)
        self.assertEqual(result["predictions"]["activation-conditions"]["status"], "supported_in")
        self.assertEqual(result["predictions"]["invalidated-semantics"]["status"], "refuted_in")
        self.assertEqual(result["predictions"]["obligation-candidate"]["status"], "refuted_in")

    def test_failed_intact_activation_makes_semantics_unknown(self):
        runs = synthetic_runs(self.protocol)
        runs["intact-concurrent-invalidated"]["trace"]["entry_count"] = 0
        result = evaluate(runs, self.protocol)
        self.assertEqual(result["predictions"]["activation-conditions"]["status"], "refuted_in")
        self.assertEqual(result["predictions"]["invalidated-semantics"]["status"], "unknown_in")
        self.assertEqual(result["predictions"]["obligation-candidate"]["status"], "unknown_in")

    def test_missing_wait_guard_is_unknown_not_refutation(self):
        runs = synthetic_runs(self.protocol)
        runs["intact-concurrent-invalidated"]["valid"] = False
        runs["intact-concurrent-invalidated"]["wait_guard"] = False
        result = evaluate(runs, self.protocol)
        self.assertEqual(result["predictions"]["activation-conditions"]["status"], "unknown_in")
        self.assertEqual(result["predictions"]["invalidated-semantics"]["status"], "unknown_in")

    def test_unexpected_mutant_epq_blocks_necessity(self):
        runs = synthetic_runs(self.protocol)
        runs["mutant-concurrent-invalidated"]["trace"]["entry_count"] = 1
        result = evaluate(runs, self.protocol)
        self.assertEqual(result["predictions"]["invalidated-semantics"]["status"], "supported_in")
        self.assertEqual(result["predictions"]["obligation-candidate"]["status"], "unknown_in")

    def test_invalid_missing_result_does_not_fabricate_semantics(self):
        runs = synthetic_runs(self.protocol)
        runs["mutant-sequential"]["valid"] = False
        runs["mutant-sequential"]["result"] = None
        runs["mutant-sequential"]["final_row"] = None
        result = evaluate(runs, self.protocol)
        self.assertEqual(result["predictions"]["invalidated-semantics"]["status"], "unknown_in")


class D02RealEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = PROJECT / "demo/d02-report.json"
        if not path.is_file():
            raise unittest.SkipTest("D02 real evidence has not been collected")
        cls.report = json.loads(path.read_text(encoding="utf-8"))

    def test_real_matrix_and_verification(self):
        self.assertEqual(len(self.report["runs"]), 6)
        self.assertIn(self.report["verification"]["all_runs_valid"], (True, False))
        if not self.report["verification"]["all_runs_valid"]:
            for name in ("retained-control", "invalidated-semantics", "obligation-candidate"):
                self.assertEqual(self.report["evaluation"]["predictions"][name]["status"], "unknown_in")
        self.assertTrue(self.report["verification"]["predictions_unchanged"])
        self.assertTrue(self.report["verification"]["prediction_observation_assessment_order_valid"])
        self.assertTrue(self.report["verification"]["store"]["valid"])
        self.assertTrue(self.report["verification"]["evidence"]["valid"])

    def test_real_observations_keep_activation_and_semantics_distinct(self):
        observed = self.report["evaluation"]["observed_runs"]
        for run_id, run in observed.items():
            self.assertIn("epq_entries", run)
            self.assertIn("returned_v", run)
            self.assertIn("final_row", run)
        self.assertFalse(self.report["scope"]["automatic_open_world_discovery"])
        self.assertFalse(self.report["scope"]["newly_discovered_postgresql_mechanism"])


if __name__ == "__main__":
    unittest.main()
