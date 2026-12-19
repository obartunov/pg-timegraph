#!/usr/bin/env python3
"""Collect TRGM-FILTER-01 on baseline-built indexes without REINDEX."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parents[1]
PROTOCOL = json.loads((ROOT / "protocol.json").read_text(encoding="utf-8"))
sys.path.insert(0, str(PROJECT))
from timegraph.core import TimeGraph  # noqa: E402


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


def parse_ids(lines: list[str]) -> list[int]:
    return sorted(int(line) for line in lines if line.strip())


def sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def walk_plan(node: dict):
    yield node
    for child in node.get("Plans", []):
        yield from walk_plan(child)


def plan_projection(raw: str, required_index: str) -> dict:
    document = json.loads(raw)[0]
    root = document["Plan"]
    nodes = list(walk_plan(root))
    names = [node["Index Name"] for node in nodes if "Index Name" in node]
    return {
        "raw_json": raw,
        "document": document,
        "index_names": names,
        "plan_uses_required_index": required_index in names,
        "startup_cost": root.get("Startup Cost"),
        "total_cost": root.get("Total Cost"),
        "shared_hit_blocks": root.get("Shared Hit Blocks"),
        "shared_read_blocks": root.get("Shared Read Blocks"),
        "execution_time_ms": document.get("Execution Time"),
        "planning_time_ms": document.get("Planning Time"),
        "rows_removed_by_index_recheck": sum(node.get("Rows Removed by Index Recheck", 0) for node in nodes),
        "bitmap_or_present": any(node.get("Node Type") == "BitmapOr" for node in nodes),
    }


class ObservedSession:
    def __init__(self, bindir: Path, database: str, stage: str, env: dict[str, str], out: Path, observer_errors: list[dict]):
        self.bindir = bindir
        self.database = database
        self.stage = stage
        self.out = out
        self.observer_errors = observer_errors
        self.trace_path = out / "trace.jsonl"
        self.target = subprocess.Popen(
            ["stdbuf", "-oL", str(bindir / "psql"), "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-d", database],
            text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
        )
        self.session = None
        self.script = None

    def execute(self, sql: str) -> list[str]:
        token = "__FILTER_" + uuid.uuid4().hex
        self.target.stdin.write(sql + ";\n")
        self.target.stdin.write(f"SELECT '{token}';\n")
        self.target.stdin.flush()
        lines = []
        while True:
            line = self.target.stdout.readline()
            if not line:
                raise RuntimeError(f"psql ended: {self.target.stderr.read()}")
            line = line.rstrip("\n")
            if line == token:
                return lines
            lines.append(line)

    def start(self, mode: str, observe: bool = True) -> None:
        self.backend = int(self.execute("SELECT pg_backend_pid()")[0])
        self.execute("SELECT show_trgm('x')")
        if mode != "baseline":
            self.execute(f"SET pg_trgm.experimental_filter_mode='{mode}'")
            actual = self.execute("SHOW pg_trgm.experimental_filter_mode")[0]
            if actual != mode:
                raise RuntimeError(f"filter mode mismatch: {actual} != {mode}")
        if not observe:
            return
        import frida
        self.session = frida.attach(self.backend)
        self.script = self.session.create_script((ROOT / "frida_agent_filter.js").read_text(encoding="utf-8"))

        def on_message(message: dict, data: bytes | None) -> None:
            if message.get("type") == "error":
                self.observer_errors.append(message)
                return
            payload = message.get("payload")
            if isinstance(payload, dict) and payload.get("kind") == "trgm-filter-01-agent-ready":
                return
            if isinstance(payload, dict):
                payload["stage"] = self.stage
                payload["database"] = self.database
            with self.trace_path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")

        self.script.on("message", on_message)
        self.script.load()

    def tagged(self, tag: str, sql: str) -> list[str]:
        if self.script is not None:
            self.script.exports_sync.settag(tag)
        return self.execute(sql)

    def close(self) -> None:
        if self.script is not None:
            self.script.exports_sync.settag("done")
            self.script.unload()
            self.script = None
        if self.session is not None:
            self.session.detach()
            self.session = None
        if self.target.poll() is None:
            self.target.stdin.write("\\q\n")
            self.target.stdin.flush()
            self.target.stdin.close()
            self.target.wait(timeout=15)
        if self.target.returncode:
            raise RuntimeError(f"observed psql failed: {self.target.stderr.read()}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline-install", type=Path, required=True)
    parser.add_argument("--patched-install", type=Path, required=True)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--port", type=int, default=55461)
    args = parser.parse_args()
    baseline = args.baseline_install.resolve()
    patched = args.patched_install.resolve()
    prereg = json.loads((ROOT / "preregistration.json").read_text(encoding="utf-8"))
    if prereg["runtime_observations_recorded"] != 0:
        raise RuntimeError("preregistration does not certify zero runtime observations")
    if TimeGraph(args.database).store.verify()["head"] != prereg["head"]:
        raise RuntimeError("graph changed after preregistration")
    for key, path in (("protocol_sha256", ROOT / "protocol.json"), ("patch_sha256", ROOT / "trgm-filter-01.patch")):
        if sha256(path) != prereg[key]:
            raise RuntimeError(f"preregistered artifact changed: {path}")
    observer_revision = json.loads((ROOT / "observer-revision-v2.json").read_text(encoding="utf-8"))
    if observer_revision["old_observer_sha256"] != prereg["observer_sha256"] or observer_revision["new_observer_sha256"] != sha256(ROOT / "frida_agent_filter.js") or observer_revision["predictions_changed"]:
        raise RuntimeError("observer revision does not preserve the preregistered boundary")
    out = ROOT / "evidence/runs/old-index"
    if out.exists():
        raise RuntimeError(f"run exists: {out}")
    out.mkdir(parents=True)
    cluster = Path(f"/tmp/tg-filter-old-{args.port}")
    if cluster.exists():
        raise RuntimeError(f"cluster exists: {cluster}")
    env = os.environ.copy()
    env.update({"LC_ALL": "C.UTF-8", "PGHOST": "/tmp", "PGPORT": str(args.port), "PGUSER": "kimi"})
    setup_log = out / "setup.log"
    psql_log = out / "psql.log"
    observer_errors: list[dict] = []
    shutdowns: list[dict] = []
    results: dict[str, dict] = {}
    started_bindir: Path | None = None
    summary = {"schema": "trgm-filter-01-run-v1", "valid": False, "events": 0}

    build = {
        "source_commit": PROTOCOL["source"]["commit"],
        "baseline_postgres_sha256": sha256(baseline / "bin/postgres"),
        "patched_postgres_sha256": sha256(patched / "bin/postgres"),
        "baseline_pg_trgm_sha256": sha256(baseline / "lib/postgresql/pg_trgm.so"),
        "patched_pg_trgm_sha256": sha256(patched / "lib/postgresql/pg_trgm.so"),
        "observer_sha256": sha256(ROOT / "frida_agent_filter.js"),
    }
    dump(out / "build.json", build)
    expected_build = prereg["build"]
    if build["baseline_postgres_sha256"] != expected_build["baseline_postgres_sha256"] or build["patched_postgres_sha256"] != expected_build["patched_postgres_sha256"] or build["baseline_pg_trgm_sha256"] != expected_build["baseline_pg_trgm_sha256"] or build["patched_pg_trgm_sha256"] != expected_build["patched_pg_trgm_sha256"]:
        raise RuntimeError("runtime binaries differ from preregistration")

    table_specs = {
        "main": {"database": "k_und", "rows": PROTOCOL["rows"]},
        "turkish": {"database": "k_und", "rows": PROTOCOL["additional_covered_cases"]["turkish-ilike"]["rows"]},
        "ci": {"database": "k_libc", "rows": PROTOCOL["additional_covered_cases"]["nondet-equality"]["rows"]},
    }
    workloads = {
        "ascii-like": {"group": "main", **{k: v for k, v in PROTOCOL["queries"]["ascii-like"].items() if k in {"predicate", "seq"}}},
        "greek-like": {"group": "main", **{k: v for k, v in PROTOCOL["queries"]["greek-like"].items() if k in {"predicate", "seq"}}},
        "mixed-like": {"group": "main", **{k: v for k, v in PROTOCOL["queries"]["mixed-like"].items() if k in {"predicate", "seq"}}},
        "greek-regex": {"group": "main", **{k: v for k, v in PROTOCOL["additional_covered_cases"]["greek-regex"].items() if k in {"predicate", "seq"}}},
        "turkish-ilike": {"group": "turkish", **{k: v for k, v in PROTOCOL["additional_covered_cases"]["turkish-ilike"].items() if k in {"predicate", "seq"}}},
        "nondet-equality": {"group": "ci", **{k: v for k, v in PROTOCOL["additional_covered_cases"]["nondet-equality"].items() if k in {"predicate", "seq"}}},
        "similarity": {"group": "main", "predicate": "s % 'postgres'"},
    }
    ctid_maps: dict[str, dict[str, int]] = {}
    index_paths: dict[str, str] = {}

    def psql(bindir: Path, database: str, sql: str) -> str:
        return run([str(bindir / "bin/psql"), "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-d", database, "-c", sql], env=env, log=psql_log).stdout.strip()

    def start(bindir: Path, log_name: str) -> None:
        nonlocal started_bindir
        started_bindir = bindir
        run([str(bindir / "bin/pg_ctl"), "-D", str(cluster), "-l", str(out / log_name), "-w", "start"], env=env, log=setup_log)

    def stop() -> None:
        nonlocal started_bindir
        if started_bindir is not None:
            install = started_bindir
            result = run([str(install / "bin/pg_ctl"), "-D", str(cluster), "-m", "fast", "-t", "10", "-w", "stop"], env=env, log=setup_log, check=False)
            shutdown = {"install": str(install), "fast_returncode": result.returncode, "mode": "fast"}
            if result.returncode:
                fallback = run([str(install / "bin/pg_ctl"), "-D", str(cluster), "-m", "immediate", "-t", "60", "-w", "stop"], env=env, log=setup_log, check=False)
                shutdown.update({"mode": "immediate_fallback", "immediate_returncode": fallback.returncode})
                if fallback.returncode:
                    shutdowns.append(shutdown)
                    raise RuntimeError("postmaster did not stop after fast and immediate attempts; preserving the data directory")
            shutdowns.append(shutdown)
            started_bindir = None

    def hash_indexes() -> dict:
        snapshot = {}
        for index, relative in sorted(index_paths.items()):
            path = cluster / relative
            snapshot[index] = {"relative_path": relative, "sha256": sha256(path), "size": path.stat().st_size}
        return snapshot

    try:
        run([str(baseline / "bin/initdb"), "-D", str(cluster), "--encoding=UTF8", "--locale=C.UTF-8", "--auth=trust", "--no-instructions"], env=env, log=setup_log)
        (cluster / "postgresql.conf").write_text((cluster / "postgresql.conf").read_text(encoding="utf-8") + f"\nlisten_addresses=''\nunix_socket_directories='/tmp'\nport={args.port}\nautovacuum=off\n", encoding="utf-8")
        start(baseline, "postmaster-baseline.log")
        psql(baseline, "postgres", "CREATE DATABASE k_und TEMPLATE template0 ENCODING 'UTF8' LOCALE_PROVIDER icu ICU_LOCALE 'und' LOCALE 'C.UTF-8'")
        psql(baseline, "postgres", "CREATE DATABASE k_libc TEMPLATE template0 ENCODING 'UTF8' LOCALE_PROVIDER libc LOCALE 'C.UTF-8'")
        psql(baseline, "k_und", "CREATE EXTENSION pg_trgm")
        psql(baseline, "k_libc", "CREATE EXTENSION pg_trgm")
        psql(baseline, "k_libc", "CREATE COLLATION filter_ci (provider=icu, locale='und-u-ks-level2', deterministic=false)")

        for group, spec in table_specs.items():
            for method in ("gin", "gist"):
                table = f"filter_{group}_{method}"
                index = table + "_idx"
                collation = ' COLLATE "tr-x-icu"' if group == "turkish" else (" COLLATE filter_ci" if group == "ci" else "")
                psql(baseline, spec["database"], f"CREATE TABLE {table}(id integer PRIMARY KEY,s text{collation} NOT NULL) WITH (autovacuum_enabled=false)")
                values = ",".join(f"({identifier},{sql_literal(value)})" for identifier, value in sorted(spec["rows"].items(), key=lambda item: int(item[0])))
                psql(baseline, spec["database"], f"INSERT INTO {table} VALUES {values}")
                psql(baseline, spec["database"], f"CREATE INDEX {index} ON {table} USING {method}(s {method}_trgm_ops)")
                mapping = {}
                for line in psql(baseline, spec["database"], f"SELECT id,ctid FROM {table} ORDER BY id").splitlines():
                    identifier, ctid = line.split("|", 1)
                    mapping[ctid] = int(identifier)
                ctid_maps[table] = mapping
                index_paths[index] = psql(baseline, spec["database"], f"SELECT pg_relation_filepath('{index}'::regclass)")

        dump(out / "ctid-maps.json", ctid_maps)
        dump(out / "index-paths.json", index_paths)

        seq_settings = "SET enable_seqscan=on; SET enable_indexscan=off; SET enable_bitmapscan=off; SET max_parallel_workers_per_gather=0"
        index_settings = "SET enable_seqscan=off; SET enable_indexscan=on; SET enable_bitmapscan=on; SET max_parallel_workers_per_gather=0"

        def execute_query(session: ObservedSession, mode: str, name: str, method: str, group: str, predicate: str) -> dict:
            table = f"filter_{group}_{method}"
            index = table + "_idx"
            select = f"SELECT id FROM {table} WHERE {predicate}"
            seq_lines = session.tagged(f"{mode}:{name}:{method}:seq", seq_settings + "; " + select)
            explain_lines = session.tagged(f"{mode}:{name}:{method}:explain", index_settings + "; EXPLAIN (ANALYZE,BUFFERS,TIMING OFF,FORMAT JSON) " + select)
            id_lines = session.tagged(f"{mode}:{name}:{method}:select", index_settings + "; " + select)
            projection = plan_projection("\n".join(explain_lines), index)
            return {
                "predicate": predicate,
                "table": table,
                "index": index,
                "database": session.database,
                "seq": parse_ids(seq_lines),
                "ids": parse_ids(id_lines),
                "ctid_to_id": ctid_maps[table],
                "explain_tag": f"{mode}:{name}:{method}:explain",
                "select_tag": f"{mode}:{name}:{method}:select",
                **projection,
            }

        def execute_stage(mode: str, bindir: Path, session_cache: dict[str, ObservedSession] | None = None) -> None:
            results[mode] = {}
            owns_sessions = session_cache is None
            sessions = {} if owns_sessions else session_cache
            try:
                for database in ("k_und", "k_libc"):
                    if database not in sessions:
                        session = ObservedSession(bindir / "bin", database, mode, env, out, observer_errors)
                        session.start(mode, observe=(mode != "baseline"))
                        sessions[database] = session
                    else:
                        session = sessions[database]
                        session.stage = mode
                        if mode != "baseline":
                            session.execute(f"SET pg_trgm.experimental_filter_mode='{mode}'")
                            actual = session.execute("SHOW pg_trgm.experimental_filter_mode")[0]
                            if actual != mode:
                                raise RuntimeError(f"filter mode mismatch: {actual} != {mode}")
                    session.stage = mode
                    for name, spec in workloads.items():
                        if table_specs[spec["group"]]["database"] != database:
                            continue
                        results[mode][name] = {}
                        for method in ("gin", "gist"):
                            results[mode][name][method] = execute_query(session, mode, name, method, spec["group"], spec["predicate"])
                    if database == "k_und" and mode in {"baseline", "base"}:
                        witness = PROTOCOL["boolean_witness"]
                        results[mode]["boolean-witness"] = {
                            "gin": execute_query(session, mode, "boolean-witness", "gin", "main", witness["sql"]),
                            "case_specific_not_general_unicode_algorithm": True,
                        }
                    if database == "k_und" and mode == "safe_ascii":
                        controls = {
                            "syntax-uppercase": "s LIKE '%POSTGRES%'",
                            "syntax-underscore": "s LIKE '%post_res%'",
                            "syntax-escape": "s LIKE '%post\\_res%'",
                        }
                        for name, predicate in controls.items():
                            results[mode][name] = {"gin": execute_query(session, mode, name, "gin", "main", predicate)}
            finally:
                if owns_sessions:
                    for session in sessions.values():
                        session.close()
            dump(out / "results.json", results)

        execute_stage("baseline", baseline)
        stop()
        before = hash_indexes()
        dump(out / "index-before-patched.json", before)

        start(patched, "postmaster-patched.log")
        patched_sessions: dict[str, ObservedSession] = {}
        try:
            for mode in ("base", "fallback", "safe_ascii"):
                execute_stage(mode, patched, patched_sessions)
        finally:
            for session in patched_sessions.values():
                session.close()
        stop()
        after = hash_indexes()
        dump(out / "index-after-patched.json", after)
        identity = {
            "paths": index_paths,
            "before": before,
            "after": after,
            "unchanged": before == after,
            "reindex_executed": False,
            "inserts_after_index_build": False,
        }
        dump(out / "index-identity.json", identity)
        dump(out / "results.json", results)

        plan_records = [item for mode in results.values() for workload in mode.values() for item in workload.values() if isinstance(item, dict) and "plan_uses_required_index" in item]
        plans_valid = all(item["plan_uses_required_index"] for item in plan_records)
        sql_log = psql_log.read_text(encoding="utf-8") if psql_log.exists() else ""
        events = sum(1 for line in (out / "trace.jsonl").read_text(encoding="utf-8").splitlines() if line.strip())
        summary = {
            "schema": "trgm-filter-01-run-v1",
            "valid": bool(plans_valid and identity["unchanged"] and not observer_errors and "REINDEX" not in sql_log.upper()),
            "build": build,
            "events": events,
            "plans_valid": plans_valid,
            "index_bytes_unchanged": identity["unchanged"],
            "observer_errors": observer_errors,
            "shutdowns": shutdowns,
            "sql_log_contains_reindex": "REINDEX" in sql_log.upper(),
            "modes": list(results),
            "limits": [
                "One backend per observed database/stage and bounded symbols; not whole-system tracing.",
                "Eight-row and three-row fixed workloads; not production selectivity or performance estimates.",
                "Known-baseline patch evaluation, not blind open-world Discovery.",
            ],
        }
        dump(out / "run.json", summary)
    except Exception as error:
        dump(out / "run.json", {
            "schema": "trgm-filter-01-run-v1", "valid": False,
            "error": f"{type(error).__name__}: {error}", "observer_errors": observer_errors, "build": build,
        })
        raise
    finally:
        stop()
        shutil.rmtree(cluster, ignore_errors=True)
    print(json.dumps({"valid": summary["valid"], "events": summary["events"], "index_bytes_unchanged": summary.get("index_bytes_unchanged"), "plans_valid": summary.get("plans_valid")}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if summary["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
