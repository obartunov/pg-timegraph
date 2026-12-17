#!/usr/bin/env python3
"""Run the frozen T01 SQL workload against one exact PostgreSQL installation."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def sha256(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def dump(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def run(command: list[str], *, env: dict[str, str], log: Path, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(command, text=True, capture_output=True, env=env)
    with log.open("a", encoding="utf-8") as stream:
        stream.write("$ " + json.dumps(command, ensure_ascii=False) + "\n")
        stream.write(result.stdout)
        stream.write(result.stderr)
        stream.write(f"exit={result.returncode}\n")
    if check and result.returncode != 0:
        raise RuntimeError(f"command failed ({result.returncode}); see {log}: {command}")
    return result


def codepoints(value: str) -> list[str]:
    return [f"U+{ord(char):04X}" for char in value]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--install", type=Path, required=True)
    parser.add_argument("--variant", required=True, choices=["base", "0001", "0001+0002", "history-before", "history-after"])
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--keep-cluster", action="store_true")
    parser.add_argument("--sigma-only", action="store_true", help="Run only the preregistered historical sigma boundary")
    args = parser.parse_args()
    install = args.install.resolve()
    bindir = install / "bin"
    out = ROOT / "evidence/runs" / args.variant
    if out.exists():
        raise RuntimeError(f"run directory exists: {out}")
    out.mkdir(parents=True)
    cluster = Path(f"/tmp/tg-t01-{args.variant.replace('+', '_')}-{args.port}")
    if cluster.exists():
        raise RuntimeError(f"cluster path exists: {cluster}")
    env = os.environ.copy()
    env.update({"LC_ALL": "C.UTF-8", "PGHOST": "/tmp", "PGPORT": str(args.port), "PGUSER": "kimi"})
    postgres = bindir / "postgres"
    extension = install / "lib/postgresql/pg_trgm.so"
    identity = {
        "variant": args.variant, "postgres": str(postgres), "postgres_sha256": sha256(postgres),
        "pg_trgm": str(extension), "pg_trgm_sha256": sha256(extension),
        "version": subprocess.check_output([str(postgres), "--version"], text=True).strip(),
        "configure": subprocess.check_output([str(bindir / "pg_config"), "--configure"], text=True).strip(),
        "platform": platform.platform(),
    }
    dump(out / "build.json", identity)
    setup_log = out / "setup.log"
    started = False
    run_record: dict[str, object] = {"schema": "pgkg-t01-run-v1", "variant": args.variant, "build": identity, "valid": False, "errors": []}
    try:
        run([str(bindir / "initdb"), "-D", str(cluster), "--encoding=UTF8", "--locale=C.UTF-8", "--auth=trust", "--no-instructions"], env=env, log=setup_log)
        (cluster / "postgresql.conf").write_text((cluster / "postgresql.conf").read_text(encoding="utf-8") + f"\nlisten_addresses = ''\nunix_socket_directories = '/tmp'\nport = {args.port}\nlogging_collector = off\n", encoding="utf-8")
        run([str(bindir / "pg_ctl"), "-D", str(cluster), "-l", str(out / "postmaster.log"), "-w", "start"], env=env, log=setup_log)
        started = True

        def psql(database: str, sql: str, *, check: bool = True) -> subprocess.CompletedProcess[str]:
            return run([str(bindir / "psql"), "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-d", database, "-c", sql], env=env, log=out / "psql.log", check=check)

        psql("postgres", "CREATE DATABASE k_und TEMPLATE template0 ENCODING 'UTF8' LOCALE_PROVIDER icu ICU_LOCALE 'und' LOCALE 'C.UTF-8'")
        psql("postgres", "CREATE DATABASE k_libc TEMPLATE template0 ENCODING 'UTF8' LOCALE_PROVIDER libc LOCALE 'C.UTF-8'")
        psql("k_und", "CREATE EXTENSION pg_trgm")
        psql("k_libc", "CREATE EXTENSION pg_trgm")
        psql("k_und", "CREATE TABLE t01_sigma(id integer PRIMARY KEY, s text NOT NULL); INSERT INTO t01_sigma VALUES (0, 'ΟΔΟΣ'), (1, 'ΟΔΟΣΑ')")
        psql("k_und", "CREATE TABLE t01_tr(id integer PRIMARY KEY, s text COLLATE \"tr-x-icu\" NOT NULL); INSERT INTO t01_tr VALUES (8, 'İSTANBUL'), (9, 'istanbul')")
        psql("k_libc", "CREATE COLLATION t01_ci (provider=icu, locale='und-u-ks-level2', deterministic=false)")
        psql("k_libc", "CREATE TABLE t01_ci(id integer PRIMARY KEY, s text COLLATE t01_ci NOT NULL); INSERT INTO t01_ci VALUES (15, 'ﬁle'), (16, 'FILE'), (17, 'file')")

        # Keep one backend alive while its actual ICU mappings are captured.
        sleeper = subprocess.Popen(
            ["stdbuf", "-oL", str(bindir / "psql"), "-X", "-q", "-At", "-d", "k_und"],
            text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
        )
        sleeper.stdin.write("SELECT pg_backend_pid();\n")
        sleeper.stdin.flush()
        backend_pid = int(sleeper.stdout.readline().strip())
        sleeper.stdin.write("SELECT pg_sleep(10);\n")
        sleeper.stdin.flush()
        time.sleep(0.2)
        maps = Path(f"/proc/{backend_pid}/maps").read_text(encoding="utf-8")
        (out / "backend-maps.txt").write_text(maps, encoding="utf-8")
        icu_maps = sorted({line.strip() for line in maps.splitlines() if "libicu" in line})
        sleeper.stdin.write("\\q\n")
        sleeper.stdin.flush()
        sleeper.stdin.close()
        sleeper.wait(timeout=25)
        if sleeper.returncode != 0:
            raise RuntimeError(f"backend sleeper failed: {sleeper.stderr.read()}")
        metadata = {
            "backend_pid": backend_pid, "icu_maps": icu_maps,
            "icu_package": subprocess.check_output(["dpkg-query", "-W", "-f=${Package} ${Version} ${Architecture}", "libicu72"], text=True).strip(),
            "server_version": psql("k_und", "SHOW server_version").stdout.strip(),
            "server_encoding": psql("k_und", "SHOW server_encoding").stdout.strip(),
            "icu_unicode_version": psql("k_und", "SELECT icu_unicode_version()").stdout.strip(),
            "database_collations": psql("k_und", "SELECT datname, datlocprovider, datlocale FROM pg_database WHERE datname IN ('k_und','k_libc') ORDER BY datname").stdout.strip(),
            "column_collations": psql("k_und", "SELECT c.relname, a.attname, a.attcollation::regcollation::text, co.collprovider, co.collcollate FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid LEFT JOIN pg_collation co ON co.oid=a.attcollation WHERE c.relname IN ('t01_sigma','t01_tr') AND a.attname='s' ORDER BY c.relname").stdout.strip(),
        }
        dump(out / "runtime-environment.json", metadata)

        lower_rows = {}
        for source in ("ΟΔΟΣ", "ΟΔΟΣΑ"):
            lowered = psql("k_und", f"SELECT lower('{source}')").stdout.strip()
            lower_rows[source] = {"lower": lowered, "source_codepoints": codepoints(source), "lower_codepoints": codepoints(lowered)}
        dump(out / "lowercase.json", lower_rows)
        trigrams = {
            "ΟΔΟΣ": psql("k_und", "SELECT show_trgm('ΟΔΟΣ')").stdout.strip(),
            "ΟΔΟΣΑ": psql("k_und", "SELECT show_trgm('ΟΔΟΣΑ')").stdout.strip(),
            "lower_ΟΔΟΣ": psql("k_und", "SELECT show_trgm(lower('ΟΔΟΣ'))").stdout.strip(),
            "lower_ΟΔΟΣΑ": psql("k_und", "SELECT show_trgm(lower('ΟΔΟΣΑ'))").stdout.strip(),
            "literal_pattern": psql("k_und", "SELECT show_trgm('%ΟΔΟΣ%')").stdout.strip(),
        }
        dump(out / "show-trgm.json", trigrams)

        workloads = [
            {"name": "sigma-like", "database": "k_und", "table": "t01_sigma", "predicate": "s LIKE '%ΟΔΟΣ%'", "strategies": [3]},
            {"name": "sigma-regex", "database": "k_und", "table": "t01_sigma", "predicate": "s ~ 'ΟΔΟΣ'", "strategies": [5]},
            {"name": "turkish-column-ilike", "database": "k_und", "table": "t01_tr", "predicate": "s ILIKE '%istanbul%'", "strategies": [4]},
            {"name": "nondeterministic-equality", "database": "k_libc", "table": "t01_ci", "predicate": "s = 'file'", "strategies": [11]},
            {"name": "nondeterministic-like", "database": "k_libc", "table": "t01_ci", "predicate": "s LIKE '%file%'", "strategies": [3]},
        ]
        if args.sigma_only:
            workloads = [item for item in workloads if str(item["name"]).startswith("sigma-")]
        results: dict[str, object] = {}
        for workload in workloads:
            name = str(workload["name"])
            database = str(workload["database"])
            table = str(workload["table"])
            predicate = str(workload["predicate"])
            # Do not add ORDER BY: on two-row tables the planner otherwise uses the
            # primary-key index for ordering and never considers the trigram path.
            select = f"SELECT id FROM {table} WHERE {predicate}"
            workload_result: dict[str, object] = {"predicate": predicate, "database": database}
            psql(database, f"DROP INDEX IF EXISTS {table}_gin; DROP INDEX IF EXISTS {table}_gist")
            seq_ids = sorted(int(line) for line in psql(database, select).stdout.splitlines() if line.strip())
            workload_result["seq"] = {"ids": seq_ids}
            for method, opclass in (("gin", "gin_trgm_ops"), ("gist", "gist_trgm_ops")):
                index_name = f"{table}_{method}"
                psql(database, f"CREATE INDEX {index_name} ON {table} USING {method} (s {opclass})")
                explain = psql(database, "SET enable_seqscan=off; EXPLAIN (ANALYZE, COSTS OFF) " + select).stdout
                ids = sorted(int(line) for line in psql(database, "SET enable_seqscan=off; " + select).stdout.splitlines() if line.strip())
                used = index_name in explain
                workload_result[method] = {"ids": ids, "plan": explain, "required_index_in_plan": used}
                psql(database, "RESET enable_seqscan")
                psql(database, f"DROP INDEX {index_name}")
            results[name] = workload_result
        dump(out / "results.json", results)
        run_record.update({
            "valid": True,
            "validity_checks": {"all_preregistered_workloads": len(results) == (2 if args.sigma_only else 5), "required_index_in_every_index_plan": all(item[method]["required_index_in_plan"] for item in results.values() for method in ("gin", "gist"))},
            "loaded_image": {"backend_pid": backend_pid, "icu_maps": icu_maps},
            "results_file": "results.json",
        })
        if not run_record["validity_checks"]["required_index_in_every_index_plan"]:
            run_record["valid"] = False
            run_record["errors"].append("At least one forced-index plan did not name the required index")
    except Exception as error:
        run_record["errors"].append(f"{type(error).__name__}: {error}")
        raise
    finally:
        dump(out / "run.json", run_record)
        if started:
            run([str(bindir / "pg_ctl"), "-D", str(cluster), "-m", "fast", "-w", "stop"], env=env, log=setup_log, check=False)
        if not args.keep_cluster:
            shutil.rmtree(cluster, ignore_errors=True)
    print(json.dumps({"variant": args.variant, "valid": run_record["valid"], "results": json.loads((out / "results.json").read_text(encoding="utf-8")) if (out / "results.json").exists() else None}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if run_record["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
