#!/usr/bin/env python3
"""Trace Turkish-collation, Unicode-fast and nondeterministic ICU cases."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from collect import dump, run, sha256  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--install", type=Path, required=True)
    parser.add_argument("--port", type=int, default=55437)
    args = parser.parse_args()
    install = args.install.resolve()
    bindir = install / "bin"
    out = ROOT / "evidence/traces/additional-cases"
    if out.exists():
        raise RuntimeError(f"trace directory exists: {out}")
    out.mkdir(parents=True)
    cluster = Path(f"/tmp/tg-t01-additional-{args.port}")
    env = os.environ.copy()
    env.update({"LC_ALL": "C.UTF-8", "PGHOST": "/tmp", "PGPORT": str(args.port), "PGUSER": "kimi"})
    setup_log = out / "setup.log"
    started = False
    errors = []
    results = {}
    backends = {}
    trace_path = out / "trace.jsonl"
    build = {"postgres_sha256": sha256(bindir / "postgres"), "pg_trgm_sha256": sha256(install / "lib/postgresql/pg_trgm.so")}
    dump(out / "observer-build.json", build)
    try:
        run([str(bindir / "initdb"), "-D", str(cluster), "--encoding=UTF8", "--locale=C.UTF-8", "--auth=trust", "--no-instructions"], env=env, log=setup_log)
        (cluster / "postgresql.conf").write_text((cluster / "postgresql.conf").read_text(encoding="utf-8") + f"\nlisten_addresses=''\nunix_socket_directories='/tmp'\nport={args.port}\n", encoding="utf-8")
        run([str(bindir / "pg_ctl"), "-D", str(cluster), "-l", str(out / "postmaster.log"), "-w", "start"], env=env, log=setup_log)
        started = True

        def psql(database: str, sql: str) -> subprocess.CompletedProcess[str]:
            return run([str(bindir / "psql"), "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-d", database, "-c", sql], env=env, log=out / "psql.log")

        psql("postgres", "CREATE DATABASE k_und TEMPLATE template0 ENCODING 'UTF8' LOCALE_PROVIDER icu ICU_LOCALE 'und' LOCALE 'C.UTF-8'")
        psql("postgres", "CREATE DATABASE k_libc TEMPLATE template0 ENCODING 'UTF8' LOCALE_PROVIDER libc LOCALE 'C.UTF-8'")
        psql("k_und", "CREATE EXTENSION pg_trgm; CREATE TABLE t01_tr(id integer PRIMARY KEY, s text COLLATE \"tr-x-icu\" NOT NULL); INSERT INTO t01_tr VALUES (8,'İSTANBUL'),(9,'istanbul')")
        uf_available = psql("k_und", "SELECT count(*) FROM pg_collation WHERE collname='pg_unicode_fast'").stdout.strip() == "1"
        if uf_available:
            psql("k_und", "CREATE TABLE t01_uf(id integer PRIMARY KEY, s text COLLATE pg_unicode_fast NOT NULL); INSERT INTO t01_uf VALUES (8,'İSTANBUL'),(9,'istanbul')")
        psql("k_libc", "CREATE EXTENSION pg_trgm; CREATE COLLATION t01_ci(provider=icu,locale='und-u-ks-level2',deterministic=false); CREATE TABLE t01_ci(id integer PRIMARY KEY,s text COLLATE t01_ci NOT NULL); INSERT INTO t01_ci VALUES (15,'ﬁle'),(16,'FILE'),(17,'file')")
        import frida

        def trace_db(database: str, workloads: list[dict[str, str]]) -> None:
            target = subprocess.Popen(["stdbuf", "-oL", str(bindir / "psql"), "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-d", database], text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
            session = None
            try:
                def execute(sql: str) -> list[str]:
                    token = "__T01_" + uuid.uuid4().hex
                    target.stdin.write(sql + ";\n")
                    target.stdin.write(f"SELECT '{token}';\n")
                    target.stdin.flush()
                    lines = []
                    while True:
                        line = target.stdout.readline()
                        if not line:
                            raise RuntimeError(f"psql ended: {target.stderr.read()}")
                        line = line.rstrip("\n")
                        if line == token:
                            return lines
                        lines.append(line)

                pid = int(execute("SELECT pg_backend_pid()")[0])
                backends[database] = pid
                execute("SELECT show_trgm('x')")
                session = frida.attach(pid)
                script = session.create_script((ROOT / "frida_agent.js").read_text(encoding="utf-8"))

                def on_message(message: dict, data: bytes | None) -> None:
                    if message.get("type") == "error":
                        errors.append(message)
                        return
                    payload = message.get("payload")
                    if isinstance(payload, dict) and payload.get("kind") == "pgkg-t01-agent-ready":
                        return
                    with trace_path.open("a", encoding="utf-8") as stream:
                        stream.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")

                script.on("message", on_message)
                script.load()

                def tagged(tag: str, sql: str) -> None:
                    script.exports_sync.settag(tag)
                    results[tag] = execute(sql)

                for spec in workloads:
                    name, table = spec["name"], spec["table"]
                    predicates = spec["predicates"]
                    tagged(f"{name}-show", f"SELECT id,s,show_trgm(s),show_trgm(lower(s)) FROM {table}")
                    for pname, predicate in predicates.items():
                        tagged(f"{name}-operator-{pname}", f"SET enable_seqscan=on; SELECT id FROM {table} WHERE {predicate}")
                    for method, opclass in (("gin", "gin_trgm_ops"), ("gist", "gist_trgm_ops")):
                        tagged(f"{name}-build-{method}", f"CREATE INDEX {table}_{method} ON {table} USING {method}(s {opclass})")
                        for pname, predicate in predicates.items():
                            tagged(f"{name}-{pname}-{method}", f"SET enable_seqscan=off; SELECT id FROM {table} WHERE {predicate}")
                        tagged(f"{name}-drop-{method}", f"DROP INDEX {table}_{method}")
                script.exports_sync.settag("done")
                script.unload()
                session.detach()
                session = None
                target.stdin.write("\\q\n")
                target.stdin.flush()
                target.stdin.close()
                target.wait(timeout=15)
                if errors:
                    raise RuntimeError(f"observer errors: {errors}")
            finally:
                if session is not None:
                    session.detach()
                if target.poll() is None:
                    target.kill()

        und_workloads = [{"name": "turkish", "table": "t01_tr", "predicates": {"ilike": "s ILIKE '%istanbul%'"}}]
        if uf_available:
            und_workloads.append({"name": "unicode-fast", "table": "t01_uf", "predicates": {"ilike": "s ILIKE '%i̇stanbul%'"}})
        trace_db("k_und", und_workloads)
        trace_db("k_libc", [{"name": "nondet", "table": "t01_ci", "predicates": {"equal": "s = 'file'", "like": "s LIKE '%file%'"}}])
        dump(out / "results.json", results)
        dump(out / "trace-summary.json", {"schema": "pgkg-t01-additional-trace-v1", "valid": not errors, "unicode_fast_available": uf_available, "backends": backends, "events": sum(1 for _ in trace_path.open(encoding="utf-8")), "errors": errors, "limits": ["Bounded symbol set; no whole-system trace", "GIN check maps are not assigned to a TID without a TID-bearing observer"]})
    except Exception as error:
        dump(out / "trace-summary.json", {"schema": "pgkg-t01-additional-trace-v1", "valid": False, "error": f"{type(error).__name__}: {error}", "errors": errors})
        raise
    finally:
        if started:
            run([str(bindir / "pg_ctl"), "-D", str(cluster), "-m", "fast", "-w", "stop"], env=env, log=setup_log, check=False)
        shutil.rmtree(cluster, ignore_errors=True)
    print(json.dumps({"valid": not errors, "unicode_fast_available": uf_available, "events": sum(1 for _ in trace_path.open(encoding="utf-8"))}, ensure_ascii=False, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
