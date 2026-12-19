from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from timegraph.adapters.pgkg_b01 import import_pgkg_b01, verify_pgkg_b01_evidence
from timegraph.adapters.postgresql import (
    configuration_artifact,
    configuration_from_json,
    configuration_from_pg_settings,
)
from timegraph.core import TimeGraph, obj, rel
from timegraph.store import StoreError, ValidationError


PROJECT = Path(__file__).resolve().parents[1]
FIXTURE = PROJECT / "examples/PGKG-B01"


class StoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "test.db"
        self.tg = TimeGraph(self.db)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_objects_are_immutable_and_hash_chain_verifies(self) -> None:
        self.tg.record([obj("Evidence", "evidence:a", {"value": 1})], recorded_at="t0")
        self.tg.record([obj("Evidence", "evidence:b", {"value": 2})], recorded_at="t1")
        self.assertEqual(2, self.tg.store.verify()["commits"])
        with sqlite3.connect(self.db) as con:
            with self.assertRaises(sqlite3.DatabaseError):
                con.execute("UPDATE objects SET payload = '{}' WHERE id = 'evidence:a'")
            with self.assertRaises(sqlite3.DatabaseError):
                con.execute("DELETE FROM objects WHERE id = 'evidence:a'")

    def test_tampering_is_detected(self) -> None:
        self.tg.record([obj("Evidence", "evidence:a", {"value": 1})], recorded_at="t0")
        with sqlite3.connect(self.db) as con:
            con.execute("DROP TRIGGER objects_no_update")
            con.execute(
                "UPDATE objects SET payload = '{\"value\":9}' WHERE id = 'evidence:a'"
            )
        with self.assertRaises(StoreError):
            self.tg.store.verify()

    def test_consistent_cut_requires_certificate(self) -> None:
        self.tg.record(
            [obj("Observation", "observation:a", {"values": {"x": 1}})],
            recorded_at="t0",
        )
        with self.assertRaises(ValidationError):
            self.tg.derive_state_estimate(
                "state:a", ["observation:a"], {"x": 1}, consistency="consistent-cut"
            )
        self.tg.derive_state_estimate(
            "state:a",
            ["observation:a"],
            {"x": 1},
            consistency="consistent-cut",
            certificate={"protocol": "test-certificate"},
        )
        self.assertEqual(
            1, self.tg.global_state_value("state:a", "x")["value"]
        )

    def test_assembled_concurrent_observations_stay_unknown(self) -> None:
        self.tg.record(
            [
                obj("Observation", "observation:a", {"values": {"x": 0}}),
                obj("Observation", "observation:b", {"values": {"x": 1}}),
            ]
        )
        self.tg.derive_state_estimate(
            "state:assembled",
            ["observation:a", "observation:b"],
            {"a": {"x": 0}, "b": {"x": 1}},
            consistency="unknown",
        )
        result = self.tg.global_state_value("state:assembled", "x")
        self.assertEqual("unknown", result["status"])

    def test_observation_is_not_an_epistemic_assessment_status(self) -> None:
        self.tg.record(
            [
                obj("ClaimVersion", "claim:a", {"statement": "test"}),
                obj("Observation", "observation:a", {"values": {}}),
            ]
        )
        with self.assertRaises(ValidationError):
            self.tg.assess(
                "assessment:a",
                "claim:a",
                status="observed_in",
                scope={},
                evidence_ids=["observation:a"],
            )


class PostgreSQLAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.tg = TimeGraph(Path(self.temp.name) / "test.db")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_set_local_style_query_produces_configuration_delta(self) -> None:
        context = {"session": "s1", "transaction": "t1"}
        before = configuration_from_pg_settings(
            [{"name": "work_mem", "setting": "4MB", "source": "session"}],
            context=context,
            state_id="config:before",
        )
        during = configuration_from_pg_settings(
            [{"name": "work_mem", "setting": "8MB", "source": "session"}],
            context=context,
            state_id="config:during",
        )
        after = configuration_from_pg_settings(
            [{"name": "work_mem", "setting": "4MB", "source": "session"}],
            context=context,
            state_id="config:after",
        )
        self.tg.record(
            [before, during, after, obj("Excitation", "activity:set", {"sql": "SET LOCAL work_mem = '8MB'"})],
            [
                rel("uses", "activity:set", before["id"]),
                rel("generated_by", during["id"], "activity:set"),
                rel("generated_by", after["id"], "activity:set"),
            ],
        )
        changed = self.tg.diff_configuration("config:before", "config:during")
        restored = self.tg.diff_configuration("config:before", "config:after")
        self.assertEqual("8MB", changed["value_delta"]["work_mem"]["after"])
        self.assertTrue(restored["equal_effective_values"])
        self.assertEqual(0, len(self.tg.store.objects("SourceRevision")))

    def test_equal_values_keep_provenance_and_pending_restart_difference(self) -> None:
        a = configuration_from_pg_settings(
            [{
                "name": "shared_buffers",
                "setting": "128MB",
                "source": "configuration file",
                "sourcefile": "postgresql.conf",
                "pending_restart": False,
            }],
            context={},
            state_id="config:a",
        )
        b = configuration_from_pg_settings(
            [{
                "name": "shared_buffers",
                "setting": "128MB",
                "source": "command line",
                "pending_restart": True,
            }],
            context={},
            state_id="config:b",
        )
        self.tg.record([a, b])
        result = self.tg.diff_configuration("config:a", "config:b")
        self.assertTrue(result["equal_effective_values"])
        self.assertIn("shared_buffers", result["provenance_delta"])
        self.assertEqual(
            True,
            result["provenance_delta"]["shared_buffers"]["after"]["pending_restart"],
        )

    def test_pg_settings_json_array_defaults_to_empty_context(self) -> None:
        path = Path(self.temp.name) / "settings.json"
        path.write_text(json.dumps([{"name": "work_mem", "setting": "4MB"}]))
        config = configuration_from_json(path)
        self.assertEqual({}, config["payload"]["context"])
        self.assertEqual("4MB", config["payload"]["entries"]["work_mem"]["value"])

    def test_configuration_file_is_not_promoted_to_effective_state(self) -> None:
        artifact = configuration_artifact("postgresql.conf", b"work_mem='8MB'\n")
        self.assertEqual("artifact", artifact["payload"]["stage"])
        self.assertEqual({}, artifact["payload"]["entries"])
        self.assertIn("not inferred", artifact["payload"]["note"])


class PGKGIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.temp = tempfile.TemporaryDirectory()
        cls.tg = TimeGraph(Path(cls.temp.name) / "test.db")
        cls.imported = import_pgkg_b01(cls.tg, FIXTURE, recorded_at="t0")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.temp.cleanup()

    def test_all_real_runtime_cases_are_imported_without_promotion(self) -> None:
        self.assertTrue(self.tg.store.verify()["valid"])
        self.assertEqual(2, len(self.tg.store.objects("BuildArtifact")))
        self.assertEqual(8, len(self.tg.store.objects("LoadedImage")))
        observations = [
            item for item in self.tg.store.objects("Observation")
            if item["id"].startswith("observation:frida:")
        ]
        self.assertEqual(8, len(observations))
        self.assertTrue(all(not item["payload"]["compile_events_used"] for item in observations))
        self.assertEqual(3, len(self.tg.store.relations(kind="pgkg:observed-call-summary")))
        self.assertGreater(len(self.tg.store.relations(kind="pgkg:static-call-candidate")), 0)
        self.assertEqual([], self.tg.store.relations(kind="feasible-under"))

    def test_external_evidence_rehash_passes(self) -> None:
        result = verify_pgkg_b01_evidence(self.tg, FIXTURE)
        self.assertTrue(result["valid"])
        self.assertEqual(19, result["checked"])
        self.assertFalse(result["build_binaries_verified"])

    def test_observed_ordering_is_not_direct_cfg_evidence(self) -> None:
        edges = self.tg.store.relations(kind="pgkg:next-observed-in-module")
        self.assertGreater(len(edges), 0)
        self.assertTrue(all(edge["payload"]["direct_machine_edge"] is None for edge in edges))

    def test_why_reaches_evidence_loaded_image_build_and_source(self) -> None:
        provenance = self.tg.why("observation:frida:O0:case0")
        kinds = {item["kind"] for item in provenance["objects"]}
        self.assertTrue({"Evidence", "Excitation", "LoadedImage", "BuildArtifact", "SourceRevision"} <= kinds)
        self.assertEqual([], provenance["missing"])

    def test_patch_without_restart_rechecks_source_not_loaded_runtime_claim(self) -> None:
        source_claim = "claim:test:source"
        runtime_claim = "claim:test:runtime"
        patch = "change:test:patch"
        loaded = self.tg.store.relations(
            kind="observes", source="observation:frida:O0:case0"
        )[0]["target"]
        self.tg.record(
            [
                obj("ClaimVersion", source_claim, {"statement": "source model property"}),
                obj("ClaimVersion", runtime_claim, {"statement": "one observed execution"}),
                obj("ChangeSet", patch, {"kind": "source-patch", "restart": False}),
            ],
            [
                rel("depends_on", source_claim, "pgkg-source:function:fixture.c:6:5:decide"),
                rel("applies_to", runtime_claim, loaded),
                rel("affects", patch, "pgkg-source:function:fixture.c:6:5:decide"),
                rel("mapping_unknown", patch, "pgkg-source:function:fixture.c:6:5:decide"),
            ],
        )
        result = self.tg.recheck_set(patch)
        claims = {item["claim_version"] for item in result["claims"]}
        self.assertIn(source_claim, claims)
        self.assertNotIn(runtime_claim, claims)
        self.assertEqual(8, len(self.tg.store.objects("LoadedImage")))

    def test_demo_report_is_json_serializable_when_built(self) -> None:
        # This also guards against accidental sets/dicts leaking into exported records.
        json.dumps(self.tg.store.export(), ensure_ascii=False)


if __name__ == "__main__":
    unittest.main()
