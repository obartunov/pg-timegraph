from __future__ import annotations

import copy
import unittest
from pathlib import Path

from timegraph.adapters.pgkg_b02_semantic import (
    analyze_change,
    extend_tg003,
    load_json,
    verify_extended_graph,
)
from timegraph.core import TimeGraph


PROJECT = Path(__file__).resolve().parents[1]
ROOT = PROJECT / "experiments/PGKG-B02-Semantic"


class PGKGB02SemanticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.protocol = load_json(ROOT / "protocol.json")
        cls.catalog = load_json(ROOT / cls.protocol["catalog"])
        cls.base = load_json(ROOT / cls.protocol["base_graph"])
        cls.extended = extend_tg003(cls.base, cls.catalog)
        cls.analysis = analyze_change(cls.catalog, cls.protocol, ROOT)
        cls.answers = cls.analysis["answers"]

    def test_all_eight_semantic_relation_kinds_are_present(self) -> None:
        kinds = {item["kind"] for item in self.catalog["relations"]}
        self.assertTrue({"requires", "guarantees", "produces", "interprets", "preserves", "justified_by", "refuted_by", "supersedes"} <= kinds)

    def test_shared_producer_changes_contains_query_but_not_key_query(self) -> None:
        q1 = self.answers["q1_affected_operations"]
        self.assertIn("repr:stored:baseline", q1["direct_representations"])
        self.assertIn("repr:query:contains:baseline", q1["shared_representations"])
        self.assertNotIn("repr:query:keys:baseline", q1["shared_representations"])
        self.assertEqual("fn:gin_extract_hstore", q1["shared_producer_paths"][0]["via_function"])

    def test_all_operations_are_reached_with_distinct_impact(self) -> None:
        operations = {item["operation"]: item for item in self.answers["q1_affected_operations"]["operations"]}
        self.assertEqual({"op:contains", "op:exists", "op:exists-any", "op:exists-all"}, set(operations))
        self.assertEqual("stored and query representations", operations["op:contains"]["impact"])
        self.assertTrue(all(item["impact"] == "shared stored representation only" for key, item in operations.items() if key != "op:contains"))

    def test_old_fresh_and_reindex_properties_are_not_conflated(self) -> None:
        q2 = self.answers["q2_index_compatibility"]
        self.assertTrue(q2["old_index_read_compatible_static"])
        self.assertTrue(q2["fresh_index_sql_correct_static"])
        self.assertTrue(q2["reindex_sql_result_equivalent_static"])
        self.assertFalse(q2["reindex_entry_multiset_equivalent"])
        self.assertFalse(q2["reindex_candidate_set_equivalent"])
        self.assertFalse(q2["reindex_required_for_old_index_read_correctness"])
        self.assertEqual("unknown_in", q2["old_index_runtime_status"])

    def test_contains_loses_selectivity_but_keeps_recheck_and_completeness(self) -> None:
        q4 = self.answers["q4_recheck"]
        self.assertTrue(q4["contains_recheck_remains_mandatory"])
        self.assertTrue(q4["key_operations_recheck_remains_false"])
        self.assertTrue(self.analysis["checks"]["contains_selectivity_weakened"])
        self.assertTrue(self.analysis["checks"]["draft_false_negative_oracle_rejected"])

    def test_counterexamples_distinguish_correctness_and_filtering(self) -> None:
        counterexamples = {item["id"]: item for item in self.answers["q5_counterexamples_and_regressions"]["counterexamples"]}
        self.assertTrue(counterexamples["counterexample:same-pair-true"]["expected_sql"])
        self.assertTrue(counterexamples["counterexample:same-pair-true"]["k_only_index_candidate"])
        wrong = counterexamples["counterexample:wrong-value"]
        self.assertFalse(wrong["expected_sql"])
        self.assertFalse(wrong["baseline_index_candidate"])
        self.assertTrue(wrong["k_only_index_candidate"])

    def test_graph_extension_preserves_every_original_positional_identity(self) -> None:
        result = verify_extended_graph(self.base, self.extended)
        self.assertTrue(result["valid"], result)
        self.assertEqual(self.base["nodes"], self.extended["nodes"][:22848])
        self.assertEqual(self.base["edges"], self.extended["edges"])
        self.assertEqual("gingetbitmap", self.extended["nodes"][473][4])
        self.assertEqual(22848, result["node_ids"]["fn:gin_extract_hstore"])
        self.assertEqual(22853, len(self.extended["nodes"]))

    def test_legacy_alias_is_forwarding_call_not_supersession(self) -> None:
        relations = self.catalog["relations"]
        self.assertTrue(any(item["kind"] == "alias_of" and item["source"] == "fn:hs_contains" and item["target"] == "fn:hstore_contains" for item in relations))
        self.assertFalse(any(item["kind"] == "supersedes" and item["source"] == "fn:hs_contains" and item["target"] == "fn:hstore_contains" for item in relations))

    def test_missing_runtime_is_unknown_and_adds_no_instrumentation(self) -> None:
        missing = self.answers["q6_missing_knowledge"]
        self.assertEqual({"000e", "000f", "000g", "000h"}, {item["experiment"] for item in missing["runtime_evidence"]})
        self.assertTrue(all(item["status"] == "unknown_in" for item in missing["runtime_evidence"]))
        self.assertFalse(missing["new_instrumentation_justified"])
        self.assertEqual([], missing["new_instrumentation_points_added"])
        self.assertFalse(self.analysis["postgresql_executed"])

    def test_negative_control_removing_shared_dependency_reveals_false_negative(self) -> None:
        # Synthetic analyzer control only: this is not Evidence about PostgreSQL.
        broken = copy.deepcopy(self.catalog)
        for relation in broken["relations"]:
            if relation["kind"] == "produces" and relation["target"] == "repr:query:contains:baseline":
                del relation["via_function"]
        result = analyze_change(broken, self.protocol, ROOT)
        self.assertFalse(result["valid"])
        self.assertFalse(result["checks"]["contains_query_shared_producer_discovered"])
        self.assertFalse(result["checks"]["fresh_index_completeness_static"])
        self.assertFalse(result["checks"]["draft_false_negative_oracle_rejected"])

    def test_final_timegraph_preserves_history_and_scoped_unknown(self) -> None:
        final = load_json(ROOT / "finalization.json")
        tg = TimeGraph(ROOT / "semantic-timegraph.db")
        self.assertTrue(tg.store.verify()["valid"])
        self.assertEqual("unknown_in", tg.store.get(final["assessments"]["missing"])["payload"]["status"])
        self.assertEqual("refuted_in", tg.store.get(final["assessments"]["draft_false_negative_oracle"])["payload"]["status"])
        self.assertEqual(3, len(tg.store.objects("HistoryProjection")))
        self.assertFalse(any(item["payload"].get("runtime") for item in tg.store.objects("Observation")))
        self.assertIsNotNone(tg.store.get(final["previous_knowledge"]))
        self.assertTrue(any(item["kind"] == "supersedes" and item["source"] == final["knowledge"] and item["target"] == final["previous_knowledge"] for item in tg.store.relations()))


if __name__ == "__main__":
    unittest.main()
