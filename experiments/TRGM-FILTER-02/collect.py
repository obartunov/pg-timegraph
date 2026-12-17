#!/usr/bin/env python3
"""Collect FILTER-02 counterexample and collation-guard evidence on old indexes."""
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
    log.parent.mkdir(parents=True, exist_ok=True)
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
    }


class ObservedSession:
    def __init__(self, bindir: Path, database: str, image: str, library_dir: Path, env: dict[str, str], out: Path, observer_errors: list[dict]):
        self.bindir = bindir
        self.database = database
        self.image = image
        self.stage = "unstarted"
        self.library_dir = library_dir
        self.env = env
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
        token = "__FILTER02_" + uuid.uuid4().hex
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

    def start(self, observe: bool) -> dict:
        self.backend = int(self.execute("SELECT pg_backend_pid()")[0])
        self.execute(f"SET dynamic_library_path='{self.library_dir}'")
        self.execute("SELECT show_trgm('x')")
        maps = Path(f"/proc/{self.backend}/maps").read_text(encoding="utf-8")
        loaded = sorted({line.strip() for line in maps.splitlines() if "pg_trgm.so" in line})
        expected = str(self.library_dir / "pg_trgm.so")
        if not any(expected in line for line in loaded):
            raise RuntimeError(f"wrong pg_trgm loaded for {self.image}: {loaded}")
        record = {"image": self.image, "database": self.database, "backend": self.backend, "expected_library": expected, "maps": loaded}
        if observe:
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
                    payload["image"] = self.image
                    payload["database"] = self.database
                with self.trace_path.open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")

            self.script.on("message", on_message)
            self.script.load()
        return record

    def set_mode(self, mode: str) -> None:
        self.stage = f"{self.image}-{mode}"
        if self.image != "baseline":
            self.execute(f"SET pg_trgm.experimental_filter_mode='{mode}'")
            actual = self.execute("SHOW pg_trgm.experimental_filter_mode")[0]
            if actual != mode:
                raise RuntimeError(f"filter mode mismatch: {actual} != {mode}")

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
    parser.add_argument("--v1-install", type=Path, required=True)
    parser.add_argument("--v2-install", type=Path, required=True)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--port", type=int, default=55471)
    args = parser.parse_args()
    installs = {name: path.resolve() for name, path in (("baseline", args.baseline_install), ("v1", args.v1_install), ("v2", args.v2_install))}
    prereg = json.loads((ROOT / "preregistration.json").read_text(encoding="utf-8"))
    if prereg["runtime_observations_recorded"] != 0 or TimeGraph(args.database).store.verify()["head"] != prereg["head"]:
        raise RuntimeError("FILTER-02 preregistration boundary was changed")
    for key, path in (("protocol_sha256", ROOT / "protocol.json"), ("patch_v1_sha256", PROJECT / "experiments/TRGM-FILTER-01/trgm-filter-01.patch"), ("patch_v2_sha256", ROOT / "trgm-filter-02.patch"), ("observer_sha256", ROOT / "frida_agent_filter.js")):
        if sha256(path) != prereg[key]:
            raise RuntimeError(f"preregistered artifact changed: {path}")
    persistent_out = ROOT / "evidence/runs/collation-guard"
    out = Path(f"/tmp/tg-filter02-evidence-{args.port}")
    if persistent_out.exists() or out.exists():
        raise RuntimeError(f"run exists: {persistent_out} or {out}")
    out.mkdir(parents=True)
    cluster = Path(f"/tmp/tg-filter02-old-{args.port}")
    if cluster.exists():
        raise RuntimeError(f"cluster exists: {cluster}")
    env = os.environ.copy()
    env.update({"LC_ALL": "C.UTF-8", "PGHOST": "/tmp", "PGPORT": str(args.port), "PGUSER": "kimi"})
    setup_log = out / "setup.log"
    psql_log = out / "psql.log"
    observer_errors: list[dict] = []
    shutdowns: list[dict] = []
    loaded_images: list[dict] = []
    results: dict[str, dict] = {}
    started = False
    summary = {"schema": "trgm-filter-02-run-v1", "valid": False, "events": 0}
    open_sessions: list[ObservedSession] = []

    def close_sessions() -> None:
        while open_sessions:
            session = open_sessions.pop()
            session.close()

    build = {
        "source_commit": PROTOCOL["source"]["commit"],
        "baseline_postgres_sha256": sha256(installs["baseline"] / "bin/postgres"),
        "baseline_pg_trgm_sha256": sha256(installs["baseline"] / "lib/postgresql/pg_trgm.so"),
        "v1_pg_trgm_sha256": sha256(installs["v1"] / "lib/postgresql/pg_trgm.so"),
        "v2_pg_trgm_sha256": sha256(installs["v2"] / "lib/postgresql/pg_trgm.so"),
        "observer_sha256": sha256(ROOT / "frida_agent_filter.js"),
    }
    dump(out / "build.json", build)
    for key, value in build.items():
        if key in prereg["build"] and prereg["build"][key] != value:
            raise RuntimeError(f"binary identity differs from preregistration: {key}")

    table_specs = {
        "main": {"database": "k_und", "rows": PROTOCOL["rows"]},
        "ci": {"database": "k_libc", "rows": PROTOCOL["nondeterministic_like"]["rows"]},
    }
    workloads = {
        "ascii-like": {"group": "main", "predicate": PROTOCOL["queries"]["ascii-like"]["predicate"]},
        "greek-like": {"group": "main", "predicate": PROTOCOL["queries"]["greek-like"]["predicate"]},
        "mixed-like": {"group": "main", "predicate": PROTOCOL["queries"]["mixed-like"]["predicate"]},
        "nondet-like": {"group": "ci", "predicate": PROTOCOL["nondeterministic_like"]["predicate"]},
        "similarity": {"group": "main", "predicate": "s % 'postgres'"},
    }
    ctid_maps: dict[str, dict[str, int]] = {}
    index_paths: dict[str, str] = {}

    def psql(database: str, sql: str) -> str:
        return run([str(installs["baseline"] / "bin/psql"), "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1", "-d", database, "-c", sql], env=env, log=psql_log).stdout.strip()

    def stop() -> None:
        nonlocal started
        if started:
            result = run([str(installs["baseline"] / "bin/pg_ctl"), "-D", str(cluster), "-m", "fast", "-t", "10", "-w", "stop"], env=env, log=setup_log, check=False)
            record = {"fast_returncode": result.returncode, "mode": "fast"}
            if result.returncode:
                fallback = run([str(installs["baseline"] / "bin/pg_ctl"), "-D", str(cluster), "-m", "immediate", "-t", "60", "-w", "stop"], env=env, log=setup_log, check=False)
                record.update({"mode": "immediate_fallback", "immediate_returncode": fallback.returncode})
                if fallback.returncode:
                    shutdowns.append(record)
                    raise RuntimeError("postmaster did not stop; preserving cluster")
            shutdowns.append(record)
            started = False

    def hash_indexes() -> dict:
        snapshot = {}
        for index, relative in sorted(index_paths.items()):
            path = cluster / relative
            snapshot[index] = {"relative_path": relative, "sha256": sha256(path), "size": path.stat().st_size}
        return snapshot

    try:
        run([str(installs["baseline"] / "bin/initdb"), "-D", str(cluster), "--encoding=UTF8", "--locale=C.UTF-8", "--auth=trust", "--no-instructions"], env=env, log=setup_log)
        (cluster / "postgresql.conf").write_text((cluster / "postgresql.conf").read_text(encoding="utf-8") + f"\nlisten_addresses=''\nunix_socket_directories='/tmp'\nport={args.port}\nautovacuum=off\n", encoding="utf-8")
        run([str(installs["baseline"] / "bin/pg_ctl"), "-D", str(cluster), "-l", str(out / "postmaster-baseline.log"), "-w", "start"], env=env, log=setup_log)
        started = True
        psql("postgres", "CREATE DATABASE k_und TEMPLATE template0 ENCODING 'UTF8' LOCALE_PROVIDER icu ICU_LOCALE 'und' LOCALE 'C.UTF-8'")
        psql("postgres", "CREATE DATABASE k_libc TEMPLATE template0 ENCODING 'UTF8' LOCALE_PROVIDER libc LOCALE 'C.UTF-8'")
        psql("k_und", "CREATE EXTENSION pg_trgm")
        psql("k_libc", "CREATE EXTENSION pg_trgm")
        psql("k_libc", "CREATE COLLATION filter02_ci (provider=icu, locale='und-u-ks-level2', deterministic=false)")
        for group, spec in table_specs.items():
            for method in ("gin", "gist"):
                table = f"filter02_{group}_{method}"
                index = table + "_idx"
                collation = " COLLATE filter02_ci" if group == "ci" else ""
                psql(spec["database"], f"CREATE TABLE {table}(id integer PRIMARY KEY,s text{collation} NOT NULL) WITH (autovacuum_enabled=false)")
                values = ",".join(f"({identifier},{sql_literal(value)})" for identifier, value in sorted(spec["rows"].items(), key=lambda item: int(item[0])))
                psql(spec["database"], f"INSERT INTO {table} VALUES {values}")
                psql(spec["database"], f"CREATE INDEX {index} ON {table} USING {method}(s {method}_trgm_ops)")
                mapping = {}
                for line in psql(spec["database"], f"SELECT id,ctid FROM {table} ORDER BY id").splitlines():
                    identifier, ctid = line.split("|", 1)
                    mapping[ctid] = int(identifier)
                ctid_maps[table] = mapping
                index_paths[index] = psql(spec["database"], f"SELECT pg_relation_filepath('{index}'::regclass)")
        dump(out / "ctid-maps.json", ctid_maps)
        dump(out / "index-paths.json", index_paths)
        arrays = {}
        for line in psql("k_und", "SELECT id,show_trgm(s) FROM filter02_main_gin ORDER BY id").splitlines():
            identifier, value = line.split("|", 1)
            arrays[identifier] = value.strip("{}").split(",") if value != "{}" else []
        dump(out / "show-trgm.json", arrays)

        seq_settings = "SET enable_seqscan=on; SET enable_indexscan=off; SET enable_bitmapscan=off; SET max_parallel_workers_per_gather=0"
        index_settings = "SET enable_seqscan=off; SET enable_indexscan=on; SET enable_bitmapscan=on; SET max_parallel_workers_per_gather=0"

        def new_session(image: str, database: str, observe: bool) -> ObservedSession:
            session = ObservedSession(installs["baseline"] / "bin", database, image, installs[image] / "lib/postgresql", env, out, observer_errors)
            open_sessions.append(session)
            loaded_images.append(session.start(observe))
            return session

        def execute_query(session: ObservedSession, stage: str, name: str, method: str, group: str, predicate: str) -> dict:
            table = f"filter02_{group}_{method}"
            index = table + "_idx"
            select = f"SELECT id FROM {table} WHERE {predicate}"
            seq_lines = session.tagged(f"{stage}:{name}:{method}:seq", seq_settings + "; " + select)
            explain_lines = session.tagged(f"{stage}:{name}:{method}:explain", index_settings + "; EXPLAIN (ANALYZE,BUFFERS,TIMING OFF,FORMAT JSON) " + select)
            id_lines = session.tagged(f"{stage}:{name}:{method}:select", index_settings + "; " + select)
            return {
                "predicate": predicate, "table": table, "index": index, "database": session.database,
                "seq": parse_ids(seq_lines), "ids": parse_ids(id_lines), "ctid_to_id": ctid_maps[table],
                "explain_tag": f"{stage}:{name}:{method}:explain", "select_tag": f"{stage}:{name}:{method}:select",
                **plan_projection("\n".join(explain_lines), index),
            }

        def execute_stage(image: str, mode: str, sessions: dict[str, ObservedSession]) -> None:
            stage = "baseline" if image == "baseline" else f"{image}-{mode}"
            results[stage] = {}
            for database, session in sessions.items():
                session.set_mode(mode)
                for name, spec in workloads.items():
                    if table_specs[spec["group"]]["database"] != database:
                        continue
                    results[stage][name] = {}
                    for method in ("gin", "gist"):
                        results[stage][name][method] = execute_query(session, stage, name, method, spec["group"], spec["predicate"])
                if stage == "v2-base" and database == "k_und":
                    for name, predicate in PROTOCOL["trigram_space_witness"]["fragments"].items():
                        results[stage][f"fragment-{name}"] = {
                            "gin": execute_query(session, stage, f"fragment-{name}", "gin", "main", f"s LIKE '{predicate}'")
                        }
            dump(out / "results.json", results)

        baseline_sessions = {database: new_session("baseline", database, False) for database in ("k_und", "k_libc")}
        execute_stage("baseline", "base", baseline_sessions)
        close_sessions()
        stop()
        before = hash_indexes()
        dump(out / "index-before-patched.json", before)

        run([str(installs["baseline"] / "bin/pg_ctl"), "-D", str(cluster), "-l", str(out / "postmaster-images.log"), "-w", "start"], env=env, log=setup_log)
        started = True
        try:
            for image in ("v1", "v2"):
                sessions = {database: new_session(image, database, True) for database in ("k_und", "k_libc")}
                for mode in ("base", "fallback", "safe_ascii"):
                    execute_stage(image, mode, sessions)
        finally:
            close_sessions()
        stop()
        after = hash_indexes()
        dump(out / "index-after-patched.json", after)
        identity = {
            "paths": index_paths, "before": before, "after": after, "unchanged": before == after,
            "reindex_executed": False, "inserts_after_index_build": False,
        }
        dump(out / "index-identity.json", identity)
        dump(out / "loaded-images.json", loaded_images)
        dump(out / "results.json", results)
        plan_records = [item for stage in results.values() for workload in stage.values() for item in workload.values() if isinstance(item, dict) and "plan_uses_required_index" in item]
        plans_valid = all(item["plan_uses_required_index"] for item in plan_records)
        sql_log = psql_log.read_text(encoding="utf-8") if psql_log.exists() else ""
        events = sum(1 for line in (out / "trace.jsonl").read_text(encoding="utf-8").splitlines() if line.strip())
        baseline_clean = bool(shutdowns) and shutdowns[0]["mode"] == "fast"
        loaded_valid = len(loaded_images) == 6 and all(any(item["expected_library"] in line for line in item["maps"]) for item in loaded_images)
        summary = {
            "schema": "trgm-filter-02-run-v1",
            "valid": bool(plans_valid and identity["unchanged"] and baseline_clean and loaded_valid and not observer_errors and "REINDEX" not in sql_log.upper()),
            "build": build, "events": events, "plans_valid": plans_valid,
            "index_bytes_unchanged": identity["unchanged"], "baseline_clean_shutdown": baseline_clean,
            "loaded_images_valid": loaded_valid, "loaded_images": loaded_images,
            "observer_errors": observer_errors, "shutdowns": shutdowns,
            "sql_log_contains_reindex": "REINDEX" in sql_log.upper(),
            "stages": list(results),
            "limits": [
                "Separate loaded pg_trgm images in persistent backends on one old data directory.",
                "Bounded fixed workloads and symbols; not whole-system tracing.",
                "Known counterexample correction, not blind Discovery or production benchmarking.",
            ],
        }
        dump(out / "run.json", summary)
    except Exception as error:
        dump(out / "run.json", {
            "schema": "trgm-filter-02-run-v1", "valid": False,
            "error": f"{type(error).__name__}: {error}", "observer_errors": observer_errors,
            "build": build, "loaded_images": loaded_images, "shutdowns": shutdowns,
        })
        raise
    finally:
        try:
            try:
                close_sessions()
            finally:
                stop()
                if not started:
                    if (cluster / "postmaster.pid").exists():
                        raise RuntimeError("postmaster.pid remains; preserving cluster instead of deleting it")
                    shutil.rmtree(cluster, ignore_errors=True)
        finally:
            if not persistent_out.exists():
                persistent_out.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(out, persistent_out)
            if persistent_out.exists():
                shutil.rmtree(out, ignore_errors=True)
    print(json.dumps({"valid": summary["valid"], "events": summary["events"], "index_bytes_unchanged": summary.get("index_bytes_unchanged"), "loaded_images_valid": summary.get("loaded_images_valid")}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if summary["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
