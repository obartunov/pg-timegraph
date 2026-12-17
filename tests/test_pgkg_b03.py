from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
ROOT = PROJECT / "experiments/PGKG-B03"
sys.path.insert(0, str(ROOT))
from analysis import evaluate, make_pairs  # noqa: E402


def synthetic_runs(protocol):
    runs = []
    for planned in protocol["run_order"]:
        default = planned["configuration"] == "default"
        hot = planned["workload"] == "hot-reuse"
        runs.append({
            **planned,
            "valid": True,
            "metrics": {
                "total_relation_normal_writes": (100 if hot else 200) if default else (150 if hot else 120),
                "bgwriter_buffers_clean": 10 if default else 30,
                "client_backend_writes": (20 if hot else 100) if default else (15 if hot else 50),
                "p95_us": 1000 if default else (1000 if hot else 800),
                "disk_utilization": 0.2,
                "maxwritten_clean": 0 if default else 2,
            },
        })
    return runs


class B03OracleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.protocol = json.loads((ROOT / "protocol.json").read_text(encoding="utf-8"))

    def test_frozen_oracles_support_matching_synthetic_matrix(self):
        result = evaluate(synthetic_runs(self.protocol), self.protocol)
        self.assertEqual([item["status"] for item in result["predictions"].values()], ["supported_in"] * 4)

    def test_failed_mechanism_makes_conditional_latency_unknown(self):
        runs = synthetic_runs(self.protocol)
        for run in runs:
            if run["workload"] == "high-churn" and run["configuration"] == "aggressive":
                run["metrics"]["client_backend_writes"] = 90
                run["metrics"]["p95_us"] = 700
        result = evaluate(runs, self.protocol)
        self.assertEqual(result["predictions"]["high-churn-mechanism"]["status"], "refuted_in")
        self.assertEqual(result["predictions"]["high-churn-foreground"]["status"], "unknown_in")

    def test_zero_default_backend_writes_is_not_refutation(self):
        runs = synthetic_runs(self.protocol)
        for run in runs:
            if run["workload"] == "high-churn" and run["configuration"] == "default":
                run["metrics"]["client_backend_writes"] = 0
        result = evaluate(runs, self.protocol)
        self.assertEqual(result["predictions"]["high-churn-mechanism"]["status"], "unknown_in")
        self.assertEqual(result["predictions"]["high-churn-foreground"]["status"], "unknown_in")

    def test_saturated_storage_guard_blocks_latency_assessment(self):
        runs = synthetic_runs(self.protocol)
        for run in runs:
            if run["workload"] == "high-churn":
                run["metrics"]["disk_utilization"] = 0.95
        result = evaluate(runs, self.protocol)
        self.assertEqual(result["predictions"]["high-churn-mechanism"]["status"], "supported_in")
        self.assertEqual(result["predictions"]["high-churn-foreground"]["status"], "unknown_in")

    def test_incomplete_matrix_is_rejected(self):
        runs = synthetic_runs(self.protocol)[:-1]
        with self.assertRaisesRegex(ValueError, "run matrix mismatch"):
            make_pairs(runs, self.protocol)

    def test_invalid_run_produces_unknown_not_fabricated_ratio(self):
        runs = synthetic_runs(self.protocol)
        runs[0]["valid"] = False
        result = evaluate(runs, self.protocol)
        self.assertEqual(result["predictions"]["hot-reuse-write-amplification"]["status"], "unknown_in")


class B03RealEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        report_path = PROJECT / "demo/b03-report.json"
        if not report_path.is_file():
            raise unittest.SkipTest("B03 real evidence has not been collected")
        cls.report = json.loads(report_path.read_text(encoding="utf-8"))

    def test_real_matrix_and_scoped_outcomes(self):
        self.assertEqual(len(self.report["runs"]), 8)
        self.assertTrue(all(run["valid"] for run in self.report["runs"]))
        expected = {
            "hot-reuse-write-amplification": "unknown_in",
            "high-churn-mechanism": "supported_in",
            "high-churn-foreground": "refuted_in",
            "maxwritten-diagnostic": "unknown_in",
        }
        self.assertEqual({name: value["status"] for name, value in self.report["evaluation"]["predictions"].items()}, expected)

    def test_predictions_precede_real_observations_and_assessments(self):
        self.assertTrue(self.report["verification"]["prediction_observation_assessment_order_valid"])
        self.assertTrue(self.report["verification"]["predictions_unchanged"])
        self.assertTrue(self.report["verification"]["store"]["valid"])
        self.assertTrue(self.report["verification"]["evidence"]["valid"])

    def test_high_churn_shifts_writer_without_registered_latency_benefit(self):
        predictions = self.report["evaluation"]["predictions"]
        self.assertGreaterEqual(predictions["high-churn-mechanism"]["mean_buffers_clean_ratio"], 2.0)
        self.assertLessEqual(predictions["high-churn-mechanism"]["mean_backend_write_ratio"], 0.75)
        self.assertGreater(predictions["high-churn-foreground"]["mean_p95_ratio"], 0.90)


if __name__ == "__main__":
    unittest.main()
