#!/usr/bin/env python3
"""Baseline obligations for all 11 GiST strategies and empty-key fallback."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from collect import dump, run, sha256  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--install", type=Path, required=True)
    parser.add_argument("--port", type=int, default=55439)
    args = parser.parse_args()
    install = args.install.resolve()
    bindir = install / "bin"
    out = ROOT / "evidence/runs/all-strategies"
    if out.exists():
        raise RuntimeError(f"run exists: {out}")
    out.mkdir(parents=True)
    cluster = Path(f"/tmp/tg-t01-strategies-{args.port}")
    env = os.environ.copy()
    env.update({"LC_ALL": "C.UTF-8", "PGHOST": "/tmp", "PGPORT": str(args.port), "PGUSER": "kimi"})
    log = out / "setup.log"
    started = False
    try:
        run([str(bindir / "initdb"), "-D", str(cluster), "--encoding=UTF8", "--locale=C.UTF-8", "--auth=trust", "--no-instructions"], env=env, log=log)
        (cluster / "postgresql.conf").write_text((cluster / "postgresql.conf").read_text(encoding="utf-8") + f"\nlisten_addresses=''\nunix_socket_directories='/tmp'\nport={args.port}\n", encoding="utf-8")
        run([str(bindir / "pg_ctl"), "-D", str(cluster), "-l", str(out / "postmaster.log"), "-w", "start"], env=env, log=log)
        started = True

        def psql(sql: str, database: str = "k_und") -> str:
            return run([str(bindir / "psql"), "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-d", database, "-c", sql], env=env, log=out / "psql.log").stdout.strip()

        psql("CREATE DATABASE k_und TEMPLATE template0 ENCODING 'UTF8' LOCALE_PROVIDER icu ICU_LOCALE 'und' LOCALE 'C.UTF-8'", database="postgres")
        psql("CREATE EXTENSION pg_trgm; CREATE EXTENSION pageinspect")
        psql("CREATE TABLE t01_all(id integer PRIMARY KEY,s text NOT NULL); INSERT INTO t01_all VALUES (0,'ΟΔΟΣ'),(1,'ΟΔΟΣΑ'),(20,''),(21,'!'),(22,'A')")
        build = {"postgres_sha256": sha256(bindir / "postgres"), "pg_trgm_sha256": sha256(install / "lib/postgresql/pg_trgm.so")}
        dump(out / "build.json", build)
        predicates = {
            "1-similarity": ("SET pg_trgm.similarity_threshold=0.25; SELECT id FROM t01_all WHERE s % 'ΟΔΟΣ'", "gin"),
            "3-like": ("SELECT id FROM t01_all WHERE s LIKE '%ΟΔΟΣ%'", "gin"),
            "4-ilike": ("SELECT id FROM t01_all WHERE s ILIKE '%ΟΔΟΣ%'", "gin"),
            "5-regex": ("SELECT id FROM t01_all WHERE s ~ 'ΟΔΟΣ'", "gin"),
            "6-iregex": ("SELECT id FROM t01_all WHERE s ~* 'ΟΔΟΣ'", "gin"),
            "7-word-similarity": ("SET pg_trgm.word_similarity_threshold=0.25; SELECT id FROM t01_all WHERE s %> 'ΟΔΟΣ'", "gin"),
            "9-strict-word-similarity": ("SET pg_trgm.word_similarity_threshold=0.25; SELECT id FROM t01_all WHERE s %>> 'ΟΔΟΣ'", "gin"),
            "11-equality": ("SELECT id FROM t01_all WHERE s = 'ΟΔΟΣ'", "gin"),
            "empty-like": ("SELECT id FROM t01_all WHERE s LIKE '%%'", "gin"),
            "empty-regex": ("SELECT id FROM t01_all WHERE s ~ ''", "gin"),
        }
        results = {}
        for name, (select, _) in predicates.items():
            plain = select
            seq = sorted(int(x) for x in psql(plain).splitlines() if x)
            results[name] = {"seq": seq}
            for method, opclass in (("gin", "gin_trgm_ops"), ("gist", "gist_trgm_ops")):
                psql(f"DROP INDEX IF EXISTS t01_all_gin; DROP INDEX IF EXISTS t01_all_gist; CREATE INDEX t01_all_{method} ON t01_all USING {method}(s {opclass})")
                settings, _, query = select.partition("SELECT")
                plan = psql(settings + " SET enable_seqscan=off; EXPLAIN (ANALYZE,COSTS OFF) SELECT" + query)
                ids = sorted(int(x) for x in psql("SET enable_seqscan=off; " + select).splitlines() if x)
                results[name][method] = {"ids": ids, "losses": sorted(set(seq) - set(ids)), "plan_uses_required_index": f"t01_all_{method}" in plan, "plan": plan}
        distances = {"2-distance": "<->", "8-word-distance": "<->>", "10-strict-word-distance": "<->>>"}
        psql("DROP INDEX IF EXISTS t01_all_gin; DROP INDEX IF EXISTS t01_all_gist; CREATE INDEX t01_all_gist ON t01_all USING gist(s gist_trgm_ops)")
        for name, operator in distances.items():
            select = f"SELECT id, s {operator} 'ΟΔΟΣ' AS d FROM t01_all ORDER BY d"
            seq_lines = psql("SET enable_indexscan=off; SET enable_bitmapscan=off; " + select).splitlines()
            index_lines = psql("SET enable_seqscan=off; " + select).splitlines()
            plan = psql("SET enable_seqscan=off; EXPLAIN (ANALYZE,COSTS OFF) " + select)
            def parse(lines: list[str]) -> list[dict]:
                rows = [{"id": int(line.split("|")[0]), "distance": float(line.split("|")[1])} for line in lines]
                return sorted(rows, key=lambda row: (row["distance"], row["id"]))
            seq_rows, index_rows = parse(seq_lines), parse(index_lines)
            results[name] = {"seq": seq_rows, "gist": index_rows, "same_distance_order": seq_rows == index_rows, "plan": plan, "plan_uses_required_index": "t01_all_gist" in plan}

        # Prove a real multi-page GiST and rerun the sigma predicates on it.
        psql("INSERT INTO t01_all SELECT 1000+i, md5(i::text) FROM generate_series(1,5000) i")
        psql("DROP INDEX IF EXISTS t01_all_gin; DROP INDEX IF EXISTS t01_all_gist; CREATE INDEX t01_all_gist ON t01_all USING gist(s gist_trgm_ops)")
        multipage = {
            "relation_bytes": int(psql("SELECT pg_relation_size('t01_all_gist')")),
            "root_opaque": psql("SELECT * FROM gist_page_opaque_info(get_raw_page('t01_all_gist',0))"),
        }
        multipage["root_is_leaf"] = "leaf" in multipage["root_opaque"].lower()
        for name, predicate in (("sigma-like", "s LIKE '%ΟΔΟΣ%'"), ("sigma-regex", "s ~ 'ΟΔΟΣ'")):
            ids = sorted(int(x) for x in psql("SET enable_seqscan=off; SELECT id FROM t01_all WHERE " + predicate).splitlines() if x)
            multipage[name] = ids
        dump(out / "results.json", results)
        dump(out / "multipage-gist.json", multipage)
        valid = all(item[method]["plan_uses_required_index"] for key, item in results.items() if key in predicates for method in ("gin", "gist")) and all(item["plan_uses_required_index"] for key, item in results.items() if key in distances)
        dump(out / "run.json", {"schema": "pgkg-t01-all-strategies-v1", "valid": valid, "build": build, "scope": "Baseline obligations, not a validation of a new key transform", "multipage": multipage})
    finally:
        if started:
            run([str(bindir / "pg_ctl"), "-D", str(cluster), "-m", "fast", "-w", "stop"], env=env, log=log, check=False)
        shutil.rmtree(cluster, ignore_errors=True)
    print(json.dumps({"valid": valid, "losses": {key: {method: item[method]["losses"] for method in ("gin", "gist")} for key, item in results.items() if key in predicates}, "distance_order": {key: item["same_distance_order"] for key, item in results.items() if key in distances}, "multipage": multipage}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if valid else 1


if __name__ == "__main__":
    raise SystemExit(main())
