#!/usr/bin/env python3
"""Collect semantic-first D05 evidence over a broad, frozen symbol pool."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import frida

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT))
from timegraph.core import TimeGraph  # noqa: E402

SETUP_SQL = "CREATE TABLE tg_d05(id integer PRIMARY KEY, note text NOT NULL);"
SETTINGS_QUERY = """SELECT COALESCE(json_agg(row_to_json(s)), '[]'::json) FROM (
SELECT name, setting, unit, source, sourcefile, sourceline, pending_restart,
       context, boot_val, reset_val FROM pg_catalog.pg_settings ORDER BY name) s"""
FINAL_ROWS_QUERY = "SELECT COALESCE(json_agg(row_to_json(r) ORDER BY id), '[]'::json) FROM (SELECT id, note FROM tg_d05) r"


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


def config_text(protocol: dict[str, Any], socket: Path, port: int) -> str:
    lines = []
    for key, value in protocol["fixed_configuration"].items():
        lines.append(f"{key} = '{str(value).replace(chr(39), chr(39) * 2)}'")
    lines.extend([f"unix_socket_directories = '{socket}'", f"port = {port}", "logging_collector = off"])
    return "\n".join(lines) + "\n"


def run_logged(command: list[str], stdout: Path, stderr: Path, *, input_text: str | None = None, timeout: int = 120) -> subprocess.CompletedProcess:
    with stdout.open("w") as out, stderr.open("w") as err:
        return subprocess.run(command, input=input_text, text=True, stdout=out, stderr=err, timeout=timeout)


def start_server(install: Path, data: Path, log: Path) -> None:
    subprocess.run([str(install / "bin/pg_ctl"), "-D", str(data), "-l", str(log), "-w", "-t", "60", "start"], check=True, capture_output=True, text=True, timeout=75)


def stop_server(install: Path, data: Path, log: Path) -> None:
    subprocess.run([str(install / "bin/pg_ctl"), "-D", str(data), "-l", str(log), "-w", "-t", "60", "-m", "fast", "stop"], check=True, capture_output=True, text=True, timeout=75)


def psql_json(install: Path, socket: Path, port: int, query: str) -> Any:
    result = subprocess.run([
        str(install / "bin/psql"), "-X", "-A", "-t", "-v", "ON_ERROR_STOP=1",
        "-h", str(socket), "-p", str(port), "-d", "postgres", "-c", query,
    ], check=True, capture_output=True, text=True, timeout=30)
    return json.loads(result.stdout)


class Session:
    def __init__(self, install: Path, socket: Path, port: int, directory: Path, name: str):
        self.stdout_path = directory / f"{name}.stdout"
        self.stderr_path = directory / f"{name}.stderr"
        self.out = self.stdout_path.open("w")
        self.err = self.stderr_path.open("w")
        self.process = subprocess.Popen([
            str(install / "bin/psql"), "-X", "-A", "-t", "-v", "ON_ERROR_STOP=1",
            "-h", str(socket), "-p", str(port), "-d", "postgres",
        ], stdin=subprocess.PIPE, stdout=self.out, stderr=self.err, text=True, bufsize=1)

    def send(self, sql: str) -> None:
        if self.process.stdin is None:
            raise RuntimeError("psql stdin is unavailable")
        self.process.stdin.write(sql + "\n")
        self.process.stdin.flush()

    def lines(self) -> list[str]:
        return [line.strip() for line in self.stdout_path.read_text().splitlines() if line.strip()]

    def wait_marker(self, marker: str, timeout: int = 60) -> list[str]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            lines = self.lines()
            if marker in lines:
                return lines
            if self.process.poll() is not None:
                raise RuntimeError(f"psql exited before {marker}: {self.stderr_path.read_text()}")
            time.sleep(0.03)
        raise TimeoutError(f"marker {marker} was not observed")

    def finish(self) -> int:
        if self.process.poll() is None:
            self.send("\\q")
        result = self.process.wait(timeout=30)
        self.out.close()
        self.err.close()
        return result


def backend_pid(session: Session, marker: str) -> int:
    session.send("\\set VERBOSITY verbose")
    session.send(f"SELECT pg_backend_pid();\nSELECT '{marker}';")
    lines = session.wait_marker(marker)
    numeric = [int(line) for line in lines[:lines.index(marker)] if line.isdigit()]
    if len(numeric) != 1:
        raise RuntimeError(f"could not identify backend pid from {numeric}")
    return numeric[0]


def attach_agent(binary: Path, backend_pid: int, pool: dict[str, Any]) -> dict[str, Any]:
    messages: list[dict[str, Any]] = []
    agent_errors: list[dict[str, Any]] = []
    lock = threading.Lock()
    ready = threading.Event()

    def on_message(message: dict[str, Any], data: Any) -> None:
        with lock:
            if message.get("type") == "send":
                payload = message["payload"]
                messages.append(payload)
                if payload.get("kind") == "ready":
                    ready.set()
                elif payload.get("kind") == "attach-error":
                    agent_errors.append(payload)
            else:
                agent_errors.append(message)
                messages.append(message)

    session = frida.get_local_device().attach(backend_pid)
    try:
        source = (Path(__file__).parent / "frida_agent.js").read_text(encoding="utf-8")
        source = source.replace("__MODULE_NAME__", binary.name)
        source = source.replace("__TARGETS_JSON__", json.dumps(pool["targets"], separators=(",", ":")))
        script = session.create_script(source)
        script.on("message", on_message)
        script.load()
        if not ready.wait(30):
            raise RuntimeError("broad Frida agent did not become ready")
    except Exception:
        session.detach()
        raise
    return {"session": session, "script": script, "messages": messages,
            "agent_errors": agent_errors, "lock": lock, "frida_version": frida.__version__}


def close_agent(agent: dict[str, Any], backend_running: bool) -> None:
    time.sleep(0.1)
    if backend_running:
        try:
            agent["script"].unload()
        except Exception as error:
            agent["agent_errors"].append({"type": "unload-error", "description": str(error)})
    try:
        agent["session"].detach()
    except Exception as error:
        agent["agent_errors"].append({"type": "detach-error", "description": str(error)})


def activity_sample(install: Path, socket: Path, port: int, first_pid: int, second_pid: int) -> dict[str, Any]:
    query = f"""SELECT json_build_object(
'sampled_at', clock_timestamp(),
'first_inserter', (SELECT json_build_object('pid', pid, 'state', state,
  'wait_event_type', wait_event_type, 'wait_event', wait_event, 'query', query)
  FROM pg_catalog.pg_stat_activity WHERE pid={first_pid}),
'second_inserter', (SELECT json_build_object('pid', pid, 'state', state,
  'wait_event_type', wait_event_type, 'wait_event', wait_event, 'query', query)
  FROM pg_catalog.pg_stat_activity WHERE pid={second_pid}))"""
    return psql_json(install, socket, port, query)


def wait_for_second_inserter(install: Path, socket: Path, port: int, first_pid: int, second_pid: int, run_dir: Path, second: Session) -> dict[str, Any]:
    samples = []
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        sample = activity_sample(install, socket, port, first_pid, second_pid)
        samples.append(sample)
        first = sample.get("first_inserter") or {}
        second_row = sample.get("second_inserter") or {}
        if first.get("state") == "idle in transaction" and second_row.get("state") == "active" and second_row.get("wait_event_type") == "Lock":
            result = {"guard": True, "sample": sample, "samples": samples,
                      "ordering": "second inserter lock wait observed before COMMIT was sent to first inserter"}
            write_json(run_dir / "wait-observation.json", result)
            return result
        if second.process.poll() is not None:
            break
        time.sleep(0.02)
    write_json(run_dir / "wait-samples.json", samples)
    raise TimeoutError("second inserter did not reach a lock wait")


def await_completion(second: Session, marker: str, timeout: int = 60) -> str:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if marker in second.lines():
            return "marker"
        if second.process.poll() is not None:
            return "exited"
        time.sleep(0.03)
    raise TimeoutError("second INSERT did not complete")


def parse_result(second: Session, completion: str) -> dict[str, Any]:
    stderr = second.stderr_path.read_text(encoding="utf-8")
    match = re.search(r"SQLSTATE:\s*([0-9A-Z]{5})", stderr)
    if match is None:
        match = re.search(r"^ERROR:\s*([0-9A-Z]{5})", stderr, re.MULTILINE)
    sqlstate = match.group(1) if match else None
    lines = second.lines()
    if completion == "marker":
        begin = lines.index("D05_B_INSERT_BEGIN")
        end = lines.index("D05_B_INSERT_END")
        returned = [int(line) for line in lines[begin + 1:end] if line.isdigit()]
        return {"completion": "success", "success": True, "sqlstate": None,
                "returned_ids": returned, "raw_psql_lines": lines[begin + 1:end], "stderr": stderr}
    begin = lines.index("D05_B_INSERT_BEGIN") if "D05_B_INSERT_BEGIN" in lines else len(lines)
    return {"completion": "error" if sqlstate else "exited-without-sqlstate",
            "success": False, "sqlstate": sqlstate, "returned_ids": [],
            "raw_psql_lines": lines[begin + 1:], "stderr": stderr}


def collect_run(args: argparse.Namespace, protocol: dict[str, Any], planned: dict[str, Any], pool: dict[str, Any]) -> dict[str, Any]:
    run_id = planned["run_id"]
    workload = planned["workload"]
    spec = protocol["workloads"][workload]
    install = args.install
    binary = install / "bin/postgres"
    binary_sha = sha256(binary)
    runs_dir = getattr(args, "runs_dir", args.root / "evidence/runs")
    run_dir = runs_dir / run_id
    if run_dir.exists():
        raise RuntimeError(f"refusing to overwrite an existing observation: {run_dir}")
    run_dir.mkdir(parents=True)
    data = args.workdir / f"data-{run_id}"
    socket = args.workdir / f"socket-{run_id}"
    socket.mkdir()
    setup_sql = SETUP_SQL + ("\n" + spec["initial_sql"] if spec["initial_sql"] else "") + "\n"
    (run_dir / "setup.sql").write_text(setup_sql, encoding="utf-8")
    (run_dir / "second-insert.sql").write_text(spec["second_insert_sql"] + "\n", encoding="utf-8")

    errors: list[str] = []
    first = second = None
    agent = None
    started = False
    setup_returncode = None
    first_returncode = second_returncode = None
    loaded_image: dict[str, Any] = {}
    result = final_rows = None
    wait_guard = False
    completed_before_first_commit = False
    first_commit_sent = False
    completion = None
    interval = {"started_at": None, "ended_at": None}
    second_pid = None
    try:
        initdb = run_logged([str(install / "bin/initdb"), "-D", str(data), "--no-locale", "-E", "UTF8", "-A", "trust"], run_dir / "initdb.stdout", run_dir / "initdb.stderr")
        if initdb.returncode:
            raise RuntimeError("initdb failed")
        config = config_text(protocol, socket, args.port)
        (data / "postgresql.conf").write_text(config, encoding="utf-8")
        (run_dir / "postgresql.conf").write_text(config, encoding="utf-8")
        start_server(install, data, run_dir / "server.log")
        started = True
        postmaster_pid = int((data / "postmaster.pid").read_text().splitlines()[0])
        exe = Path(f"/proc/{postmaster_pid}/exe")
        loaded_image = {"postmaster_pid": postmaster_pid, "exe_link": os.readlink(exe),
                        "exe_sha256": sha256(exe), "packaged_sha256": binary_sha}
        write_json(run_dir / "loaded-image.json", loaded_image)
        if loaded_image["exe_sha256"] != binary_sha:
            raise RuntimeError("loaded postmaster differs from the preregistered executable")
        write_json(run_dir / "pg_settings-before.json", psql_json(install, socket, args.port, SETTINGS_QUERY))
        setup = run_logged([str(install / "bin/psql"), "-X", "-v", "ON_ERROR_STOP=1", "-h", str(socket), "-p", str(args.port), "-d", "postgres"], run_dir / "setup.stdout", run_dir / "setup.stderr", input_text=setup_sql)
        setup_returncode = setup.returncode
        if setup.returncode:
            raise RuntimeError("setup failed")

        second = Session(install, socket, args.port, run_dir, "second-inserter")
        second_pid = backend_pid(second, "D05_B_READY")
        agent = attach_agent(binary, second_pid, pool)
        if spec["first_insert_sql"] is not None:
            first = Session(install, socket, args.port, run_dir, "first-inserter")
            first_pid = backend_pid(first, "D05_A_READY")
            first.send("BEGIN;")
            first.send(spec["first_insert_sql"])
            first.send("SELECT 'D05_A_HOLDING';")
            first.wait_marker("D05_A_HOLDING")
        second.send("SELECT 'D05_B_INSERT_BEGIN';")
        interval["started_at"] = utc_now()
        second.send(spec["second_insert_sql"])
        second.send("SELECT 'D05_B_INSERT_END';")
        if workload == "concurrent-unique":
            wait_for_second_inserter(install, socket, args.port, first_pid, second_pid, run_dir, second)
            wait_guard = True
            first.send("COMMIT;")
            first_commit_sent = True
            first.send("SELECT 'D05_A_COMMITTED';")
            completion = await_completion(second, "D05_B_INSERT_END")
            first.wait_marker("D05_A_COMMITTED")
        else:
            completion = await_completion(second, "D05_B_INSERT_END")
            completed_before_first_commit = spec["first_insert_sql"] is not None
            if spec["first_insert_sql"] is not None:
                first.send("COMMIT;")
                first_commit_sent = True
                first.send("SELECT 'D05_A_COMMITTED';")
                first.wait_marker("D05_A_COMMITTED")
        interval["ended_at"] = utc_now()
        result = parse_result(second, completion)
        final_rows = psql_json(install, socket, args.port, FINAL_ROWS_QUERY)
        write_json(run_dir / "final-rows.json", final_rows)
        write_json(run_dir / "pg_settings-after.json", psql_json(install, socket, args.port, SETTINGS_QUERY))
    except Exception as error:
        errors.append(f"{type(error).__name__}: {error}")
        interval["ended_at"] = interval["ended_at"] or utc_now()
    finally:
        if first is not None and not first_commit_sent:
            try:
                first.send("ROLLBACK;")
                first.send("SELECT 'D05_A_ABORTED';")
                first.wait_marker("D05_A_ABORTED", timeout=10)
            except Exception as error:
                errors.append(f"first-inserter cleanup: {type(error).__name__}: {error}")
        if agent is not None:
            close_agent(agent, second is not None and second.process.poll() is None)
        for name, session in (("second", second), ("first", first)):
            if session is None:
                continue
            try:
                returncode = session.finish()
                if name == "second":
                    second_returncode = returncode
                else:
                    first_returncode = returncode
            except Exception as error:
                errors.append(f"{name}-inserter finish: {type(error).__name__}: {error}")
                session.process.kill()
                session.process.wait(timeout=10)
                session.out.close()
                session.err.close()
        if started:
            try:
                stop_server(install, data, run_dir / "server.log")
            except Exception as error:
                errors.append(f"stop: {type(error).__name__}: {error}")
        shutil.rmtree(socket, ignore_errors=True)
        shutil.rmtree(data, ignore_errors=True)

    if result is None and second is not None and completion is not None:
        try:
            result = parse_result(second, completion)
        except Exception as error:
            errors.append(f"result parse: {type(error).__name__}: {error}")
    messages = []
    agent_errors = []
    trace = {"backend_pid": second_pid, "candidate_count": pool["target_count"], "attached_count": 0,
             "entry_count": 0, "leave_count": 0, "ready": False, "whole_system_trace": False}
    if agent is not None:
        with agent["lock"]:
            messages = list(agent["messages"])
            agent_errors = list(agent["agent_errors"])
        write_json(run_dir / "frida-messages.json", messages)
        entries = [item for item in messages if item.get("kind") == "enter"]
        leaves = [item for item in messages if item.get("kind") == "leave"]
        ready = next((item for item in messages if item.get("kind") == "ready"), {})
        counts = {}
        for item in entries:
            counts[item["target"]] = counts.get(item["target"], 0) + 1
        trace.update({"attached_count": ready.get("attached", 0), "entry_count": len(entries),
                      "leave_count": len(leaves), "ready": bool(ready),
                      "target_entry_counts": dict(sorted(counts.items())), "agent_errors": agent_errors,
                      "frida_version": agent["frida_version"],
                      "raw_messages": {"path": "frida-messages.json", "sha256": sha256(run_dir / "frida-messages.json")}})
    ordering_valid = True
    if workload == "concurrent-unique":
        ordering_valid = wait_guard and first_commit_sent and not completed_before_first_commit
    elif workload == "concurrent-distinct":
        ordering_valid = completed_before_first_commit and first_commit_sent
    checks = {
        "no_collection_errors": not errors,
        "setup_succeeded": setup_returncode == 0,
        "loaded_binary_matches": bool(loaded_image) and loaded_image.get("exe_sha256") == binary_sha,
        "sql_result_observed": bool(result) and (result["success"] or result["sqlstate"] is not None),
        "final_rows_observed": isinstance(final_rows, list),
        "observer_ready": trace["ready"],
        "all_candidates_attached": trace["attached_count"] == pool["target_count"],
        "no_agent_errors": not agent_errors,
        "causal_ordering_valid": ordering_valid,
        "first_inserter_succeeded": first_returncode == 0 if spec["first_insert_sql"] is not None else True,
    }
    valid = all(checks.values())
    run = {
        "schema": "pgkg-d05-run-v1", "run_id": run_id, "build_name": planned["build"], "workload": workload,
        "source_commit": protocol["source"]["commit"], "build": {"sha256": binary_sha, "build_id": pool["build_id"]},
        "loaded_image": loaded_image, "interval": interval, "second_insert": spec["second_insert_sql"],
        "result": result, "second_returncode": second_returncode, "final_rows": final_rows,
        "wait_guard": wait_guard, "completed_before_first_commit": completed_before_first_commit,
        "first_commit_sent": first_commit_sent, "trace": trace,
        "valid": valid, "validity_checks": checks, "errors": errors,
        "scope": "One fresh cluster and one broadly observed second backend; no whole-system trace or necessity claim.",
    }
    write_json(run_dir / "run.json", run)
    print(json.dumps({"run_id": run_id, "valid": valid, "result": result, "final_rows": final_rows,
                      "entries": trace["entry_count"], "active_targets": len(trace.get("target_entry_counts", {})),
                      "errors": errors}, ensure_ascii=False, sort_keys=True), flush=True)
    return run


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--install", type=Path, required=True)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--database", type=Path, default=PROJECT / "demo/d05-timegraph.db")
    parser.add_argument("--port", type=int, default=55439)
    args = parser.parse_args()
    args.root = args.root.resolve()
    args.install = args.install.resolve()
    args.workdir = args.workdir.resolve()
    args.workdir.mkdir(parents=True, exist_ok=True)
    protocol = json.loads((args.root / "protocol.json").read_text(encoding="utf-8"))
    prereg = json.loads((args.root / "preregistration.json").read_text(encoding="utf-8"))
    pool = json.loads((args.root / "symbol_pool.json").read_text(encoding="utf-8"))
    if prereg["protocol_sha256"] != sha256(args.root / "protocol.json") or prereg["symbol_pool_sha256"] != sha256(args.root / "symbol_pool.json"):
        raise RuntimeError("protocol or symbol pool differs from preregistration")
    if sha256(args.install / "bin/postgres") != prereg["build"]["binary_sha256"]:
        raise RuntimeError("intact binary differs from preregistration")
    graph = TimeGraph(args.database)
    verification = graph.store.verify()
    if verification["head"] != prereg["head"] or verification["commits"] != prereg["commit_seq"]:
        raise RuntimeError("graph head differs from preregistration; refusing workload execution")
    results = [collect_run(args, protocol, planned, pool) for planned in protocol["run_order"]]
    write_json(args.workdir / "last-collection.json", results)
    return 0 if all(item["valid"] for item in results) else 2


if __name__ == "__main__":
    raise SystemExit(main())
