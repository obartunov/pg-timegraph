#!/usr/bin/env python3
"""Collect preregistered PGKG-T03 GIN context trajectories."""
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
PROTOCOL = json.loads((ROOT / "protocol.json").read_text(encoding="utf-8"))
CONSISTENCY = {"gin_trgm_consistent", "gin_trgm_triconsistent", "gin_tsquery_consistent", "gin_tsquery_triconsistent", "shimBoolConsistentFn", "shimTriConsistentFn"}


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


def sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--install", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--port", type=int, default=55453)
    args = parser.parse_args()
    install = args.install.resolve()
    source = args.source.resolve()
    bindir = install / "bin"
    out = ROOT / "evidence/runs/gin-contexts"
    if out.exists():
        raise RuntimeError(f"run exists: {out}")
    out.mkdir(parents=True)
    cluster = Path(f"/tmp/tg-t03-gin-{args.port}")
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
    build = {
        "source_commit": PROTOCOL["source"]["commit"],
        "postgres_sha256": sha256(bindir / "postgres"),
        "pg_trgm_sha256": sha256(install / "lib/postgresql/pg_trgm.so"),
        "observer_sha256": sha256(ROOT / "frida_agent_t03.js"),
        "offsets_sha256": sha256(ROOT / "build/offsets.json"),
    }
    dump(out / "build.json", build)
    summary = {"valid": False, "events": 0}
    try:
        run([str(bindir / "initdb"), "-D", str(cluster), "--encoding=UTF8", "--locale=C.UTF-8", "--auth=trust", "--no-instructions"], env=env, log=setup_log)
        (cluster / "postgresql.conf").write_text((cluster / "postgresql.conf").read_text(encoding="utf-8") + f"\nlisten_addresses=''\nunix_socket_directories='/tmp'\nport={args.port}\nautovacuum=off\n", encoding="utf-8")
        run([str(bindir / "pg_ctl"), "-D", str(cluster), "-l", str(out / "postmaster.log"), "-w", "start"], env=env, log=setup_log)
        started = True

        def psql(database: str, sql: str) -> str:
            return run([str(bindir / "psql"), "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-d", database, "-c", sql], env=env, log=out / "psql.log").stdout.strip()

        psql("postgres", "CREATE DATABASE k_t03 TEMPLATE template0 ENCODING 'UTF8' LOCALE_PROVIDER icu ICU_LOCALE 'und' LOCALE 'C.UTF-8'")
        psql("k_t03", "CREATE EXTENSION pg_trgm")
        common = """
            OPERATOR 1 %(text,text), OPERATOR 3 ~~(text,text), OPERATOR 4 ~~*(text,text),
            OPERATOR 5 ~(text,text), OPERATOR 6 ~*(text,text),
            FUNCTION 1 btint4cmp(int4,int4),
            FUNCTION 2 gin_extract_value_trgm(text,internal),
            FUNCTION 3 gin_extract_query_trgm(text,internal,int2,internal,internal,internal,internal),
        """
        psql("k_t03", "CREATE OPERATOR CLASS t03_tri_only_ops FOR TYPE text USING gin AS " + common + " FUNCTION 6 (text,text) gin_trgm_triconsistent(internal,int2,text,int4,internal,internal,internal), STORAGE int4")
        psql("k_t03", "CREATE OPERATOR CLASS t03_bool_only_ops FOR TYPE text USING gin AS " + common + " FUNCTION 4 gin_trgm_consistent(internal,int2,text,int4,internal,internal,internal,internal), STORAGE int4")

        ctid_maps: dict[str, dict[str, int]] = {}
        for name in ("pending-direct", "pending-tri-only", "main-bool-only-shim", "composite"):
            spec = PROTOCOL["workloads"][name]
            table = "t03_" + name.replace("-", "_")
            index = table + "_gin"
            fastupdate = "on" if spec["fastupdate"] else "off"
            psql("k_t03", f"CREATE TABLE {table}(id integer PRIMARY KEY,s text NOT NULL) WITH (autovacuum_enabled=false)")
            for identifier in spec["main_ids"]:
                psql("k_t03", f"INSERT INTO {table} VALUES ({identifier},{sql_literal(spec['rows'][str(identifier)])})")
            psql("k_t03", f"CREATE INDEX {index} ON {table} USING gin(s {spec['opclass']}) WITH (fastupdate={fastupdate})")
            for identifier in spec["pending_ids"]:
                psql("k_t03", f"INSERT INTO {table} VALUES ({identifier},{sql_literal(spec['rows'][str(identifier)])})")
            mapping = {}
            for line in psql("k_t03", f"SELECT id,ctid FROM {table} ORDER BY id").splitlines():
                identifier, ctid = line.split("|", 1)
                mapping[ctid] = int(identifier)
            ctid_maps[name] = mapping
            spec["table"] = table
            spec["index"] = index

        lossy = PROTOCOL["workloads"]["lossy-tsvector"]
        psql("k_t03", f"CREATE TABLE t03_lossy(id integer PRIMARY KEY,s text NOT NULL) WITH (fillfactor={lossy['fillfactor']},autovacuum_enabled=false)")
        psql("k_t03", f"INSERT INTO t03_lossy SELECT i,'post' || i FROM generate_series(1,{lossy['row_count']}) AS i")
        psql("k_t03", "CREATE INDEX t03_lossy_gin ON t03_lossy USING gin (to_tsvector('simple'::regconfig,s))")
        lossy["table"] = "t03_lossy"
        lossy["index"] = "t03_lossy_gin"

        import frida
        target = subprocess.Popen(["stdbuf", "-oL", str(bindir / "psql"), "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-d", "k_t03"], text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
        session = None
        try:
            def execute(sql: str) -> list[str]:
                token = "__T03_" + uuid.uuid4().hex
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

            backend = int(execute("SELECT pg_backend_pid()")[0])
            execute("SELECT show_trgm('x')")
            session = frida.attach(backend)
            script = session.create_script((ROOT / "frida_agent_t03.js").read_text(encoding="utf-8"))

            def on_message(message: dict, data: bytes | None) -> None:
                if message.get("type") == "error":
                    observer_errors.append(message)
                    return
                payload = message.get("payload")
                if isinstance(payload, dict) and payload.get("kind") == "pgkg-t03-agent-ready":
                    return
                with trace_path.open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")

            script.on("message", on_message)
            script.load()

            def tagged(tag: str, sql: str) -> list[str]:
                script.exports_sync.settag(tag)
                return execute(sql)

            for name in ("pending-direct", "pending-tri-only", "main-bool-only-shim", "composite"):
                spec = PROTOCOL["workloads"][name]
                select = f"SELECT id FROM {spec['table']} WHERE {spec['predicate']}"
                seq_lines = tagged(name + "-seq", "SET enable_seqscan=on; SET enable_indexscan=off; SET enable_bitmapscan=off; " + select)
                plan_lines = tagged(name + "-plan", "SET enable_seqscan=off; SET enable_indexscan=on; SET enable_bitmapscan=on; SET max_parallel_workers_per_gather=0; EXPLAIN (COSTS OFF) " + select)
                gin_lines = tagged(name + "-gin", "SET enable_seqscan=off; SET enable_indexscan=on; SET enable_bitmapscan=on; SET max_parallel_workers_per_gather=0; " + select)
                results[name] = {
                    "seq": parse_ids("\n".join(seq_lines)), "gin": parse_ids("\n".join(gin_lines)),
                    "plan": "\n".join(plan_lines), "plan_uses_required_index": spec["index"] in "\n".join(plan_lines),
                    "ctid_to_id": ctid_maps[name], "predicate": spec["predicate"],
                }

            name = "lossy-tsvector"
            spec = PROTOCOL["workloads"][name]
            select = f"SELECT count(*) FROM {spec['table']} WHERE to_tsvector('simple'::regconfig,s) @@ {spec['query']}"
            seq_lines = tagged(name + "-seq", "SET work_mem='64kB'; SET enable_seqscan=on; SET enable_indexscan=off; SET enable_bitmapscan=off; " + select)
            plan_lines = tagged(name + "-plan", "SET work_mem='64kB'; SET enable_seqscan=off; SET enable_indexscan=on; SET enable_bitmapscan=on; SET max_parallel_workers_per_gather=0; EXPLAIN (COSTS OFF) " + select)
            gin_lines = tagged(name + "-gin", "SET work_mem='64kB'; SET enable_seqscan=off; SET enable_indexscan=on; SET enable_bitmapscan=on; SET max_parallel_workers_per_gather=0; " + select)
            results[name] = {
                "seq_count": int(seq_lines[-1]), "gin_count": int(gin_lines[-1]),
                "plan": "\n".join(plan_lines), "plan_uses_required_index": spec["index"] in "\n".join(plan_lines),
                "work_mem_kb": 64, "row_count": spec["row_count"],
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
        dump(out / "results.json", results)
        dump(out / "backend.json", {"pid": backend})

        rows = [json.loads(line) for line in trace_path.read_text(encoding="utf-8").splitlines()]
        addresses = sorted({row["data"]["caller"]["module_relative"] for row in rows if row.get("data", {}).get("caller", {}).get("module") == "postgres"})
        resolved = {}
        for address in addresses:
            completed = subprocess.check_output(["addr2line", "-e", str(bindir / "postgres"), "-f", "-C", address], text=True).splitlines()
            resolved[address] = {"resolved_function": completed[0], "source_location": completed[1]}
        ginget = (source / "src/backend/access/gin/ginget.c").read_text(encoding="utf-8").splitlines()
        candidate_lines = [index + 1 for index, line in enumerate(ginget) if "res = key->triConsistentFn(key);" in line]
        if candidate_lines != [1201, 1249]:
            raise RuntimeError(f"unexpected keyGetItem call sites: {candidate_lines}")
        phases_by_line = {candidate_lines[0]: "candidate_lossy_precheck", candidate_lines[1]: "candidate_exact_or_page"}
        phase_by_call: dict[tuple[str, int], str] = {}
        for row in rows:
            data = row.get("data", {})
            caller = data.get("caller")
            if caller and caller.get("module_relative") in resolved:
                caller.update(resolved[caller["module_relative"]])
            if row.get("name") in CONSISTENCY and row.get("phase") == "enter" and data.get("phase") == "candidate_keyGetItem":
                location = caller.get("source_location", "") if caller else ""
                line_number = int(location.rsplit(":", 1)[1])
                if line_number not in phases_by_line:
                    raise RuntimeError(f"unregistered keyGetItem call site: {location}")
                phase = phases_by_line[line_number]
                data["phase"] = phase
                phase_by_call[(row["name"], data["call_id"])] = phase
        for row in rows:
            data = row.get("data", {})
            key = (row.get("name"), data.get("call_id"))
            if row.get("phase") == "leave" and key in phase_by_call:
                data["phase"] = phase_by_call[key]
        with enriched_path.open("w", encoding="utf-8") as stream:
            for row in rows:
                stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")

        sql_valid = True
        for name, spec in PROTOCOL["workloads"].items():
            if name == "lossy-tsvector":
                sql_valid &= results[name]["seq_count"] == spec["expected_seq_count"] and results[name]["gin_count"] == spec["expected_gin_count"] and results[name]["plan_uses_required_index"]
            else:
                sql_valid &= results[name]["seq"] == spec["expected_seq"] and results[name]["gin"] == spec["expected_gin"] and results[name]["plan_uses_required_index"]
        summary = {
            "schema": "pgkg-t03-run-v1", "valid": bool(sql_valid and not observer_errors),
            "sql_valid": bool(sql_valid), "build": build, "backend": backend, "events": len(rows),
            "resolved_callsites": resolved, "candidate_callsite_lines": phases_by_line,
            "observer_errors": observer_errors,
            "limits": ["Bounded symbols and one backend; no whole-system trace.", "Lossy activation is tsvector prefix-specific.", "Source-selected contexts; not blind Discovery."]
        }
        dump(out / "run.json", summary)
    except Exception as error:
        dump(out / "run.json", {"schema": "pgkg-t03-run-v1", "valid": False, "error": f"{type(error).__name__}: {error}", "observer_errors": observer_errors, "build": build})
        raise
    finally:
        if started:
            run([str(bindir / "pg_ctl"), "-D", str(cluster), "-m", "fast", "-w", "stop"], env=env, log=setup_log, check=False)
        shutil.rmtree(cluster, ignore_errors=True)
    print(json.dumps({"valid": summary["valid"], "events": summary["events"], "results": results}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if summary["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
