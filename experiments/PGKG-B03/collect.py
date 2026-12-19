#!/usr/bin/env python3
"""Run the frozen B03 matrix only after verifying its preregistered graph head."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import statistics
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT))
from timegraph.core import TimeGraph  # noqa: E402

SETTINGS_QUERY = """SELECT COALESCE(json_agg(row_to_json(s)), '[]'::json) FROM (
SELECT name, setting, unit, source, sourcefile, sourceline, pending_restart,
       context, boot_val, reset_val FROM pg_catalog.pg_settings ORDER BY name) s"""
STATS_QUERY = """SELECT json_build_object(
'bgwriter', (SELECT json_agg(row_to_json(s)) FROM (SELECT * FROM pg_stat_bgwriter) s),
'checkpointer', (SELECT json_agg(row_to_json(s)) FROM (SELECT * FROM pg_stat_checkpointer) s),
'wal', (SELECT json_agg(row_to_json(s)) FROM (SELECT * FROM pg_stat_wal) s),
'io', (SELECT COALESCE(json_agg(row_to_json(s)), '[]'::json) FROM (SELECT * FROM pg_stat_io ORDER BY backend_type, object, context) s)
)"""
DATASET_QUERY = """SELECT json_agg(row_to_json(s)) FROM (
SELECT 'tg_b03_hot' AS relation, count(*) AS rows, pg_relation_size('tg_b03_hot') AS heap_bytes,
       pg_relation_size('tg_b03_hot_pkey') AS index_bytes, sum(counter) AS counter_sum FROM tg_b03_hot
UNION ALL
SELECT 'tg_b03_churn', count(*), pg_relation_size('tg_b03_churn'),
       pg_relation_size('tg_b03_churn_pkey'), sum(counter) FROM tg_b03_churn) s"""
SETUP_SQL = """DROP TABLE IF EXISTS tg_b03_hot;
DROP TABLE IF EXISTS tg_b03_churn;
CREATE TABLE tg_b03_hot(id integer PRIMARY KEY, counter bigint NOT NULL DEFAULT 0, payload text NOT NULL) WITH (fillfactor=50);
CREATE TABLE tg_b03_churn(id integer PRIMARY KEY, counter bigint NOT NULL DEFAULT 0, payload text NOT NULL) WITH (fillfactor=50);
INSERT INTO tg_b03_hot SELECT i, 0, repeat('x', 512) FROM generate_series(1, 10000) i;
INSERT INTO tg_b03_churn SELECT i, 0, repeat('x', 512) FROM generate_series(1, 400000) i;
VACUUM ANALYZE tg_b03_hot;
VACUUM ANALYZE tg_b03_churn;
CHECKPOINT;
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run_process(command: list[str], *, stdout: Path, stderr: Path, input_text: str | None = None, timeout: int = 180) -> subprocess.CompletedProcess:
    with stdout.open("w") as out, stderr.open("w") as err:
        result = subprocess.run(command, input=input_text, text=True, stdout=out, stderr=err, timeout=timeout)
    return result


def config_text(protocol: dict[str, Any], configuration: str, socket: Path, port: int) -> str:
    values = {**protocol["fixed_configuration"], **protocol["configurations"][configuration]}
    lines = ["# PGKG-B03 generated configuration; effective state is separately read from pg_settings."]
    for key, value in values.items():
        escaped = str(value).replace("'", "''")
        lines.append(f"{key} = '{escaped}'")
    lines.extend([
        f"unix_socket_directories = '{socket}'", f"port = {port}",
        "logging_collector = off", "log_checkpoints = on", "log_min_messages = info",
    ])
    return "\n".join(lines) + "\n"


def start_server(install: Path, data: Path, log: Path) -> None:
    subprocess.run([str(install / "bin/pg_ctl"), "-D", str(data), "-l", str(log), "-w", "-t", "60", "start"], check=True, capture_output=True, text=True, timeout=75)


def stop_server(install: Path, data: Path, log: Path) -> None:
    subprocess.run([str(install / "bin/pg_ctl"), "-D", str(data), "-l", str(log), "-w", "-t", "60", "-m", "fast", "stop"], check=True, capture_output=True, text=True, timeout=75)


def psql_json(install: Path, socket: Path, port: int, query: str) -> Any:
    result = subprocess.run([
        str(install / "bin/psql"), "-X", "-A", "-t", "-v", "ON_ERROR_STOP=1",
        "-h", str(socket), "-p", str(port), "-d", "postgres", "-c", query,
    ], check=True, capture_output=True, text=True, timeout=120)
    return json.loads(result.stdout)


def diskstats() -> dict[str, Any]:
    for line in Path("/proc/diskstats").read_text().splitlines():
        fields = line.split()
        if len(fields) >= 14 and fields[2] == "vdb":
            return {
                "device": "vdb", "read_ios": int(fields[3]), "read_ms": int(fields[6]),
                "write_ios": int(fields[7]), "write_ms": int(fields[10]),
                "io_ms": int(fields[12]), "weighted_io_ms": int(fields[13]), "raw": fields,
            }
    raise RuntimeError("vdb was not found in /proc/diskstats")


def numeric_delta(before: Any, after: Any) -> Any:
    if isinstance(before, dict) and isinstance(after, dict):
        return {key: numeric_delta(before.get(key), after.get(key)) for key in after}
    if isinstance(before, list) and isinstance(after, list):
        return [numeric_delta(b, a) for b, a in zip(before, after)]
    if isinstance(before, (int, float)) and isinstance(after, (int, float)) and not isinstance(before, bool):
        return after - before
    return {"before": before, "after": after}


def io_delta(before: dict[str, Any], after: dict[str, Any], backend_type: str | None = None) -> dict[str, float]:
    keys = ("reads", "read_bytes", "read_time", "writes", "write_bytes", "write_time", "writebacks", "writeback_time", "evictions", "reuses", "fsyncs", "fsync_time")
    before_rows = {(r["backend_type"], r["object"], r["context"]): r for r in before["io"]}
    result = {key: 0.0 for key in keys}
    for row in after["io"]:
        if row["object"] != "relation" or row["context"] != "normal":
            continue
        if backend_type is not None and row["backend_type"] != backend_type:
            continue
        old = before_rows.get((row["backend_type"], row["object"], row["context"]), {})
        for key in keys:
            value = row.get(key)
            previous = old.get(key)
            if value is not None:
                result[key] += value - (previous or 0)
    return result


def scalar_delta(before: dict[str, Any], after: dict[str, Any], view: str, column: str) -> float:
    return (after[view][0][column] or 0) - (before[view][0][column] or 0)


def latencies(paths: list[Path]) -> list[int]:
    values = []
    for path in paths:
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line or line.startswith("#"):
                continue
            fields = line.split()
            if len(fields) >= 3:
                values.append(int(fields[2]))
    return values


def prepare_base(args: argparse.Namespace, protocol: dict[str, Any]) -> tuple[Path, dict[str, Any], list[dict[str, Any]]]:
    base = args.workdir / "base-data"
    manifest_path = args.workdir / "base-manifest.json"
    binary_sha = sha256(args.install / "bin/postgres")
    if base.exists() and manifest_path.exists():
        manifest = json.loads(manifest_path.read_text())
        if manifest["binary_sha256"] == binary_sha and manifest["protocol_sha256"] == sha256(args.root / "protocol.json"):
            return base, manifest, json.loads((args.workdir / "base-dataset.json").read_text())
    if base.exists() or manifest_path.exists():
        raise RuntimeError("a stale base image exists; use a fresh workdir or explicitly remove it")
    base.mkdir(parents=True)
    base_evidence = args.root / "evidence/base"
    base_evidence.mkdir(parents=True, exist_ok=True)
    initdb = run_process([
        str(args.install / "bin/initdb"), "-D", str(base), "--no-locale", "-E", "UTF8", "-A", "trust",
    ], stdout=base_evidence / "initdb.stdout", stderr=base_evidence / "initdb.stderr")
    if initdb.returncode:
        raise RuntimeError("initdb failed")
    socket = args.workdir / "base-socket"
    socket.mkdir(exist_ok=True)
    (base / "postgresql.conf").write_text(config_text(protocol, "default", socket, args.port), encoding="utf-8")
    shutil.copyfile(base / "postgresql.conf", base_evidence / "postgresql.conf")
    start_server(args.install, base, base_evidence / "server.log")
    try:
        setup = run_process([
            str(args.install / "bin/psql"), "-X", "-v", "ON_ERROR_STOP=1", "-h", str(socket),
            "-p", str(args.port), "-d", "postgres",
        ], stdout=base_evidence / "setup.stdout", stderr=base_evidence / "setup.stderr", input_text=SETUP_SQL, timeout=240)
        if setup.returncode:
            raise RuntimeError((base_evidence / "setup.stderr").read_text())
        dataset = psql_json(args.install, socket, args.port, DATASET_QUERY)
    finally:
        stop_server(args.install, base, base_evidence / "server.log")
    manifest = {
        "schema": "pgkg-b03-base-v1", "created_at": utc_now(), "binary_sha256": binary_sha,
        "protocol_sha256": sha256(args.root / "protocol.json"), "dataset_query": DATASET_QUERY,
        "identity_scope": "One stopped clean cluster copied before every run; per-run relation sizes and settings are observed again.",
    }
    write_json(args.workdir / "base-dataset.json", dataset)
    write_json(manifest_path, manifest)
    write_json(base_evidence / "base-dataset.json", dataset)
    write_json(base_evidence / "base-manifest.json", manifest)
    (base_evidence / "setup.sql").write_text(SETUP_SQL, encoding="utf-8")
    shutil.rmtree(socket, ignore_errors=True)
    return base, manifest, dataset


def collect_run(args: argparse.Namespace, protocol: dict[str, Any], planned: dict[str, Any], base: Path, base_manifest: dict[str, Any], dataset: list[dict[str, Any]]) -> dict[str, Any]:
    run_id = planned["run_id"]
    run_dir = args.root / "evidence/runs" / run_id
    if run_dir.exists():
        raise RuntimeError(f"refusing to overwrite an existing observation: {run_dir}")
    run_dir.mkdir(parents=True)
    data = args.workdir / f"data-{run_id}"
    shutil.copytree(base, data)
    socket = args.workdir / f"socket-{run_id}"
    socket.mkdir()
    configuration = planned["configuration"]
    workload = planned["workload"]
    workload_spec = protocol["workloads"][workload]
    config = config_text(protocol, configuration, socket, args.port)
    (data / "postgresql.conf").write_text(config, encoding="utf-8")
    (run_dir / "postgresql.conf").write_text(config, encoding="utf-8")
    (run_dir / "setup.sql").write_text(SETUP_SQL, encoding="utf-8")
    write_json(run_dir / "base-manifest.json", base_manifest)
    write_json(run_dir / "base-dataset.json", dataset)
    script = f"\\set id random(1, {workload_spec['maximum_id']})\n{workload_spec['statement']}\n"
    script_path = run_dir / "pgbench.script"
    script_path.write_text(script, encoding="utf-8")
    errors: list[str] = []
    started = False
    before = after = None
    disk_before = disk_after = None
    pgbench_result = None
    begin_monotonic = end_monotonic = time.monotonic()
    interval = {"started_at": None, "ended_at": None}
    loaded_image: dict[str, Any] = {}
    try:
        start_server(args.install, data, run_dir / "server.log")
        started = True
        pid = int((data / "postmaster.pid").read_text().splitlines()[0])
        exe = Path(f"/proc/{pid}/exe")
        loaded_image = {
            "postmaster_pid": pid, "exe_link": os.readlink(exe), "exe_sha256": sha256(exe),
            "packaged_sha256": sha256(args.install / "bin/postgres"),
        }
        if loaded_image["exe_sha256"] != loaded_image["packaged_sha256"]:
            raise RuntimeError("loaded postmaster differs from the preregistered executable")
        write_json(run_dir / "loaded-image.json", loaded_image)
        write_json(run_dir / "pg_settings-before.json", psql_json(args.install, socket, args.port, SETTINGS_QUERY))
        before = psql_json(args.install, socket, args.port, STATS_QUERY)
        write_json(run_dir / "stats-before.json", before)
        disk_before = diskstats()
        write_json(run_dir / "diskstats-before.json", disk_before)
        command = [
            str(args.install / "bin/pgbench"), "-n", "-M", "prepared",
            "-c", str(protocol["scope"]["clients"]), "-j", str(protocol["scope"]["threads"]),
            "-T", str(protocol["scope"]["duration_seconds"]), "-P", "5", "-l",
            f"--log-prefix={run_dir / 'transactions'}", "-f", str(script_path),
            "-h", str(socket), "-p", str(args.port), "postgres",
        ]
        write_json(run_dir / "pgbench-command.json", command)
        interval["started_at"] = utc_now()
        begin_monotonic = time.monotonic()
        pgbench_result = run_process(
            command, stdout=run_dir / "pgbench.stdout", stderr=run_dir / "pgbench.stderr",
            timeout=protocol["scope"]["duration_seconds"] + 120,
        )
        end_monotonic = time.monotonic()
        interval["ended_at"] = utc_now()
        if pgbench_result.returncode:
            errors.append(f"pgbench returncode={pgbench_result.returncode}")
        disk_after = diskstats()
        after = psql_json(args.install, socket, args.port, STATS_QUERY)
        write_json(run_dir / "stats-after.json", after)
        write_json(run_dir / "diskstats-after.json", disk_after)
        write_json(run_dir / "pg_settings-after.json", psql_json(args.install, socket, args.port, SETTINGS_QUERY))
    except Exception as error:
        errors.append(f"{type(error).__name__}: {error}")
        end_monotonic = time.monotonic()
        interval["ended_at"] = utc_now()
    finally:
        if started:
            try:
                stop_server(args.install, data, run_dir / "server.log")
            except Exception as error:
                errors.append(f"stop: {type(error).__name__}: {error}")
        shutil.rmtree(socket, ignore_errors=True)
        shutil.rmtree(data, ignore_errors=True)

    samples = latencies(sorted(path for path in run_dir.glob("transactions*") if path.name != "transactions.json"))
    elapsed_seconds = max(end_monotonic - begin_monotonic, 1e-9)
    if before is not None and after is not None and disk_before is not None and disk_after is not None:
        client_io = io_delta(before, after, "client backend")
        bgwriter_io = io_delta(before, after, "background writer")
        checkpointer_io = io_delta(before, after, "checkpointer")
        total_io = io_delta(before, after)
        disk_elapsed_ms = elapsed_seconds * 1000
        metrics = {
            "transaction_count": len(samples),
            "tps": len(samples) / elapsed_seconds,
            "p50_us": statistics.median(samples) if samples else None,
            "p95_us": sorted(samples)[max(0, math.ceil(0.95 * len(samples)) - 1)] if samples else None,
            "mean_latency_us": statistics.fmean(samples) if samples else None,
            "elapsed_seconds": elapsed_seconds,
            "bgwriter_buffers_clean": scalar_delta(before, after, "bgwriter", "buffers_clean"),
            "maxwritten_clean": scalar_delta(before, after, "bgwriter", "maxwritten_clean"),
            "buffers_alloc": scalar_delta(before, after, "bgwriter", "buffers_alloc"),
            "client_backend_writes": client_io["writes"],
            "client_backend_evictions": client_io["evictions"],
            "client_backend_reads": client_io["reads"],
            "client_backend_write_time_ms": client_io["write_time"],
            "background_writer_writes": bgwriter_io["writes"],
            "checkpointer_writes": checkpointer_io["writes"],
            "total_relation_normal_writes": total_io["writes"],
            "checkpoints_done": scalar_delta(before, after, "checkpointer", "num_done"),
            "wal_records": scalar_delta(before, after, "wal", "wal_records"),
            "wal_bytes": scalar_delta(before, after, "wal", "wal_bytes"),
            "wal_fpi": scalar_delta(before, after, "wal", "wal_fpi"),
            "disk_read_ios": disk_after["read_ios"] - disk_before["read_ios"],
            "disk_write_ios": disk_after["write_ios"] - disk_before["write_ios"],
            "disk_read_ms": disk_after["read_ms"] - disk_before["read_ms"],
            "disk_write_ms": disk_after["write_ms"] - disk_before["write_ms"],
            "disk_io_ms": disk_after["io_ms"] - disk_before["io_ms"],
            "disk_utilization": (disk_after["io_ms"] - disk_before["io_ms"]) / disk_elapsed_ms,
        }
        write_json(run_dir / "stats-delta.json", numeric_delta(before, after))
    else:
        metrics = {
            "transaction_count": len(samples), "tps": len(samples) / elapsed_seconds,
            "p50_us": None, "p95_us": None, "mean_latency_us": None,
            "elapsed_seconds": elapsed_seconds, "disk_utilization": 1.0,
            "bgwriter_buffers_clean": 0, "maxwritten_clean": 0, "buffers_alloc": 0,
            "client_backend_writes": 0, "client_backend_evictions": 0, "client_backend_reads": 0,
            "client_backend_write_time_ms": 0, "background_writer_writes": 0, "checkpointer_writes": 0,
            "total_relation_normal_writes": 0, "checkpoints_done": 0, "wal_records": 0,
            "wal_bytes": 0, "wal_fpi": 0, "disk_read_ios": 0, "disk_write_ios": 0,
            "disk_read_ms": 0, "disk_write_ms": 0, "disk_io_ms": 0,
        }
    valid = not errors and len(samples) > 0 and metrics["p95_us"] is not None and before is not None and after is not None
    run = {
        "schema": "pgkg-b03-run-v1", "run_id": run_id, "repetition": planned["repetition"],
        "workload": workload, "configuration": configuration, "interval": interval,
        "build": json.loads((args.root / "evidence/build/build.json").read_text())["binary"],
        "loaded_image": loaded_image, "base_manifest_sha256": sha256(run_dir / "base-manifest.json"),
        "script": script, "metrics": metrics, "valid": valid, "errors": errors,
        "pgbench_returncode": pgbench_result.returncode if pgbench_result is not None else None,
    }
    write_json(run_dir / "run.json", run)
    print(json.dumps({"run_id": run_id, "valid": valid, "errors": errors, "metrics": metrics}, sort_keys=True), flush=True)
    return run


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--install", type=Path, required=True)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--database", type=Path, default=PROJECT / "demo/b03-timegraph.db")
    parser.add_argument("--port", type=int, default=55433)
    parser.add_argument("--run-ids", default="", help="Optional comma-separated subset; order remains the frozen protocol order.")
    args = parser.parse_args()
    args.root = args.root.resolve()
    args.install = args.install.resolve()
    args.workdir = args.workdir.resolve()
    args.workdir.mkdir(parents=True, exist_ok=True)
    protocol = json.loads((args.root / "protocol.json").read_text(encoding="utf-8"))
    prereg = json.loads((args.root / "preregistration.json").read_text(encoding="utf-8"))
    if prereg["protocol_sha256"] != sha256(args.root / "protocol.json"):
        raise RuntimeError("protocol hash differs from preregistration")
    graph = TimeGraph(args.database)
    verification = graph.store.verify()
    if verification["head"] != prereg["head"] or verification["commits"] != prereg["commit_seq"]:
        raise RuntimeError("graph head differs from preregistration; refusing workload execution")
    selected = set(args.run_ids.split(",")) if args.run_ids else None
    unknown = selected - {item["run_id"] for item in protocol["run_order"]} if selected else set()
    if unknown:
        raise ValueError(f"unknown run ids: {sorted(unknown)}")
    base, manifest, dataset = prepare_base(args, protocol)
    results = []
    for planned in protocol["run_order"]:
        if selected is not None and planned["run_id"] not in selected:
            continue
        results.append(collect_run(args, protocol, planned, base, manifest, dataset))
    write_json(args.workdir / "last-collection.json", results)
    return 0 if all(item["valid"] for item in results) else 2


if __name__ == "__main__":
    raise SystemExit(main())
