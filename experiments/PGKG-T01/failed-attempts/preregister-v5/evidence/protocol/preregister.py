#!/usr/bin/env python3
"""Preregister PGKG-T01 identity and predictions before test-cluster SQL."""
from __future__ import annotations

import hashlib
import json
import platform
import shutil
import subprocess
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


def dump(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--install", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--database", type=Path, default=PROJECT / "demo/t01-timegraph.db")
    args = parser.parse_args()
    if args.database.exists() or (ROOT / "preregistration.json").exists():
        raise RuntimeError("T01 preregistration already exists; refusing to overwrite it")
    protocol = json.loads((ROOT / "protocol.json").read_text(encoding="utf-8"))
    install = args.install.resolve()
    source = args.source.resolve()
    postgres = install / "bin/postgres"
    extension = install / "lib/postgresql/pg_trgm.so"
    version = subprocess.check_output([str(postgres), "--version"], text=True).strip()
    if version != protocol["source"]["version"]:
        raise ValueError(f"unexpected version: {version}")
    head = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
    tree = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD^{tree}"], text=True).strip()
    dirty = subprocess.check_output(["git", "-C", str(source), "status", "--porcelain=v1", "--untracked-files=no"], text=True).strip()
    if head != protocol["source"]["commit"] or tree != protocol["source"]["tree"] or dirty:
        raise ValueError("source revision/tree differs from protocol or tracked tree is dirty")

    evidence = ROOT / "evidence"
    if evidence.exists():
        raise RuntimeError("T01 evidence already exists")
    (evidence / "protocol").mkdir(parents=True)
    (evidence / "upstream").mkdir(parents=True)
    for name in ("protocol.json", "preregister.py"):
        shutil.copyfile(ROOT / name, evidence / "protocol" / name)
    for patch in protocol["cf6454"]["patches"]:
        shutil.copyfile(ROOT / "upstream" / patch, evidence / "upstream" / patch)
    for path in sorted((ROOT / "build/base").glob("*")):
        if path.is_file():
            target = evidence / "build/base/logs" / path.name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
    for relative in (
        "contrib/pg_trgm/trgm.h", "contrib/pg_trgm/trgm_op.c",
        "contrib/pg_trgm/trgm_gin.c", "contrib/pg_trgm/trgm_gist.c",
        "contrib/pg_trgm/trgm_regexp.c", "src/backend/utils/adt/like.c",
        "src/backend/utils/adt/pg_locale.c", "src/backend/utils/adt/pg_locale_libc.c",
        "src/backend/utils/adt/pg_locale_icu.c", "src/backend/tsearch/ts_locale.c",
    ):
        target = evidence / "source" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / relative, target)
    packaged_postgres = evidence / "build/base/postgres.bin"
    # The delivery mount removes *.so files; preserve exact bytes with a .bin suffix.
    packaged_extension = evidence / "build/base/pg_trgm.so.bin"
    packaged_postgres.parent.mkdir(parents=True, exist_ok=True)
    # Avoid sendfile(2): the portal mount can return ENOENT for large binaries.
    subprocess.run(["cp", str(postgres), str(packaged_postgres)], check=True)
    subprocess.run(["cp", str(extension), str(packaged_extension)], check=True)

    configure = subprocess.check_output([str(install / "bin/pg_config"), "--configure"], text=True).strip()
    compiler = subprocess.check_output(["gcc", "--version"], text=True).splitlines()[0]
    header_version = ""
    for line in Path("/usr/include/unicode/uvernum.h").read_text(encoding="utf-8").splitlines():
        if line.startswith('#define U_ICU_VERSION "'):
            header_version = line.split('"')[1]
    package = subprocess.check_output(
        ["dpkg-query", "-W", "-f=${Version}", "libicu72"], text=True
    ).strip()
    needed = subprocess.check_output(["readelf", "-d", str(postgres)], text=True)
    icu_needed = sorted({token.strip("[]") for token in needed.split() if token.startswith("[libicu")})
    build = {
        "schema": "pgkg-t01-build-v1", "variant": "base", "version": version,
        "source_commit": head, "source_tree": tree, "tracked_tree_dirty": bool(dirty),
        "machine": platform.machine(), "platform": platform.platform(),
        "configure": configure, "compiler": compiler,
        "icu": {"headers_release": header_version, "runtime_package": package,
                "elf_needed": icu_needed,
                "caution": "icu_unicode_version() and collation versions are not ICU release identifiers"},
        "postgres": {"path": "build/base/postgres.bin", "sha256": sha256(packaged_postgres), "size": packaged_postgres.stat().st_size},
        "pg_trgm": {"path": "build/base/pg_trgm.so.bin", "sha256": sha256(packaged_extension), "size": packaged_extension.stat().st_size},
    }
    dump(evidence / "build/base/build.json", build)
    dump(evidence / "host.json", {
        "schema": "pgkg-t01-host-v1", "platform": platform.platform(),
        "python": platform.python_version(), "available_locales": ["C", "C.utf8", "POSIX"],
        "limitations": ["One Linux host; glibc tr_TR.UTF-8 is not initially available.", "No production or cross-version generalization."],
    })

    def evidence_object(path: Path) -> dict:
        relative = path.relative_to(evidence).as_posix()
        return obj("Evidence", f"evidence:pgkg-t01:{sha256(path)}:{relative}", {
            "experiment": "PGKG-T01", "path": relative, "sha256": sha256(path),
            "size": path.stat().st_size,
        })

    evidence_objects = {path.relative_to(evidence).as_posix(): evidence_object(path)
                        for path in sorted(evidence.rglob("*")) if path.is_file()}
    source_id = f"source:postgresql:{head}"
    build_id = f"build:pgkg-t01:base:{build['postgres']['sha256']}"
    obligation_id = "obligation:pgkg-t01:index-no-false-negative:v1"
    model_id = "structure:pgkg-t01:trgm-collation-paths:v1"
    tg = TimeGraph(args.database)
    objects = list(evidence_objects.values()) + [
        obj("SourceRevision", source_id, {"repository": protocol["source"]["repository"], "commit": head, "tree": tree, "version": version}),
        obj("BuildArtifact", build_id, build),
        obj("StructuralModel", model_id, {
            "status": "static-candidate-paths-not-runtime-proof",
            "paths": ["operator acceptance", "generate_trgm_only", "generate_wildcard_trgm", "createTrgmNFA", "GIN candidate/consistent", "GiST leaf/internal consistent"],
            "collation_sensitive": ["find_word", "str_tolower", "convertPgWchar", "regex REG_ICASE", "nondeterministic equality"],
            "limits": ["No runtime activation has been observed.", "Static reachability is not an executed trajectory."],
        }),
        obj("ObligationCandidate", obligation_id, {
            "statement": "For every visible row, P(s,q,c)=TRUE implies F(q,T(s)) passes the row to recheck.",
            "scope": "All pg_trgm index strategies; leaf and internal GiST decisions; recheck cannot recover an excluded TID",
            "external_oracle": "Fresh sequential-scan result on identical visible rows and collation",
        }),
    ]
    relations = [
        rel("built_from", build_id, source_id), rel("models", model_id, build_id),
        rel("applies_to", obligation_id, source_id), rel("depends_on", obligation_id, model_id),
        rel("derived_from", build_id, evidence_objects["build/base/build.json"]["id"]),
        rel("derived_from", build_id, evidence_objects["build/base/postgres.bin"]["id"]),
        rel("derived_from", build_id, evidence_objects["build/base/pg_trgm.so.bin"]["id"]),
    ]
    for name in ("contrib/pg_trgm/trgm_op.c", "contrib/pg_trgm/trgm_gin.c", "contrib/pg_trgm/trgm_gist.c", "contrib/pg_trgm/trgm_regexp.c"):
        relations.append(rel("derived_from", model_id, evidence_objects[f"source/{name}"]["id"]))
    tg.record(objects, relations, metadata={"operation": "pgkg_t01_identity", "runtime_observations": 0, "mode": protocol["mode"]})

    planned = {}
    objects, relations = [], []
    for variant in protocol["variants"]:
        for workload in ("sigma", "turkish-column", "nondeterministic-equality"):
            name = f"{variant}:{workload}"
            activity_id = f"activity:pgkg-t01:planned:{name}"
            planned[name] = activity_id
            objects.append(obj("Excitation", activity_id, {"stage": "planned", "variant": variant, "workload": workload, "protocol": protocol["sigma_workload"] if workload == "sigma" else protocol["environments"]}))
            relations.extend([rel("uses", activity_id, model_id), rel("applies_to", activity_id, source_id)])
    history_id = "activity:pgkg-t01:planned:history-fb1a"
    planned["history-fb1a"] = history_id
    objects.append(obj("Excitation", history_id, {"stage": "planned", "before": "fb1a18810f07fc3b722392103d67ce8ed188b63d^", "after": "fb1a18810f07fc3b722392103d67ce8ed188b63d", "workload": "sigma"}))
    relations.append(rel("applies_to", history_id, source_id))
    tg.record(objects, relations, metadata={"operation": "pgkg_t01_planned_excitations", "runtime_observations": 0})

    prediction_ids = {}
    objects, relations = [], []
    for name, prediction in protocol["predictions"].items():
        claim_id = f"claim:pgkg-t01:prediction:{name}:v1"
        prediction_ids[name] = claim_id
        objects.append(obj("ClaimVersion", claim_id, {
            "statement": prediction["statement"], "oracle": prediction["oracle"],
            "prediction": True, "preregistered": True,
            "quantifier": "exact-build-and-workload-scope",
            "observations_used_at_registration": 0,
            "known_outcome_disclosure": protocol["mode"],
        }))
        relations.extend([
            rel("depends_on", claim_id, obligation_id), rel("depends_on", claim_id, model_id),
            rel("applies_to", claim_id, source_id),
            rel("derived_from", claim_id, evidence_objects["protocol/protocol.json"]["id"]),
        ])
        for activity in planned.values():
            relations.append(rel("uses", claim_id, activity))
    tg.record(objects, relations, metadata={"operation": "pgkg_t01_preregister_predictions", "runtime_observations": 0, "predictions_modified_after_observation": False})
    verification = tg.store.verify()
    result = {
        "schema": "pgkg-t01-preregistration-v1", "source": source_id,
        "build": {"id": build_id, **build}, "model": model_id, "obligation": obligation_id,
        "planned_workloads": planned, "predictions": prediction_ids,
        "evidence": {name: item["id"] for name, item in evidence_objects.items()},
        "protocol_sha256": sha256(ROOT / "protocol.json"),
        "runtime_observations_recorded": 0,
        "head": verification["head"], "commit_seq": verification["commits"],
        "store_summary": tg.store.summary(),
    }
    dump(ROOT / "preregistration.json", result)
    dump(PROJECT / "demo/t01-preregistration-export.json", tg.store.export())
    print(json.dumps({"head": result["head"], "commit_seq": result["commit_seq"], "predictions": prediction_ids, "runtime_observations_recorded": 0, "mode": protocol["mode"]}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
