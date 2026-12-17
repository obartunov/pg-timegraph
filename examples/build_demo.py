"""Build an executable TimeGraph demo from PGKG-B01 and explicit controls."""

from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from timegraph.adapters.pgkg_b01 import (  # noqa: E402
    import_pgkg_b01,
    verify_pgkg_b01_evidence,
)
from timegraph.adapters.postgresql import (  # noqa: E402
    configuration_artifact_from_file,
    configuration_from_pg_settings,
)
from timegraph.core import TimeGraph, obj, rel  # noqa: E402

T0 = "2026-12-15T00:00:00Z"


def main() -> int:
    demo = PROJECT / "demo"
    demo.mkdir(exist_ok=True)
    database = demo / "timegraph.db"
    for suffix in ("", "-wal", "-shm"):
        Path(str(database) + suffix).unlink(missing_ok=True)

    tg = TimeGraph(database)
    imported = import_pgkg_b01(
        tg, PROJECT / "examples/PGKG-B01", recorded_at=T0
    )

    decide = "pgkg-source:function:fixture.c:6:5:decide"
    runtime_observation = "observation:frida:O0:case0"
    loaded = tg.store.relations(kind="observes", source=runtime_observation)[0]["target"]
    source_claim = "claim:source-decide-call-candidate:v1"
    runtime_claim = "claim:runtime-o0-case0-main-decide:v1"
    source_assessment = "assessment:source-decide-call-candidate:initial"
    runtime_assessment = "assessment:runtime-o0-case0-main-decide:initial"
    tg.record(
        [
            obj(
                "ClaimVersion",
                source_claim,
                {
                    "statement": "The selected static model contains a structural call candidate from decide to record_action",
                    "quantifier": "model-membership",
                    "demo_control": True,
                },
            ),
            obj(
                "ClaimVersion",
                runtime_claim,
                {
                    "statement": "One main to decide call was observed in PGKG-B01 O0 case0",
                    "quantifier": "single-observed-execution",
                    "demo_control": True,
                },
            ),
        ],
        [
            rel("depends_on", source_claim, decide),
            rel("applies_to", source_claim, imported["source"]),
            rel("applies_to", runtime_claim, loaded),
        ],
        metadata={"operation": "register_demo_claims"},
        recorded_at="2026-12-15T00:01:00Z",
    )
    tg.assess(
        source_assessment,
        source_claim,
        status="supported_in",
        scope={"source_revision": imported["source"], "model": imported["static_models"]["O0"]},
        evidence_ids=[imported["static_models"]["O0"]],
        recorded_at="2026-12-15T00:02:00Z",
    )
    tg.assess(
        runtime_assessment,
        runtime_claim,
        status="supported_in",
        scope={"loaded_image": loaded, "case": "case0"},
        evidence_ids=[runtime_observation],
        recorded_at="2026-12-15T00:03:00Z",
    )
    tg.new_knowledge_version(
        "knowledge:demo:k0",
        [source_assessment, runtime_assessment],
        reason="initial scoped assessments; no universal obligation is claimed",
        recorded_at="2026-12-15T00:04:00Z",
    )

    # Control 1: a source patch without a build or loaded-image transition.
    patch = "change:demo:patch-without-restart"
    mapping = "mapping:demo:decide-unknown"
    tg.record(
        [
            obj(
                "SourceRevision",
                "source:demo:synthetic-r1",
                {"synthetic": True, "content_address": None},
            ),
            obj(
                "ChangeSet",
                patch,
                {"kind": "source-patch", "synthetic": True, "restart": False},
            ),
            obj(
                "RevisionMapping",
                mapping,
                {"status": "unknown", "synthetic": True},
            ),
        ],
        [
            rel("produces", patch, "source:demo:synthetic-r1"),
            rel("affects", patch, decide),
            rel("mapping_unknown", patch, decide),
            rel("generated_by", mapping, patch),
            rel("pgkg:maps-from", mapping, decide),
        ],
        metadata={"operation": "source_patch_without_restart"},
        recorded_at="2026-12-15T00:05:00Z",
    )
    recheck = tg.recheck_set(patch)
    tg.assess(
        "assessment:source-decide-call-candidate:after-patch",
        source_claim,
        status="unknown_in",
        scope={"source_revision": "source:demo:synthetic-r1"},
        evidence_ids=[patch],
        recorded_at="2026-12-15T00:06:00Z",
    )
    tg.new_knowledge_version(
        "knowledge:demo:k1",
        [runtime_assessment, "assessment:source-decide-call-candidate:after-patch"],
        previous_id="knowledge:demo:k0",
        reason="source-scoped assessment became unknown; old runtime evidence stayed in its loaded-image scope",
        recorded_at="2026-12-15T00:07:00Z",
    )

    # Control 2: a query is also a configuration-changing activity.
    context = {"backend": "demo-backend", "session": "demo-session", "transaction": "tx1"}
    before = configuration_from_pg_settings(
        [{"name": "work_mem", "setting": "4MB", "source": "session", "pending_restart": False}],
        context=context,
        state_id="config:demo:set-local:before",
    )
    during = configuration_from_pg_settings(
        [{"name": "work_mem", "setting": "8MB", "source": "session", "pending_restart": False}],
        context=context,
        state_id="config:demo:set-local:during",
    )
    after = configuration_from_pg_settings(
        [{"name": "work_mem", "setting": "4MB", "source": "session", "pending_restart": False}],
        context=context,
        state_id="config:demo:set-local:after",
    )
    tg.record(
        [
            before,
            during,
            after,
            obj(
                "Excitation",
                "activity:demo:set-local",
                {"kind": "query", "sql": "SET LOCAL work_mem = '8MB'", "synthetic": True},
            ),
        ],
        [
            rel("uses", "activity:demo:set-local", before["id"]),
            rel("generated_by", during["id"], "activity:demo:set-local"),
            rel("generated_by", after["id"], "activity:demo:set-local"),
            rel("supersedes", during["id"], before["id"]),
            rel("supersedes", after["id"], during["id"]),
        ],
        metadata={"operation": "query_changes_effective_configuration"},
        recorded_at="2026-12-15T00:08:00Z",
    )

    # Control 3: equal effective values do not erase configuration provenance.
    provenance_a = configuration_from_pg_settings(
        [{
            "name": "shared_buffers",
            "setting": "128MB",
            "source": "configuration file",
            "sourcefile": "postgresql.conf",
            "sourceline": 2,
            "pending_restart": False,
        }],
        context=context,
        state_id="config:demo:provenance:a",
    )
    provenance_b = configuration_from_pg_settings(
        [{
            "name": "shared_buffers",
            "setting": "128MB",
            "source": "command line",
            "sourcefile": None,
            "sourceline": None,
            "pending_restart": True,
        }],
        context=context,
        state_id="config:demo:provenance:b",
    )
    artifact = configuration_artifact_from_file(PROJECT / "examples/postgresql.conf")
    tg.record(
        [provenance_a, provenance_b, artifact],
        metadata={"operation": "configuration_artifact_and_provenance_controls"},
        recorded_at="2026-12-15T00:09:00Z",
    )

    # Control 4: local backend observations cannot be promoted to a global cut.
    tg.record(
        [
            obj(
                "Observation",
                "observation:demo:backend:a",
                {
                    "projection": "backend-local-probe",
                    "target": "backend-a",
                    "interval": {"start": "2026-12-15T00:10:00Z", "end": "2026-12-15T00:10:01Z"},
                    "causal_position": {"backend": "a", "sequence": 1},
                    "observer": {"kind": "synthetic SQL probe"},
                    "instrumentation": "demo control",
                    "consistency": "local",
                    "values": {"x": 0},
                },
            ),
            obj(
                "Observation",
                "observation:demo:backend:b",
                {
                    "projection": "backend-local-probe",
                    "target": "backend-b",
                    "interval": {"start": "2026-12-15T00:10:00.500Z", "end": "2026-12-15T00:10:01.500Z"},
                    "causal_position": {"backend": "b", "sequence": 1},
                    "observer": {"kind": "synthetic SQL probe"},
                    "instrumentation": "demo control",
                    "consistency": "local",
                    "values": {"x": 1},
                },
            ),
        ],
        metadata={"operation": "concurrent_local_observations"},
        recorded_at="2026-12-15T00:10:02Z",
    )
    tg.derive_state_estimate(
        "state:demo:assembled-backends",
        ["observation:demo:backend:a", "observation:demo:backend:b"],
        {"backend-a": {"x": 0}, "backend-b": {"x": 1}},
        consistency="unknown",
        coverage={"targets": ["backend-a", "backend-b"], "consistent_cut": False},
        recorded_at="2026-12-15T00:10:03Z",
    )

    report = {
        "schema": "timegraph-mvp-demo-report-v1",
        "status": "PASS — PGKG-B01 fixture plus explicit synthetic controls",
        "scope": {
            "real_execution_evidence": "owned PGKG-B01 C fixture only",
            "postgresql_server_executed": False,
            "automatic_obligation_discovery": False,
            "production_postgresql_storage_backend": False,
        },
        "verification": {
            "store": tg.store.verify(),
            "external_evidence": verify_pgkg_b01_evidence(
                tg, PROJECT / "examples/PGKG-B01"
            ),
        },
        "summary": tg.store.summary(),
        "import": imported,
        "controls": {
            "patch_without_restart": {
                "recheck": recheck,
                "runtime_claim_absent": runtime_claim not in {
                    item["claim_version"] for item in recheck["claims"]
                },
                "loaded_images_after_patch": len(tg.store.objects("LoadedImage")),
            },
            "set_local": {
                "before_during": tg.diff_configuration(before["id"], during["id"]),
                "before_after": tg.diff_configuration(before["id"], after["id"]),
            },
            "same_value_different_provenance": tg.diff_configuration(
                provenance_a["id"], provenance_b["id"]
            ),
            "concurrent_cut": tg.global_state_value("state:demo:assembled-backends", "x"),
            "frida": {
                "observations": len(imported["runtime_observations"]),
                "compile_events_used": sorted({
                    item["payload"]["compile_events_used"]
                    for item in tg.store.objects("Observation")
                    if item["id"].startswith("observation:frida:")
                }),
                "observed_call_summaries": len(tg.store.relations(kind="pgkg:observed-call-summary")),
                "static_call_candidates": len(tg.store.relations(kind="pgkg:static-call-candidate")),
            },
        },
        "runtime_provenance": tg.why(runtime_assessment),
    }
    (demo / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (demo / "timegraph.json").write_text(
        json.dumps(tg.store.export(), ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (demo / "timegraph.dot").write_text(tg.export_dot(), encoding="utf-8")
    print(json.dumps({"status": report["status"], "summary": report["summary"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
