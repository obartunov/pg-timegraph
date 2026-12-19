#!/usr/bin/env python3
"""Register content-addressed recovery for Evidence paths reused during resume."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parents[1]
sys.path.insert(0, str(PROJECT))
from timegraph.core import TimeGraph, obj, rel  # noqa: E402


def sha256(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def dump(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main() -> int:
    tg = TimeGraph(ROOT / "t02-timegraph.db")
    before = tg.store.verify()["head"]
    relocations = []
    for evidence in tg.store.objects("Evidence"):
        payload = evidence["payload"]
        direct = ROOT / "evidence" / payload["path"]
        if direct.is_file() and sha256(direct) == payload["sha256"]:
            continue
        archived = ROOT / "evidence/archive" / payload["sha256"] / payload["path"]
        if not archived.is_file() or sha256(archived) != payload["sha256"]:
            raise RuntimeError(f"unrecovered Evidence: {evidence['id']}")
        relocations.append({
            "evidence_id": evidence["id"], "original_path": payload["path"],
            "sha256": payload["sha256"], "archive_path": archived.relative_to(ROOT / "evidence").as_posix(),
            "reason": "path reused during failed/resumed finalization; historical bytes retained by content address",
        })
    if len(relocations) != 4:
        raise RuntimeError(f"expected four verified relocations, got {len(relocations)}")
    index = ROOT / "evidence/archive/relocation-index.json"
    dump(index, {"schema": "pgkg-t02-evidence-relocation-v1", "relocations": relocations, "rule": "original path is preferred; archived content must match both registered SHA and Evidence id"})

    evidence_root = ROOT / "evidence"
    existing = {(item["payload"]["path"], item["payload"]["sha256"]) for item in tg.store.objects("Evidence")}
    objects, relations = [], []
    evidence_ids = {}
    for path in sorted(evidence_root.rglob("*")):
        if not path.is_file():
            continue
        digest = sha256(path)
        relative = path.relative_to(evidence_root).as_posix()
        if (relative, digest) in existing:
            continue
        item = obj("Evidence", f"evidence:pgkg-t02:{digest}:{relative}", {"experiment": "PGKG-T02", "path": relative, "sha256": digest, "size": path.stat().st_size})
        objects.append(item)
        evidence_ids[relative] = item["id"]
    repair_id = "packaging-repair:pgkg-t02:content-addressed-evidence:v1"
    objects.append(obj("PackagingRepair", repair_id, {
        "reason": "Failed/resumed finalization reused four Evidence paths; append-only graph objects were not edited.",
        "relocations": relocations, "semantic_assessments_changed": False,
        "archive_contract": "evidence/archive/<registered-sha256>/<original-path>",
    }))
    for item in relocations:
        relations.append(rel("derived_from", repair_id, item["evidence_id"]))
        archive_id = evidence_ids.get(item["archive_path"])
        if archive_id:
            relations.append(rel("uses", repair_id, archive_id))
    tg.record(objects, relations, metadata={"operation": "pgkg_t02_packaging_repair", "semantic_assessments_changed": False})
    after = tg.store.verify()["head"]
    final = load(ROOT / "finalization.json")
    final["pre_packaging_repair_head"] = before
    final["head"] = after
    final["packaging_repair"] = repair_id
    final["evidence_relocations"] = len(relocations)
    final["store_summary"] = tg.store.summary()
    dump(ROOT / "finalization.json", final)
    dump(ROOT / "t02-timegraph.json", tg.store.export())
    print(json.dumps({"before": before, "after": after, "relocations": relocations, "new_evidence": len(objects) - 1}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
