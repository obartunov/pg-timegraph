#!/usr/bin/env python3
"""Observe paired operator/index trajectories for the two-row sigma workload."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from collect import dump, run, sha256  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--install", type=Path, required=True)
    parser.add_argument("--port", type=int, default=55436)
    args = parser.parse_args()
    install = args.install.resolve()
    bindir = install / "bin"
    out = ROOT / "evidence/traces/base-sigma"
    if out.exists():
        raise RuntimeError(f"trace directory exists: {out}")
    out.mkdir(parents=True)
    cluster = Path(f"/tmp/tg-t01-trace-{args.port}")
    if cluster.exists():
        raise RuntimeError(f"cluster exists: {cluster}")
    env = os.environ.copy()
    env.update({"LC_ALL": "C.UTF-8", "PGHOST": "/tmp", "PGPORT": str(args.port), "PGUSER": "kimi"})
    setup_log = out / "setup.log"
    started = False
    session = None
    target = None
    observer_errors = []
    results = {}
    build = {
        "postgres_sha256": sha256(bindir / "postgres"),
        "pg_trgm_sha256": sha256(install / "lib/postgresql/pg_trgm.so"),
        "observer": "Frida plus TRGM_REGEXP_DEBUG extension; base server unchanged",
        "original_pg_trgm_sha256": "791fef221410c1c44d1ff2c1e4eddd9cd5b48577ff90383cba628d1661f94b18",
    }
    dump(out / "observer-build.json", build)
    trace_path = out / "trace.jsonl"
    try:
        run([str(bindir / "initdb"), "-D", str(cluster), "--encoding=UTF8", "--locale=C.UTF-8", "--auth=trust", "--no-instructions"], env=env, log=setup_log)
        (cluster / "postgresql.conf").write_text((cluster / "postgresql.conf").read_text(encoding="utf-8") + f"\nlisten_addresses=''\nunix_socket_directories='/tmp'\nport={args.port}\n", encoding="utf-8")
        run([str(bindir / "pg_ctl"), "-D", str(cluster), "-l", str(out / "postmaster.log"), "-w", "start"], env=env, log=setup_log)
        started = True

        def psql(database: str, sql: str) -> subprocess.CompletedProcess[str]:
            return run([str(bindir / "psql"), "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-d", database, "-c", sql], env=env, log=out / "psql.log")

        psql("postgres", "CREATE DATABASE k_und TEMPLATE template0 ENCODING 'UTF8' LOCALE_PROVIDER icu ICU_LOCALE 'und' LOCALE 'C.UTF-8'")
        psql("k_und", "CREATE EXTENSION pg_trgm; CREATE TABLE t01_sigma(id integer PRIMARY KEY, s text NOT NULL); INSERT INTO t01_sigma VALUES (0,'ΟΔΟΣ'),(1,'ΟΔΟΣΑ')")
        target = subprocess.Popen(
            ["stdbuf", "-oL", str(bindir / "psql"), "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-d", "k_und"],
            text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
        )

        def execute(sql: str) -> list[str]:
            token = "__T01_" + uuid.uuid4().hex
            target.stdin.write(sql + ";\n")
            target.stdin.write(f"SELECT '{token}';\n")
            target.stdin.flush()
            lines = []
            while True:
                line = target.stdout.readline()
                if not line:
                    raise RuntimeError(f"target psql ended; stderr={target.stderr.read()}")
                line = line.rstrip("\n")
                if line == token:
                    return lines
                lines.append(line)

        backend_pid = int(execute("SELECT pg_backend_pid()")[0])
        execute("SELECT show_trgm('x')")  # load pg_trgm.so before symbol lookup
        import frida
        session = frida.attach(backend_pid)
        script = session.create_script((ROOT / "frida_agent.js").read_text(encoding="utf-8"))

        def on_message(message: dict, data: bytes | None) -> None:
            if message.get("type") == "error":
                observer_errors.append(message)
                return
            payload = message.get("payload")
            if isinstance(payload, dict) and payload.get("kind") == "pgkg-t01-agent-ready":
                return
            with trace_path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")

        script.on("message", on_message)
        script.load()
        if observer_errors:
            raise RuntimeError(f"observer script error: {observer_errors}")

        def tagged(tag: str, sql: str, *, graphs: bool = False) -> list[str]:
            script.exports_sync.settag(tag)
            for name in ("source.gv", "transformed.gv", "packed.gv"):
                Path("/tmp", name).unlink(missing_ok=True)
            lines = execute(sql)
            results[tag] = lines
            if graphs:
                for name in ("source.gv", "transformed.gv", "packed.gv"):
                    source = Path("/tmp", name)
                    if not source.is_file():
                        raise RuntimeError(f"missing regex graph artifact {source} after {tag}")
                    shutil.copyfile(source, out / f"{tag}-{name}")
            return lines

        tagged("operator-like", "SET enable_seqscan=on; SELECT id FROM t01_sigma WHERE s LIKE '%ΟΔΟΣ%'")
        tagged("operator-regex", "SET enable_seqscan=on; SELECT id FROM t01_sigma WHERE s ~ 'ΟΔΟΣ'")
        tagged("show-trgm", "SELECT id, show_trgm(s), show_trgm(lower(s)) FROM t01_sigma")
        tagged("build-gin", "CREATE INDEX t01_sigma_gin ON t01_sigma USING gin (s gin_trgm_ops)")
        tagged("like-gin", "SET enable_seqscan=off; SELECT id FROM t01_sigma WHERE s LIKE '%ΟΔΟΣ%'")
        tagged("regex-gin", "SET enable_seqscan=off; SELECT id FROM t01_sigma WHERE s ~ 'ΟΔΟΣ'", graphs=True)
        tagged("drop-gin", "DROP INDEX t01_sigma_gin")
        tagged("build-gist", "CREATE INDEX t01_sigma_gist ON t01_sigma USING gist (s gist_trgm_ops)")
        tagged("like-gist", "SET enable_seqscan=off; SELECT id FROM t01_sigma WHERE s LIKE '%ΟΔΟΣ%'")
        tagged("regex-gist", "SET enable_seqscan=off; SELECT id FROM t01_sigma WHERE s ~ 'ΟΔΟΣ'", graphs=True)
        script.exports_sync.settag("done")
        script.unload()
        session.detach()
        session = None
        target.stdin.write("\\q\n")
        target.stdin.flush()
        target.stdin.close()
        target.wait(timeout=15)
        if observer_errors:
            raise RuntimeError(f"observer errors: {observer_errors}")
        summary = {
            "schema": "pgkg-t01-trace-v1", "valid": True, "backend_pid": backend_pid,
            "build": build, "results": results, "events": sum(1 for _ in trace_path.open(encoding="utf-8")),
            "limits": [
                "Observer extension differs from base only by TRGM_REGEXP_DEBUG instrumentation; exact SHA is recorded.",
                "Function events are bounded to registered symbols and one backend.",
                "A GIN consistent call is not attributed to a TID unless the runtime exposes that association.",
                "Static graph interpretation is distinguished from observed function transitions."
            ],
        }
        dump(out / "trace-summary.json", summary)
        dump(out / "results.json", results)
    except Exception as error:
        dump(out / "trace-summary.json", {"schema": "pgkg-t01-trace-v1", "valid": False, "error": f"{type(error).__name__}: {error}", "observer_errors": observer_errors, "build": build})
        raise
    finally:
        if session is not None:
            session.detach()
        if target is not None and target.poll() is None:
            target.kill()
        if started:
            run([str(bindir / "pg_ctl"), "-D", str(cluster), "-m", "fast", "-w", "stop"], env=env, log=setup_log, check=False)
        shutil.rmtree(cluster, ignore_errors=True)
    print(json.dumps({"valid": True, "results": results, "events": sum(1 for _ in trace_path.open(encoding="utf-8"))}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
