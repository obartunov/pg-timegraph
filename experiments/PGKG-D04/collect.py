#!/usr/bin/env python3
"""Collect D04 activation, concurrency and semantic evidence from exact builds."""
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
from elftools.elf.elffile import ELFFile

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT))
from timegraph.core import TimeGraph  # noqa: E402

TARGET = "EvalPlanQual"
SETUP_SQL = """CREATE TABLE tg_d04(id integer PRIMARY KEY, eligible boolean NOT NULL, v integer NOT NULL);
INSERT INTO tg_d04 VALUES (1, true, 0);
"""
SETTINGS_QUERY = """SELECT COALESCE(json_agg(row_to_json(s)), '[]'::json) FROM (
SELECT name, setting, unit, source, sourcefile, sourceline, pending_restart,
       context, boot_val, reset_val FROM pg_catalog.pg_settings ORDER BY name) s"""
FINAL_ROW_QUERY = """SELECT json_build_object(
'id', id, 'eligible', eligible, 'v', v) FROM tg_d04 WHERE id=1"""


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


def binary_identity(path: Path) -> tuple[dict[str, Any], int]:
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        if elf.header.e_type != "ET_DYN":
            raise RuntimeError("postgres must be a PIE ET_DYN executable")
        build_id = None
        for section in elf.iter_sections():
            if section.header.sh_type == "SHT_NOTE":
                for note in section.iter_notes():
                    if note.n_type == "NT_GNU_BUILD_ID":
                        build_id = note.n_desc
        symbol = elf.get_section_by_name(".symtab").get_symbol_by_name(TARGET)[0]
        return {
            "sha256": sha256(path), "build_id": build_id,
            "elf_type": elf.header.e_type, "machine": elf.header.e_machine,
        }, symbol.entry.st_value


def config_text(protocol: dict[str, Any], socket: Path, port: int) -> str:
    lines = []
    for key, value in protocol["fixed_configuration"].items():
        escaped = str(value).replace("'", "''")
        lines.append(f"{key} = '{escaped}'")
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
        assert self.process.stdin is not None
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
            time.sleep(0.05)
        raise TimeoutError(f"marker {marker} was not observed")

    def finish(self) -> int:
        if self.process.poll() is None:
            self.send("\\q")
        result = self.process.wait(timeout=30)
        self.out.close()
        self.err.close()
        return result


def attach_agent(binary: Path, backend_pid: int) -> dict[str, Any]:
    identity, target_rva = binary_identity(binary)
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
                elif payload.get("kind") == "error":
                    agent_errors.append(payload)
            else:
                agent_errors.append(message)
                messages.append(message)

    session = frida.get_local_device().attach(backend_pid)
    try:
        template = (Path(__file__).parent / "frida_agent.js").read_text(encoding="utf-8")
        source = template.replace("__MODULE_NAME__", binary.name)
        source = source.replace("__TARGET_RVA__", str(target_rva))
        source = source.replace("__TARGET_NAME__", TARGET)
        script = session.create_script(source)
        script.on("message", on_message)
        script.load()
        if not ready.wait(20):
            raise RuntimeError("Frida agent did not become ready")
    except Exception:
        session.detach()
        raise
    return {
        "session": session, "script": script, "messages": messages,
        "agent_errors": agent_errors, "lock": lock, "identity": identity,
        "target_rva": target_rva, "frida_version": frida.__version__,
    }


def close_agent(agent: dict[str, Any]) -> None:
    time.sleep(0.2)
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
'first_updater', (SELECT json_build_object('pid', pid, 'state', state,
  'wait_event_type', wait_event_type, 'wait_event', wait_event, 'query', query)
  FROM pg_catalog.pg_stat_activity WHERE pid={first_pid}),
'second_updater', (SELECT json_build_object('pid', pid, 'state', state,
  'wait_event_type', wait_event_type, 'wait_event', wait_event, 'query', query)
  FROM pg_catalog.pg_stat_activity WHERE pid={second_pid}))"""
    return psql_json(install, socket, port, query)


def wait_for_second_updater(
    install: Path, socket: Path, port: int, first_pid: int, second_pid: int,
    run_dir: Path, second: Session,
) -> dict[str, Any]:
    samples = []
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        sample = activity_sample(install, socket, port, first_pid, second_pid)
        samples.append(sample)
        first = sample.get("first_updater") or {}
        second_row = sample.get("second_updater") or {}
        waiting = (
            first.get("state") == "idle in transaction"
            and second_row.get("state") == "active"
            and second_row.get("wait_event_type") == "Lock"
            and second_row.get("wait_event") == "transactionid"
        )
        if waiting:
            result = {
                "guard": True, "sample": sample, "samples": samples,
                "ordering": "second updater lock wait observed before COMMIT was sent to first updater",
            }
            write_json(run_dir / "wait-observation.json", result)
            return result
        if second.process.poll() is not None:
            break
        time.sleep(0.02)
    write_json(run_dir / "wait-samples.json", samples)
    raise TimeoutError("second updater did not reach the required transactionid lock wait")


def parse_update_result(lines: list[str]) -> dict[str, Any]:
    begin = [index for index, line in enumerate(lines) if line == "D04_B_UPDATE_BEGIN"]
    end = [index for index, line in enumerate(lines) if line == "D04_B_UPDATE_END"]
    if len(begin) != 1 or len(end) != 1 or begin[0] >= end[0]:
        raise ValueError("second UPDATE markers are missing or ambiguous")
    raw = lines[begin[0] + 1:end[0]]
    values = [int(line) for line in raw if re.fullmatch(r"-?\d+", line)]
    return {"returned_v": values, "returned_row_count": len(values), "raw_psql_lines": raw}


def backend_pid(session: Session, marker: str) -> int:
    session.send(f"SELECT pg_backend_pid();\nSELECT '{marker}';")
    lines = session.wait_marker(marker)
    numeric = [int(line) for line in lines[:lines.index(marker)] if line.isdigit()]
    if len(numeric) != 1:
        raise RuntimeError(f"could not identify backend pid from {numeric}")
    return numeric[0]


def collect_run(args: argparse.Namespace, protocol: dict[str, Any], planned: dict[str, Any]) -> dict[str, Any]:
    run_id = planned["run_id"]
    build_name = planned["build"]
    workload = planned["workload"]
    workload_spec = protocol["workloads"][workload]
    install = args.intact_install if build_name == "intact" else args.mutant_install
    binary = install / "bin/postgres"
    identity, target_rva = binary_identity(binary)
    run_dir = args.root / "evidence/runs" / run_id
    if run_dir.exists():
        raise RuntimeError(f"refusing to overwrite an existing observation: {run_dir}")
    run_dir.mkdir(parents=True)
    data = args.workdir / f"data-{run_id}"
    socket = args.workdir / f"socket-{run_id}"
    socket.mkdir()
    (run_dir / "setup.sql").write_text(SETUP_SQL, encoding="utf-8")
    (run_dir / "second-update.sql").write_text(workload_spec["second_update"] + "\n", encoding="utf-8")

    errors: list[str] = []
    first = second = None
    agent = None
    started = False
    first_commit_sent = False
    setup_returncode = None
    first_returncode = second_returncode = None
    loaded_image: dict[str, Any] = {}
    result = final_row = None
    wait_guard = False
    interval = {"started_at": None, "ended_at": None}
    try:
        initdb = run_logged([
            str(install / "bin/initdb"), "-D", str(data), "--no-locale", "-E", "UTF8", "-A", "trust",
        ], run_dir / "initdb.stdout", run_dir / "initdb.stderr")
        if initdb.returncode:
            raise RuntimeError("initdb failed")
        config = config_text(protocol, socket, args.port)
        (data / "postgresql.conf").write_text(config, encoding="utf-8")
        (run_dir / "postgresql.conf").write_text(config, encoding="utf-8")
        start_server(install, data, run_dir / "server.log")
        started = True
        postmaster_pid = int((data / "postmaster.pid").read_text().splitlines()[0])
        exe = Path(f"/proc/{postmaster_pid}/exe")
        loaded_image = {
            "postmaster_pid": postmaster_pid, "exe_link": os.readlink(exe),
            "exe_sha256": sha256(exe), "packaged_sha256": identity["sha256"],
        }
        write_json(run_dir / "loaded-image.json", loaded_image)
        if loaded_image["exe_sha256"] != identity["sha256"]:
            raise RuntimeError("loaded postmaster differs from the selected executable")
        write_json(run_dir / "pg_settings-before.json", psql_json(install, socket, args.port, SETTINGS_QUERY))
        setup = run_logged([
            str(install / "bin/psql"), "-X", "-v", "ON_ERROR_STOP=1", "-h", str(socket),
            "-p", str(args.port), "-d", "postgres",
        ], run_dir / "setup.stdout", run_dir / "setup.stderr", input_text=SETUP_SQL)
        setup_returncode = setup.returncode
        if setup.returncode:
            raise RuntimeError("setup failed")

        second = Session(install, socket, args.port, run_dir, "second-updater")
        second_pid = backend_pid(second, "D04_B_READY")
        agent = attach_agent(binary, second_pid)
        if workload_spec["first_updater"] is not None:
            first = Session(install, socket, args.port, run_dir, "first-updater")
            first_pid = backend_pid(first, "D04_A_READY")
            first.send("BEGIN;")
            first.send(workload_spec["first_update_sql"])
            first.send("SELECT 'D04_A_HOLDING';")
            first.wait_marker("D04_A_HOLDING")
            second.send("SELECT 'D04_B_UPDATE_BEGIN';")
            interval["started_at"] = utc_now()
            second.send(workload_spec["second_update"])
            second.send("SELECT 'D04_B_UPDATE_END';")
            wait_for_second_updater(install, socket, args.port, first_pid, second_pid, run_dir, second)
            wait_guard = True
            first.send("COMMIT;")
            first_commit_sent = True
            first.send("SELECT 'D04_A_COMMITTED';")
            first.wait_marker("D04_A_COMMITTED")
        else:
            second.send("SELECT 'D04_B_UPDATE_BEGIN';")
            interval["started_at"] = utc_now()
            second.send(workload_spec["second_update"])
            second.send("SELECT 'D04_B_UPDATE_END';")
        second.wait_marker("D04_B_UPDATE_END")
        interval["ended_at"] = utc_now()
        result = parse_update_result(second.lines())
        final_row = psql_json(install, socket, args.port, FINAL_ROW_QUERY)
        write_json(run_dir / "final-row.json", final_row)
        write_json(run_dir / "pg_settings-after.json", psql_json(install, socket, args.port, SETTINGS_QUERY))
    except Exception as error:
        errors.append(f"{type(error).__name__}: {error}")
        interval["ended_at"] = interval["ended_at"] or utc_now()
    finally:
        if first is not None and not first_commit_sent:
            try:
                first.send("ROLLBACK;")
                first.send("SELECT 'D04_A_ABORTED';")
                first.wait_marker("D04_A_ABORTED", timeout=10)
            except Exception as error:
                errors.append(f"first-updater cleanup: {type(error).__name__}: {error}")
        if agent is not None:
            close_agent(agent)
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
                errors.append(f"{name}-updater finish: {type(error).__name__}: {error}")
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

    if result is None and second is not None:
        try:
            result = parse_update_result(second.lines())
        except Exception as error:
            errors.append(f"result parse: {type(error).__name__}: {error}")
    messages = []
    agent_errors = []
    trace = {
        "target": TARGET, "target_rva": target_rva, "backend_pid": None,
        "entry_count": 0, "leave_count": 0, "ready": False,
        "observer": "Frida Interceptor entry/exit in the second updater backend only",
        "whole_system_trace": False,
    }
    if agent is not None:
        with agent["lock"]:
            messages = list(agent["messages"])
            agent_errors = list(agent["agent_errors"])
        write_json(run_dir / "frida-messages.json", messages)
        entries = [item for item in messages if item.get("kind") == "enter" and item.get("target") == TARGET]
        leaves = [item for item in messages if item.get("kind") == "leave" and item.get("target") == TARGET]
        trace.update({
            "backend_pid": second_pid,
            "entry_count": len(entries), "leave_count": len(leaves),
            "ready": any(item.get("kind") == "ready" for item in messages),
            "agent_errors": agent_errors, "frida_version": agent["frida_version"],
            "raw_messages": {"path": "frida-messages.json", "sha256": sha256(run_dir / "frida-messages.json")},
        })
    checks = {
        "no_collection_errors": not errors,
        "setup_succeeded": setup_returncode == 0,
        "loaded_binary_matches": bool(loaded_image) and loaded_image.get("exe_sha256") == identity["sha256"],
        "second_updater_succeeded": second_returncode == 0,
        "update_result_parsed": result is not None,
        "final_row_observed": isinstance(final_row, dict) and final_row.get("id") == 1,
        "frida_ready": trace["ready"],
        "no_agent_errors": not agent_errors,
        "balanced_target_events": trace["entry_count"] == trace["leave_count"],
        "concurrency_guard": wait_guard and first_commit_sent if workload_spec["first_updater"] is not None else True,
        "first_updater_succeeded": first_returncode == 0 if workload_spec["first_updater"] is not None else True,
    }
    valid = all(checks.values())
    run = {
        "schema": "pgkg-d04-run-v1", "run_id": run_id, "build_name": build_name,
        "workload": workload, "source_commit": protocol["source"]["commit"],
        "build": identity, "loaded_image": loaded_image, "interval": interval,
        "second_update": workload_spec["second_update"], "result": result,
        "final_row": final_row, "trace": trace, "wait_guard": wait_guard,
        "first_commit_sent_after_wait_guard": first_commit_sent,
        "valid": valid, "validity_checks": checks, "errors": errors,
        "scope": "One fresh cluster per run; activation and SQL semantics are observations, not universal proofs.",
    }
    write_json(run_dir / "run.json", run)
    print(json.dumps({
        "run_id": run_id, "valid": valid, "returned_v": result["returned_v"] if result else None,
        "final_row": final_row, "epq_entries": trace["entry_count"], "errors": errors,
    }, ensure_ascii=False, sort_keys=True), flush=True)
    return run


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--intact-install", type=Path, required=True)
    parser.add_argument("--mutant-install", type=Path, required=True)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--database", type=Path, default=PROJECT / "demo/d04-timegraph.db")
    parser.add_argument("--port", type=int, default=55434)
    parser.add_argument("--run-ids", default="", help="Optional comma-separated subset; frozen order is retained.")
    args = parser.parse_args()
    args.root = args.root.resolve()
    args.intact_install = args.intact_install.resolve()
    args.mutant_install = args.mutant_install.resolve()
    args.workdir = args.workdir.resolve()
    args.workdir.mkdir(parents=True, exist_ok=True)
    protocol = json.loads((args.root / "protocol.json").read_text(encoding="utf-8"))
    prereg = json.loads((args.root / "preregistration.json").read_text(encoding="utf-8"))
    if prereg["protocol_sha256"] != sha256(args.root / "protocol.json"):
        raise RuntimeError("protocol hash differs from preregistration")
    registration_path = args.root / "collection-registration.json"
    registration = json.loads(registration_path.read_text(encoding="utf-8")) if registration_path.is_file() else prereg
    graph = TimeGraph(args.database)
    verification = graph.store.verify()
    if verification["head"] != registration["head"] or verification["commits"] != registration["commit_seq"]:
        raise RuntimeError("graph head differs from the registered harness state; refusing workload execution")
    for build_name, install in (("intact", args.intact_install), ("mutant", args.mutant_install)):
        actual = sha256(install / "bin/postgres")
        if actual != prereg["builds"][build_name]["binary_sha256"]:
            raise RuntimeError(f"{build_name} binary differs from preregistration")
    selected = set(args.run_ids.split(",")) if args.run_ids else None
    known = {item["run_id"] for item in protocol["run_order"]}
    if selected is not None and selected - known:
        raise ValueError(f"unknown run ids: {sorted(selected - known)}")
    results = [
        collect_run(args, protocol, planned) for planned in protocol["run_order"]
        if selected is None or planned["run_id"] in selected
    ]
    write_json(args.workdir / "last-collection.json", results)
    return 0 if all(item["valid"] for item in results) else 2


if __name__ == "__main__":
    raise SystemExit(main())
