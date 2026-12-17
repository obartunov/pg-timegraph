from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from timegraph.adapters.pgkg_b02 import (
    import_pgkg_b02,
    register_pgkg_b02_knowledge,
    verify_pgkg_b02_evidence,
)
from timegraph.core import TimeGraph, obj, rel


PROJECT = Path(__file__).resolve().parents[1]
EVIDENCE = PROJECT / "experiments/PGKG-B02/evidence"


class PGKGB02IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.temp = tempfile.TemporaryDirectory()
        cls.tg = TimeGraph(Path(cls.temp.name) / "test.db")
        cls.imported = import_pgkg_b02(cls.tg, EVIDENCE, recorded_at="t0")
        cls.knowledge = register_pgkg_b02_knowledge(cls.tg, cls.imported, recorded_at="t1")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.temp.cleanup()

    def test_exact_master_source_build_and_three_loaded_images(self) -> None:
        self.assertTrue(self.tg.store.verify()["valid"])
        self.assertTrue(self.imported["postgresql_server_executed"])
        self.assertEqual("postgres (PostgreSQL) 20devel", self.imported["postgresql_version"])
        self.assertEqual(1, len(self.tg.store.objects("BuildArtifact")))
        self.assertEqual(3, len(self.tg.store.objects("LoadedImage")))
        self.assertEqual(39, len(self.tg.store.objects("pgkg.guarded-assignment")))
        self.assertFalse(self.imported["automatic_open_world_discovery"])

    def test_positive_path_and_negative_controls_have_distinct_semantics(self) -> None:
        positive = self.tg.store.relations(kind="pgkg:observed-candidate-path")
        negative = self.tg.store.relations(kind="pgkg:candidate-not-observed")
        self.assertEqual(1, len(positive))
        self.assertEqual(2, len(negative))
        self.assertEqual([0x11BD9F, 0x11BDC0, 0x11BDE4], positive[0]["payload"]["machine_path_rvas"])
        self.assertEqual(1, len(positive[0]["payload"]["hits"]))
        self.assertTrue(all(item["payload"]["status"] == "not-observed-not-refuted" for item in negative))
        refuted = self.tg.store.relations(kind="assesses", target=self.knowledge["static_claim"])
        assessments = [self.tg.store.get(item["source"])["payload"]["status"] for item in refuted]
        self.assertNotIn("refuted_in", assessments)

    def test_provenance_reaches_real_postgresql_source_and_build(self) -> None:
        provenance = self.tg.why(self.knowledge["runtime_assessment"])
        kinds = {item["kind"] for item in provenance["objects"]}
        self.assertTrue({
            "Evidence", "Observation", "Excitation", "LoadedImage", "BuildArtifact", "SourceRevision"
        } <= kinds)
        source = self.tg.store.get(self.imported["source"])
        self.assertEqual("2f2e51e9a28be3e7f2febd41d9a404c02462ae24", source["payload"]["commit"])
        self.assertEqual([], provenance["missing"])

    def test_all_packaged_evidence_and_exact_binary_rehash(self) -> None:
        result = verify_pgkg_b02_evidence(self.tg, EVIDENCE)
        self.assertTrue(result["valid"])
        self.assertTrue(result["build_binaries_verified"])
        self.assertGreaterEqual(result["checked"], 46)

    def test_effective_configuration_did_not_change_during_workload(self) -> None:
        for states in self.imported["configuration_states"].values():
            diff = self.tg.diff_configuration(states["before"], states["after"])
            self.assertTrue(diff["equal_effective_values"])
            self.assertEqual({}, diff["provenance_delta"])

    def test_patch_rechecks_source_candidate_not_old_loaded_observation(self) -> None:
        patch = "change:test:b02-patch"
        new_source = "source:test:b02-r1"
        self.tg.record([
            obj("SourceRevision", new_source, {"synthetic": True}),
            obj("ChangeSet", patch, {"synthetic": True, "rebuild": False}),
        ], [
            rel("produces", patch, new_source),
            rel("affects", patch, self.imported["function"]),
            rel("mapping_unknown", patch, self.imported["function"]),
        ])
        result = self.tg.recheck_set(patch)
        claims = {item["claim_version"] for item in result["claims"]}
        self.assertIn(self.knowledge["static_claim"], claims)
        self.assertNotIn(self.knowledge["runtime_claim"], claims)
        self.assertEqual(3, len(self.tg.store.objects("LoadedImage")))

    def test_b02_export_is_json_serializable(self) -> None:
        json.dumps(self.tg.store.export(), ensure_ascii=False)


if __name__ == "__main__":
    unittest.main()
