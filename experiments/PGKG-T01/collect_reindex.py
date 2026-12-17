#!/usr/bin/env python3
"""Compare old pg_trgm indexes under 0001 before and after REINDEX."""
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
    parser.add_argument("--base-install", type=Path, required=True)
    parser.add_argument("--patched-install", type=Path, required=True)
    parser.add_argument("--port", type=int, default=55440)
    args = parser.parse_args()
    base = args.base_install.resolve()
    patched = args.patched_install.resolve()
    out = ROOT / "evidence/runs/reindex-0001"
    if out.exists():
        raise RuntimeError(f"run exists: {out}")
    out.mkdir(parents=True)
    cluster = Path(f"/tmp/tg-t01-reindex-{args.port}")
    env = os.environ.copy()
    env.update({"LC_ALL": "C.UTF-8", "PGHOST": "/tmp", "PGPORT": str(args.port), "PGUSER": "kimi"})
    log = out / "setup.log"
    started = False
    try:
        run([str(base / "bin/initdb"), "-D", str(cluster), "--encoding=UTF8", "--locale=C.UTF-8", "--auth=trust", "--no-instructions"], env=env, log=log)
        (cluster / "postgresql.conf").write_text((cluster / "postgresql.conf").read_text(encoding="utf-8") + f"\nlisten_addresses=''\nunix_socket_directories='/tmp'\nport={args.port}\n", encoding="utf-8")
        run([str(base / "bin/pg_ctl"), "-D", str(cluster), "-l", str(out / "base-postmaster.log"), "-w", "start"], env=env, log=log)
        started = True

        def psql(install: Path, database: str, sql: str, log_name: str) -> str:
            return run([str(install / "bin/psql"), "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-d", database, "-c", sql], env=env, log=out / log_name).stdout.strip()

        psql(base, "postgres", "CREATE DATABASE k_und TEMPLATE template0 ENCODING 'UTF8' LOCALE_PROVIDER icu ICU_LOCALE 'und' LOCALE 'C.UTF-8'", "base-psql.log")
        psql(base, "k_und", "CREATE EXTENSION pg_trgm; CREATE TABLE t01_gin(id integer PRIMARY KEY,s text COLLATE \"tr-x-icu\"); CREATE TABLE t01_gist(id integer PRIMARY KEY,s text COLLATE \"tr-x-icu\"); INSERT INTO t01_gin VALUES(8,'İSTANBUL'),(9,'istanbul'); INSERT INTO t01_gist SELECT * FROM t01_gin; CREATE INDEX t01_gin_idx ON t01_gin USING gin(s gin_trgm_ops); CREATE INDEX t01_gist_idx ON t01_gist USING gist(s gist_trgm_ops)", "base-psql.log")
        run([str(base / "bin/pg_ctl"), "-D", str(cluster), "-m", "fast", "-w", "stop"], env=env, log=log)
        started = False
        run([str(patched / "bin/pg_ctl"), "-D", str(cluster), "-l", str(out / "patched-postmaster.log"), "-w", "start"], env=env, log=log)
        started = True
        result = {"base_postgres_sha256": sha256(base / "bin/postgres"), "patched_postgres_sha256": sha256(patched / "bin/postgres"), "base_pg_trgm_sha256": sha256(base / "lib/postgresql/pg_trgm.so"), "patched_pg_trgm_sha256": sha256(patched / "lib/postgresql/pg_trgm.so"), "old_index": {}, "after_reindex": {}}
        for phase in ("old_index", "after_reindex"):
            if phase == "after_reindex":
                psql(patched, "k_und", "REINDEX TABLE t01_gin; REINDEX TABLE t01_gist", "patched-psql.log")
            for table in ("t01_gin", "t01_gist"):
                seq = sorted(int(x) for x in psql(patched, "k_und", f"SELECT id FROM {table} WHERE s ILIKE '%istanbul%'", "patched-psql.log").splitlines() if x)
                select = f"SELECT id FROM {table} WHERE s ILIKE '%istanbul%'"
                ids = sorted(int(x) for x in psql(patched, "k_und", "SET enable_seqscan=off; " + select, "patched-psql.log").splitlines() if x)
                plan = psql(patched, "k_und", "SET enable_seqscan=off; EXPLAIN(ANALYZE,COSTS OFF) " + select, "patched-psql.log")
                result[phase][table] = {"seq": seq, "index": ids, "plan_uses_required_index": f"{table}_idx" in plan, "plan": plan}
        dump(out / "results.json", result)
        dump(out / "run.json", {"schema": "pgkg-t01-reindex-v1", "valid": True, "scope": "Same data directory created by base, then opened by 0001", "results": result})
    finally:
        if started:
            run([str(patched / "bin/pg_ctl"), "-D", str(cluster), "-m", "fast", "-w", "stop"], env=env, log=log, check=False)
        shutil.rmtree(cluster, ignore_errors=True)
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
