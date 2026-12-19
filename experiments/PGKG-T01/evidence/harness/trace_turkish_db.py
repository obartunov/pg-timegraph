#!/usr/bin/env python3
"""Trace case-sensitive regex acceptance versus pg_trgm on glibc tr_TR.UTF-8."""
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
    parser.add_argument("--port", type=int, default=55438)
    parser.add_argument("--locpath", type=Path, default=Path("/tmp/tg-locales"))
    args = parser.parse_args()
    install = args.install.resolve()
    bindir = install / "bin"
    out = ROOT / "evidence/traces/turkish-db"
    if out.exists():
        raise RuntimeError(f"trace directory exists: {out}")
    out.mkdir(parents=True)
    cluster = Path(f"/tmp/tg-t01-turkish-db-{args.port}")
    env = os.environ.copy()
    env.update({"LC_ALL": "C.UTF-8", "LOCPATH": str(args.locpath), "PGHOST": "/tmp", "PGPORT": str(args.port), "PGUSER": "kimi"})
    setup_log = out / "setup.log"
    started = False
    target = None
    session = None
    errors = []
    results = {}
    trace_path = out / "trace.jsonl"
    build = {"postgres_sha256": sha256(bindir / "postgres"), "pg_trgm_sha256": sha256(install / "lib/postgresql/pg_trgm.so"), "locpath": str(args.locpath)}
    dump(out / "observer-build.json", build)
    try:
        run([str(bindir / "initdb"), "-D", str(cluster), "--encoding=UTF8", "--locale=C.UTF-8", "--auth=trust", "--no-instructions"], env=env, log=setup_log)
        (cluster / "postgresql.conf").write_text((cluster / "postgresql.conf").read_text(encoding="utf-8") + f"\nlisten_addresses=''\nunix_socket_directories='/tmp'\nport={args.port}\n", encoding="utf-8")
        run([str(bindir / "pg_ctl"), "-D", str(cluster), "-l", str(out / "postmaster.log"), "-w", "start"], env=env, log=setup_log)
        started = True

        def psql(database: str, sql: str) -> subprocess.CompletedProcess[str]:
            return run([str(bindir / "psql"), "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-d", database, "-c", sql], env=env, log=out / "psql.log")

        psql("postgres", "CREATE DATABASE k_tr TEMPLATE template0 ENCODING 'UTF8' LOCALE_PROVIDER libc LOCALE 'tr_TR.UTF-8'")
        psql("k_tr", "CREATE EXTENSION pg_trgm; CREATE TABLE t01_turkish(id integer PRIMARY KEY,s text NOT NULL); INSERT INTO t01_turkish VALUES(11,'ISTANBUL')")
        target = subprocess.Popen(["stdbuf", "-oL", str(bindir / "psql"), "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-d", "k_tr"], text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)

        def execute(sql: str) -> list[str]:
            token = "__T01_" + uuid.uuid4().hex
            target.stdin.write(sql + ";\n")
            target.stdin.write(f"SELECT '{token}';\n")
            target.stdin.flush()
            lines = []
            while True:
                line = target.stdout.readline()
                if not line:
                    raise RuntimeError(target.stderr.read())
                line = line.rstrip("\n")
                if line == token:
                    return lines
                lines.append(line)

        pid = int(execute("SELECT pg_backend_pid()")[0])
        execute("SELECT show_trgm('x')")
        import frida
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

        def tagged(tag: str, sql: str, graphs: bool = False) -> None:
            script.exports_sync.settag(tag)
            for name in ("source.gv", "transformed.gv", "packed.gv"):
                Path("/tmp", name).unlink(missing_ok=True)
            results[tag] = execute(sql)
            if graphs:
                for name in ("source.gv", "transformed.gv", "packed.gv"):
                    source = Path("/tmp", name)
                    if not source.is_file():
                        raise RuntimeError(f"missing {source}")
                    shutil.copyfile(source, out / f"{tag}-{name}")

        tagged("operator-regex", "SET enable_seqscan=on; SELECT id FROM t01_turkish WHERE s ~ 'ISTANBUL'")
        tagged("show-trgm", "SELECT id,s,lower(s),show_trgm(s),show_trgm(lower(s)) FROM t01_turkish")
        tagged("build-gin", "CREATE INDEX t01_turkish_gin ON t01_turkish USING gin(s gin_trgm_ops)")
        tagged("regex-gin", "SET enable_seqscan=off; SELECT id FROM t01_turkish WHERE s ~ 'ISTANBUL'", graphs=True)
        tagged("drop-gin", "DROP INDEX t01_turkish_gin")
        tagged("build-gist", "CREATE INDEX t01_turkish_gist ON t01_turkish USING gist(s gist_trgm_ops)")
        tagged("regex-gist", "SET enable_seqscan=off; SELECT id FROM t01_turkish WHERE s ~ 'ISTANBUL'", graphs=True)
        script.exports_sync.settag("done")
        script.unload()
        session.detach()
        session = None
        target.stdin.write("\\q\n")
        target.stdin.flush()
        target.stdin.close()
        target.wait(timeout=15)
        if errors:
            raise RuntimeError(str(errors))
        dump(out / "results.json", results)
        dump(out / "trace-summary.json", {"schema": "pgkg-t01-turkish-db-trace-v1", "valid": True, "backend_pid": pid, "events": sum(1 for _ in trace_path.open(encoding="utf-8")), "build": build})
    except Exception as error:
        dump(out / "trace-summary.json", {"schema": "pgkg-t01-turkish-db-trace-v1", "valid": False, "error": f"{type(error).__name__}: {error}", "errors": errors})
        raise
    finally:
        if session is not None:
            session.detach()
        if target is not None and target.poll() is None:
            target.kill()
        if started:
            run([str(bindir / "pg_ctl"), "-D", str(cluster), "-m", "fast", "-w", "stop"], env=env, log=setup_log, check=False)
        shutil.rmtree(cluster, ignore_errors=True)
    print(json.dumps({"valid": True, "results": results}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
