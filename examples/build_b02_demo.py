"""Build the PostgreSQL-master TimeGraph demo and a scoped patch revision."""

from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from timegraph.adapters.pgkg_b02 import (  # noqa: E402
    import_pgkg_b02,
    register_pgkg_b02_knowledge,
    verify_pgkg_b02_evidence,
)
from timegraph.core import TimeGraph, obj, rel  # noqa: E402


EVIDENCE = PROJECT / "experiments/PGKG-B02/evidence"


def main() -> int:
    demo = PROJECT / "demo"
    demo.mkdir(exist_ok=True)
    database = demo / "b02-timegraph.db"
    for suffix in ("", "-wal", "-shm"):
        Path(str(database) + suffix).unlink(missing_ok=True)
    tg = TimeGraph(database)
    imported = import_pgkg_b02(tg, EVIDENCE, recorded_at="2026-12-16T00:00:00Z")
    knowledge = register_pgkg_b02_knowledge(
        tg, imported, recorded_at="2026-12-16T00:01:00Z"
    )

    # Explicit synthetic change control: no new build or loaded image is invented.
    patch = "change:pgkg-b02:synthetic-target-patch-without-rebuild"
    new_source = "source:pgkg-b02:synthetic-r1"
    mapping = "mapping:pgkg-b02:target-unknown"
    tg.record([
        obj("SourceRevision", new_source, {"synthetic": True, "content_address": None}),
        obj("ChangeSet", patch, {
            "kind": "source-patch", "synthetic": True, "rebuild": False, "restart": False,
        }),
        obj("RevisionMapping", mapping, {"status": "unknown", "synthetic": True}),
    ], [
        rel("produces", patch, new_source),
        rel("affects", patch, imported["function"]),
        rel("mapping_unknown", patch, imported["function"]),
        rel("generated_by", mapping, patch),
        rel("pgkg:maps-from", mapping, imported["function"]),
    ], metadata={"operation": "b02_patch_without_rebuild"}, recorded_at="2026-12-16T00:02:00Z")
    recheck = tg.recheck_set(patch)
    affected_claims = {item["claim_version"] for item in recheck["claims"]}
    if knowledge["static_claim"] not in affected_claims or knowledge["runtime_claim"] in affected_claims:
        raise RuntimeError("unexpected B02 patch/recheck scope")
    after_patch = "assessment:pgkg-b02:additems-recompress:structural:after-patch"
    tg.assess(
        after_patch, knowledge["static_claim"], status="unknown_in",
        scope={"source_revision": new_source}, evidence_ids=[patch],
        recorded_at="2026-12-16T00:03:00Z",
    )
    tg.new_knowledge_version(
        "knowledge:pgkg-b02:k1",
        [after_patch, knowledge["runtime_assessment"], *knowledge["wal_assessments"]],
        previous_id=knowledge["knowledge"],
        reason="Synthetic target patch makes the new-source structural assessment unknown; old loaded-image observations remain valid only in their original scope.",
        recorded_at="2026-12-16T00:04:00Z",
    )

    verification = json.loads((EVIDENCE / "verification.json").read_text(encoding="utf-8"))
    report = {
        "schema": "timegraph-pgkg-b02-demo-report-v1",
        "status": "PASS — PostgreSQL master exact-build structural/runtime evidence",
        "scope": {
            "repository": "https://github.com/postgres/postgres.git",
            "commit": "2f2e51e9a28be3e7f2febd41d9a404c02462ae24",
            "postgresql_version": imported["postgresql_version"],
            "postgresql_server_executed": True,
            "real_execution_evidence": "three bounded workloads on one backend at a time; target-function blocks only",
            "automatic_obligation_discovery": "manual target selection plus automatic local guarded-assignment extraction; not open-world",
            "negative_control_semantics": "not observed is not refutation",
            "production_postgresql_storage_backend": False,
        },
        "verification": {
            "store": tg.store.verify(),
            "machine_and_build": verification,
            "external_evidence": verify_pgkg_b02_evidence(tg, EVIDENCE),
        },
        "summary": tg.store.summary(),
        "import": imported,
        "knowledge": knowledge,
        "controls": {
            "machine_paths": {
                name: {
                    "assessment": item["execution_assessment"],
                    "hits": item["candidate_path_hits"],
                    "ordered_blocks": item["ordered_blocks"],
                    "wal_level": item["wal_level"],
                    "relation": item["relation_state"],
                } for name, item in verification["controls"].items()
            },
            "configuration_before_after": {
                name: tg.diff_configuration(ids["before"], ids["after"])
                for name, ids in imported["configuration_states"].items()
            },
            "patch_without_rebuild": {
                "recheck": recheck,
                "static_claim_rechecked": knowledge["static_claim"] in affected_claims,
                "old_runtime_claim_rechecked": knowledge["runtime_claim"] in affected_claims,
                "loaded_images_after_patch": len(tg.store.objects("LoadedImage")),
            },
        },
        "runtime_provenance": tg.why(knowledge["runtime_assessment"]),
    }
    (demo / "b02-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (demo / "b02-timegraph.json").write_text(
        json.dumps(tg.store.export(), ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (demo / "b02-timegraph.dot").write_text(tg.export_dot(), encoding="utf-8")
    print(json.dumps({"status": report["status"], "summary": report["summary"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
