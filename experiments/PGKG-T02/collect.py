#!/usr/bin/env python3
"""Collect lossless, context-bearing GIN trajectories for PGKG-T02."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import uuid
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


def run(argv: list[str], *, env: dict[str, str], log: Path, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(argv, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    with log.open("a", encoding="utf-8") as stream:
        stream.write("$ " + " ".join(argv) + "\n" + result.stdout + result.stderr + "\n")
    if check and result.returncode:
        raise RuntimeError(f"command failed ({result.returncode}): {argv}; see {log}")
    return result


def parse_ids(output: str) -> list[int]:
    return sorted(int(line) for line in output.splitlines() if line.strip())


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--install", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--port", type=int, default=55442)
    args = parser.parse_args()
    install = args.install.resolve()
    source = args.source.resolve()
    bindir = install / "bin"
    out = ROOT / "evidence/runs/base-gin-context"
    if out.exists():
        raise RuntimeError(f"run exists: {out}")
    out.mkdir(parents=True)
    cluster = Path(f"/tmp/tg-t02-gin-{args.port}")
    if cluster.exists():
        raise RuntimeError(f"cluster exists: {cluster}")
    env = os.environ.copy()
    env.update({"LC_ALL": "C.UTF-8", "PGHOST": "/tmp", "PGPORT": str(args.port), "PGUSER": "kimi"})
    setup_log = out / "setup.log"
    trace_path = out / "trace.jsonl"
    enriched_path = out / "trace.enriched.jsonl"
    started = False
    observer_errors: list[dict] = []
    results: dict[str, dict] = {}
    backends: dict[str, int] = {}
    build = {
        "source_commit": "58aecdd064c5f156e04e96c3fa4074f4ae3e19ca",
        "postgres_sha256": sha256(bindir / "postgres"),
        "pg_trgm_sha256": sha256(install / "lib/postgresql/pg_trgm.so"),
        "observer_sha256": sha256(ROOT / "frida_agent_t02.js"),
        "offsets_sha256": sha256(ROOT / "build/offsets.json"),
    }
    dump(out / "build.json", build)
    try:
        run([str(bindir / "initdb"), "-D", str(cluster), "--encoding=UTF8", "--locale=C.UTF-8", "--auth=trust", "--no-instructions"], env=env, log=setup_log)
        (cluster / "postgresql.conf").write_text((cluster / "postgresql.conf").read_text(encoding="utf-8") + f"\nlisten_addresses=''\nunix_socket_directories='/tmp'\nport={args.port}\n", encoding="utf-8")
        run([str(bindir / "pg_ctl"), "-D", str(cluster), "-l", str(out / "postmaster.log"), "-w", "start"], env=env, log=setup_log)
        started = True

        def psql(database: str, sql: str) -> str:
            return run([str(bindir / "psql"), "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-d", database, "-c", sql], env=env, log=out / "psql.log").stdout.strip()

        psql("postgres", "CREATE DATABASE k_und TEMPLATE template0 ENCODING 'UTF8' LOCALE_PROVIDER icu ICU_LOCALE 'und' LOCALE 'C.UTF-8'")
        psql("postgres", "CREATE DATABASE k_libc TEMPLATE template0 ENCODING 'UTF8' LOCALE_PROVIDER libc LOCALE 'C.UTF-8'")
        psql("k_und", "CREATE EXTENSION pg_trgm; CREATE TABLE t02_sigma(id integer PRIMARY KEY,s text NOT NULL); INSERT INTO t02_sigma VALUES (0,'ΟΔΟΣ'),(1,'ΟΔΟΣΑ'); CREATE TABLE t02_tr(id integer PRIMARY KEY,s text COLLATE \"tr-x-icu\" NOT NULL); INSERT INTO t02_tr VALUES (8,'İSTANBUL'),(9,'istanbul'); CREATE INDEX t02_sigma_gin ON t02_sigma USING gin(s gin_trgm_ops); CREATE INDEX t02_tr_gin ON t02_tr USING gin(s gin_trgm_ops)")
        psql("k_libc", "CREATE EXTENSION pg_trgm; CREATE COLLATION t02_ci(provider=icu,locale='und-u-ks-level2',deterministic=false); CREATE TABLE t02_ci(id integer PRIMARY KEY,s text COLLATE t02_ci NOT NULL); INSERT INTO t02_ci VALUES (15,'ﬁle'),(16,'FILE'),(17,'file'); CREATE INDEX t02_ci_gin ON t02_ci USING gin(s gin_trgm_ops)")

        workloads = {
            "sigma-like": {"database": "k_und", "table": "t02_sigma", "index": "t02_sigma_gin", "predicate": "s LIKE '%ΟΔΟΣ%'", "expected_seq": [0, 1], "expected_gin": [0], "lost_id": 1},
            "sigma-regex": {"database": "k_und", "table": "t02_sigma", "index": "t02_sigma_gin", "predicate": "s ~ 'ΟΔΟΣ'", "expected_seq": [0, 1], "expected_gin": [1], "lost_id": 0},
            "turkish-ilike": {"database": "k_und", "table": "t02_tr", "index": "t02_tr_gin", "predicate": "s ILIKE '%istanbul%'", "expected_seq": [8, 9], "expected_gin": [9], "lost_id": 8},
            "nondet-equality": {"database": "k_libc", "table": "t02_ci", "index": "t02_ci_gin", "predicate": "s = 'file'", "expected_seq": [15, 16, 17], "expected_gin": [16, 17], "lost_id": 15},
            "nondet-like": {"database": "k_libc", "table": "t02_ci", "index": "t02_ci_gin", "predicate": "s LIKE '%file%'", "expected_seq": [15, 16, 17], "expected_gin": [16, 17], "lost_id": 15},
        }
        for spec in workloads.values():
            mapping = {}
            for line in psql(spec["database"], f"SELECT id,ctid FROM {spec['table']} ORDER BY id").splitlines():
                identifier, ctid = line.split("|", 1)
                mapping[ctid] = int(identifier)
            spec["ctid_to_id"] = mapping

        import frida

        def trace_db(database: str, names: list[str]) -> None:
            target = subprocess.Popen(["stdbuf", "-oL", str(bindir / "psql"), "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-d", database], text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
            session = None
            try:
                def execute(sql: str) -> list[str]:
                    token = "__T02_" + uuid.uuid4().hex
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
                script = session.create_script((ROOT / "frida_agent_t02.js").read_text(encoding="utf-8"))

                def on_message(message: dict, data: bytes | None) -> None:
                    if message.get("type") == "error":
                        observer_errors.append(message)
                        return
                    payload = message.get("payload")
                    if isinstance(payload, dict) and payload.get("kind") == "pgkg-t02-agent-ready":
                        return
                    with trace_path.open("a", encoding="utf-8") as stream:
                        stream.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")

                script.on("message", on_message)
                script.load()

                def tagged(tag: str, sql: str) -> list[str]:
                    script.exports_sync.settag(tag)
                    return execute(sql)

                for name in names:
                    spec = workloads[name]
                    select = f"SELECT id FROM {spec['table']} WHERE {spec['predicate']}"
                    seq_lines = tagged(name + "-seq", "SET enable_seqscan=on; SET enable_indexscan=off; SET enable_bitmapscan=off; " + select)
                    plan_lines = tagged(name + "-plan", "SET enable_seqscan=off; SET enable_indexscan=on; SET enable_bitmapscan=on; EXPLAIN (COSTS OFF) " + select)
                    gin_lines = tagged(name + "-gin", "SET enable_seqscan=off; SET enable_indexscan=on; SET enable_bitmapscan=on; " + select)
                    results[name] = {
                        "seq": parse_ids("\n".join(seq_lines)),
                        "gin": parse_ids("\n".join(gin_lines)),
                        "plan": "\n".join(plan_lines),
                        "plan_uses_required_index": spec["index"] in "\n".join(plan_lines),
                        "lost_id": spec["lost_id"],
                        "ctid_to_id": spec["ctid_to_id"],
                        "predicate": spec["predicate"],
                    }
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
            finally:
                if session is not None:
                    session.detach()
                if target.poll() is None:
                    target.kill()

        trace_db("k_und", ["sigma-like", "sigma-regex", "turkish-ilike"])
        trace_db("k_libc", ["nondet-equality", "nondet-like"])
        dump(out / "results.json", results)

        # Resolve module-relative return addresses to exact source lines, then
        # distinguish the two keyGetItem triConsistent call sites.
        rows = [json.loads(line) for line in trace_path.read_text(encoding="utf-8").splitlines()]
        addresses = sorted({row["data"]["caller"]["module_relative"] for row in rows if row.get("name") == "gin_trgm_triconsistent" and row.get("phase") == "enter" and row["data"].get("caller", {}).get("module") == "postgres"})
        resolved = {}
        for address in addresses:
            completed = subprocess.check_output(["addr2line", "-e", str(bindir / "postgres"), "-f", "-C", address], text=True).splitlines()
            resolved[address] = {"resolved_function": completed[0], "source_location": completed[1]}
        ginget = (source / "src/backend/access/gin/ginget.c").read_text(encoding="utf-8").splitlines()
        candidate_lines = [index + 1 for index, line in enumerate(ginget) if "res = key->triConsistentFn(key);" in line]
        if len(candidate_lines) != 2:
            raise RuntimeError(f"expected two keyGetItem triConsistent call sites, got {candidate_lines}")
        phases_by_line = {candidate_lines[0]: "candidate_lossy_precheck", candidate_lines[1]: "candidate_exact_or_page"}
        phase_by_call: dict[int, str] = {}
        for row in rows:
            data = row.get("data", {})
            caller = data.get("caller")
            if caller and caller.get("module_relative") in resolved:
                caller.update(resolved[caller["module_relative"]])
            if row.get("name") == "gin_trgm_triconsistent" and row.get("phase") == "enter" and data.get("phase") == "candidate_keyGetItem":
                location = caller.get("source_location", "")
                line_number = int(location.rsplit(":", 1)[1])
                if line_number not in phases_by_line:
                    raise RuntimeError(f"unregistered keyGetItem call site: {location}")
                phase_by_call[data["call_id"]] = phases_by_line[line_number]
                data["phase"] = phase_by_call[data["call_id"]]
        for row in rows:
            data = row.get("data", {})
            if row.get("name") == "gin_trgm_triconsistent" and row.get("phase") == "leave" and data.get("call_id") in phase_by_call:
                data["phase"] = phase_by_call[data["call_id"]]
        with enriched_path.open("w", encoding="utf-8") as stream:
            for row in rows:
                stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")

        sql_valid = all(item["seq"] == workloads[name]["expected_seq"] and item["gin"] == workloads[name]["expected_gin"] and item["plan_uses_required_index"] for name, item in results.items())
        summary = {
            "schema": "pgkg-t02-run-v1",
            "valid": sql_valid and not observer_errors,
            "sql_valid": sql_valid,
            "build": build,
            "backends": backends,
            "events": len(rows),
            "resolved_callsites": resolved,
            "candidate_callsite_lines": phases_by_line,
            "observer_errors": observer_errors,
            "limits": [
                "Bounded symbols and one backend per database; no whole-system trace.",
                "Fresh non-lossy main-index scans only; pending-list and lossy scans are separate contexts.",
                "External review supplied the semantic hypothesis; this is targeted repair, not blind Discovery."
            ]
        }
        dump(out / "run.json", summary)
    except Exception as error:
        dump(out / "run.json", {"schema": "pgkg-t02-run-v1", "valid": False, "error": f"{type(error).__name__}: {error}", "observer_errors": observer_errors, "build": build})
        raise
    finally:
        if started:
            run([str(bindir / "pg_ctl"), "-D", str(cluster), "-m", "fast", "-w", "stop"], env=env, log=setup_log, check=False)
        shutil.rmtree(cluster, ignore_errors=True)
    print(json.dumps({"valid": summary["valid"], "events": summary["events"], "results": {name: {"seq": item["seq"], "gin": item["gin"]} for name, item in results.items()}, "resolved_callsites": summary["resolved_callsites"]}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if summary["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
