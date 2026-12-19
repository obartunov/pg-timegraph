from __future__ import annotations

import json
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
ROOT = PROJECT / "experiments/PGKG-T01"


def load(relative: str):
    return json.loads((ROOT / relative).read_text(encoding="utf-8"))


class TestPgkgT01(unittest.TestCase):
    def test_preregistration_is_frozen_reconstruction(self):
        protocol = load("protocol.json")
        prereg = load("preregistration.json")
        exported = json.loads((PROJECT / "demo/t01-preregistration-export.json").read_text(encoding="utf-8"))
        self.assertEqual(protocol["mode"], "reconstruction_with_known_outcome")
        self.assertFalse(protocol["blinding_executed"])
        self.assertEqual(prereg["runtime_observations_recorded"], 0)
        self.assertEqual(len(prereg["predictions"]), 7)
        self.assertFalse(any(item["kind"] == "Observation" for item in exported["objects"]))

    def test_sigma_and_historical_boundary(self):
        base = load("evidence/runs/base/results.json")
        self.assertEqual(base["sigma-like"]["seq"]["ids"], [0, 1])
        self.assertEqual(base["sigma-like"]["gin"]["ids"], [0])
        self.assertEqual(base["sigma-regex"]["gin"]["ids"], [1])
        before = load("evidence/runs/history-before/results.json")
        after = load("evidence/runs/history-after/results.json")
        for workload in ("sigma-like", "sigma-regex"):
            for method in ("seq", "gin", "gist"):
                self.assertEqual(before[workload][method]["ids"], [0, 1])
        self.assertEqual(after["sigma-like"]["gist"]["ids"], [0])
        self.assertEqual(after["sigma-regex"]["gist"]["ids"], [1])

    def test_cf_contrast_and_reindex(self):
        patched = load("evidence/runs/0001/results.json")
        both = load("evidence/runs/0001+0002/results.json")
        for results in (patched, both):
            self.assertEqual(results["turkish-column-ilike"]["gin"]["ids"], [8, 9])
            self.assertEqual(results["sigma-like"]["gin"]["ids"], [0])
            self.assertEqual(results["sigma-regex"]["gin"]["ids"], [1])
            self.assertEqual(results["nondeterministic-equality"]["gin"]["ids"], [16, 17])
        migration = load("evidence/runs/reindex-0001/results.json")
        self.assertEqual(migration["old_index"]["t01_gin"]["index"], [9])
        self.assertEqual(migration["after_reindex"]["t01_gin"]["index"], [8, 9])

    def test_greek_observed_keys_and_verdicts(self):
        events = [json.loads(line) for line in (ROOT / "evidence/traces/base-sigma/trace.jsonl").read_text(encoding="utf-8").splitlines()]
        wildcard = [item for item in events if item["tag"] == "like-gin" and item["name"] == "generate_wildcard_trgm" and item["phase"] == "leave"]
        self.assertTrue(wildcard)
        self.assertEqual([key["hex"] for key in wildcard[0]["data"]["trgm"]["keys"]], ["91b88a", "1c1ae0"])
        compact = {(item["tag"], bytes.fromhex(item["data"]["input"]["hex"]).decode()): item["data"]["packed_hex"] for item in events if item["name"] == "compact_trigram"}
        self.assertEqual(compact[("build-gin", "δοσ")], "8a2ae7")
        self.assertEqual(compact[("build-gin", "δος")], "1c1ae0")
        gist_false = [item for item in events if item["tag"] == "like-gist" and item["name"] == "gtrgm_consistent" and item["phase"] == "leave" and not item["data"]["result"]]
        self.assertEqual(len(gist_false), 1)
        regex_graph = [item for item in events if item["tag"] == "regex-gist" and item["name"] == "trigramsMatchGraph" and item["phase"] == "enter"]
        self.assertEqual(regex_graph[0]["data"]["check"], [False, True])

    def test_additional_case_mechanisms_are_distinct(self):
        events = [json.loads(line) for line in (ROOT / "evidence/traces/additional-cases/trace.jsonl").read_text(encoding="utf-8").splitlines()]
        turkish_lower = [item for item in events if item["tag"] == "turkish-build-gin" and item["name"] == "str_tolower"]
        self.assertEqual(turkish_lower[0]["data"]["input"]["collation_oid"], 100)
        self.assertEqual(bytes.fromhex(turkish_lower[0]["data"]["output_hex"]).decode(), "i̇stanbul")
        nondet = [item for item in events if item["tag"] == "nondet-equal-gist" and item["name"] == "gtrgm_consistent" and item["phase"] == "leave"]
        self.assertIn(False, [item["data"]["result"] for item in nondet])
        results = load("evidence/traces/additional-cases/results.json")
        self.assertEqual(results["unicode-fast-operator-ilike"], ["8"])
        self.assertEqual(results["unicode-fast-ilike-gin"], [])

    def test_all_strategies_empty_fallback_and_multipage(self):
        results = load("evidence/runs/all-strategies/results.json")
        for name in ("empty-like", "empty-regex"):
            self.assertEqual(results[name]["seq"], [0, 1, 20, 21, 22])
            self.assertEqual(results[name]["gin"]["losses"], [])
            self.assertEqual(results[name]["gist"]["losses"], [])
        for name in ("2-distance", "8-word-distance", "10-strict-word-distance"):
            self.assertTrue(results[name]["same_distance_order"])
        multipage = load("evidence/runs/all-strategies/multipage-gist.json")
        self.assertFalse(multipage["root_is_leaf"])
        self.assertEqual(multipage["sigma-like"], [0])
        self.assertEqual(multipage["sigma-regex"], [1])

    def test_independent_verification(self):
        report = load("independent-verification.json")
        self.assertTrue(report["valid"])
        self.assertTrue(all(report["checks"].values()))
        self.assertGreaterEqual(report["evidence_checked"], 160)

    def test_recheck_is_registered_closure_not_open_world(self):
        finalization = load("finalization.json")
        warning = json.loads((PROJECT / "demo/t01-recheck-fb1a.json").read_text(encoding="utf-8"))
        self.assertFalse(finalization["automatic_open_world_discovery"])
        self.assertGreaterEqual(len(warning["claims"]), 17)
        self.assertIn("registered dependency closure", warning["semantics"])


if __name__ == "__main__":
    unittest.main()
