#!/usr/bin/env python3
"""Collect bounded Frida execution evidence from one PostgreSQL backend."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import threading
import time
from pathlib import Path

import frida
from elftools.elf.elffile import ELFFile


SETUP_SQL = """
DROP TABLE IF EXISTS tg_gin_b02;
CREATE TABLE tg_gin_b02(id integer PRIMARY KEY, doc tsvector);
INSERT INTO tg_gin_b02
SELECT i, to_tsvector('simple', 'common k' || (i % 64)::text || ' k' || (i % 127)::text)
FROM generate_series(1, 3000) AS i;
CREATE INDEX tg_gin_b02_doc ON tg_gin_b02 USING gin(doc);
"""

MUTATE_SQL = """
DELETE FROM tg_gin_b02 WHERE id % 5 = 0;
INSERT INTO tg_gin_b02
SELECT i, to_tsvector('simple', 'common k' || (i % 64)::text || ' k' || (i % 127)::text)
FROM generate_series(3001, 3600) AS i;
"""

ADD_ONLY_LARGE_SQL = """
INSERT INTO tg_gin_b02
SELECT i, to_tsvector('simple', 'common k' || (i % 64)::text || ' k' || (i % 127)::text)
FROM generate_series(3001, 6000) AS i;
"""

ADD_ONLY_SMALL_SQL = """
INSERT INTO tg_gin_b02
SELECT i, to_tsvector('simple', 'common k' || (i % 64)::text || ' k' || (i % 127)::text)
FROM generate_series(3001, 3010) AS i;
"""

TARGET = "computeLeafRecompressWALData"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def binary_identity(path: Path) -> tuple[dict, int, int]:
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        if elf.header.e_type != "ET_DYN":
            raise RuntimeError("postgres must be a PIE ET_DYN executable")
        build_id = None
        for section in elf.iter_sections():
            if section.header.sh_type != "SHT_NOTE":
                continue
            for note in section.iter_notes():
                if note.n_type == "NT_GNU_BUILD_ID":
                    build_id = note.n_desc
        symbol = elf.get_section_by_name(".symtab").get_symbol_by_name(TARGET)[0]
        identity = {
            "path": str(path),
            "sha256": sha256(path),
            "build_id": build_id,
            "elf_type": elf.header.e_type,
            "machine": elf.header.e_machine,
        }
        return identity, symbol.entry.st_value, symbol.entry.st_size


def write_relation_state_sql(path: Path) -> str:
    # psql \g writes the unaligned result directly. COPY TO would apply
    # PostgreSQL text escaping on top of JSON and corrupt embedded quotes.
    return f"""SELECT json_agg(row_to_json(s)) FROM (
  SELECT c.relname, c.relpersistence, c.reloptions, am.amname,
         pg_relation_size(c.oid) AS relation_size
  FROM pg_catalog.pg_class c
  JOIN pg_catalog.pg_am am ON am.oid = c.relam
  WHERE c.relname = 'tg_gin_b02_doc'
) AS s
\\g {path}
"""


def write_settings_sql(path: Path) -> str:
    return f"""SELECT json_agg(row_to_json(s)) FROM (
  SELECT name, setting, source, sourcefile, sourceline,
         pending_restart, context, boot_val, reset_val
  FROM pg_catalog.pg_settings ORDER BY name
) AS s
\\g {path}
"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--install", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--port", type=int, default=55432)
    parser.add_argument(
        "--workload",
        choices=("mixed", "add-only-large", "add-only-small"),
        default="mixed",
    )
    args = parser.parse_args()
    evidence = args.evidence.resolve()
    evidence.mkdir(parents=True, exist_ok=True)
    binary = args.install / "bin/postgres"
    identity, target_rva, function_size = binary_identity(binary)
    commit = subprocess.check_output(
        ["git", "-C", str(args.source), "rev-parse", "HEAD"], text=True
    ).strip()
    psql = [str(args.install / "bin/psql"), "-h", str(args.socket), "-p", str(args.port),
            "-d", "postgres", "-X", "-v", "ON_ERROR_STOP=1", "-At"]
    setup = subprocess.run(
        psql, input=SETUP_SQL, text=True, capture_output=True, timeout=180
    )
    (evidence / "setup.stdout").write_text(setup.stdout)
    (evidence / "setup.stderr").write_text(setup.stderr)
    (evidence / "setup.sql").write_text(SETUP_SQL)
    if setup.returncode:
        raise RuntimeError(f"setup failed: {setup.stderr}")

    stdout_path = evidence / "backend.stdout"
    stderr_path = evidence / "backend.stderr"
    with stdout_path.open("w") as stdout, stderr_path.open("w") as stderr:
        process = subprocess.Popen(
            psql, stdin=subprocess.PIPE, stdout=stdout, stderr=stderr, text=True
        )
        session = None
        try:
            process.stdin.write("SELECT pg_backend_pid();\n")
            process.stdin.write(write_settings_sql(evidence / "pg_settings-before.json"))
            process.stdin.write(write_relation_state_sql(evidence / "relation-state.json"))
            process.stdin.flush()
            deadline = time.monotonic() + 30
            backend_pid = None
            while time.monotonic() < deadline:
                lines = stdout_path.read_text().splitlines()
                numeric = [line.strip() for line in lines if line.strip().isdigit()]
                if (numeric and (evidence / "pg_settings-before.json").exists()
                        and (evidence / "relation-state.json").exists()):
                    backend_pid = int(numeric[0])
                    break
                if process.poll() is not None:
                    raise RuntimeError(f"psql exited early: {stderr_path.read_text()}")
                time.sleep(0.05)
            if backend_pid is None:
                raise RuntimeError("backend pid was not observed")

            messages: list[dict] = []
            lock = threading.Lock()
            ready = threading.Event()
            agent_errors: list[dict] = []

            def on_message(message, data):
                with lock:
                    if message.get("type") == "send":
                        payload = message["payload"]
                        messages.append(payload)
                        if payload.get("kind") == "ready":
                            ready.set()
                    else:
                        agent_errors.append(message)
                        messages.append(message)

            session = frida.get_local_device().attach(backend_pid)
            template = (Path(__file__).parent / "frida_backend_agent.js").read_text()
            source = template.replace("__MODULE_NAME__", binary.name)
            source = source.replace("__TARGET_RVA__", str(target_rva))
            source = source.replace("__FUNCTION_SIZE__", str(function_size))
            script = session.create_script(source)
            script.on("message", on_message)
            script.load()
            if not ready.wait(20):
                raise RuntimeError("Frida agent did not become ready")

            mutation = {
                "mixed": MUTATE_SQL,
                "add-only-large": ADD_ONLY_LARGE_SQL,
                "add-only-small": ADD_ONLY_SMALL_SQL,
            }[args.workload]
            process.stdin.write(mutation)
            process.stdin.write("VACUUM tg_gin_b02;\n")
            process.stdin.write(write_settings_sql(evidence / "pg_settings-after.json"))
            process.stdin.write("SELECT 'B02_DONE';\n\\q\n")
            process.stdin.flush()
            returncode = process.wait(timeout=180)
            if returncode:
                raise RuntimeError(f"backend SQL failed: {stderr_path.read_text()}")
            time.sleep(0.5)
        finally:
            if process.poll() is None:
                process.kill()
            if session is not None:
                try:
                    session.detach()
                except frida.InvalidOperationError:
                    pass

    raw_path = evidence / "backend-messages.json"
    raw_path.write_text(json.dumps(messages, indent=2, sort_keys=True))
    auxiliary_evidence = (
        "setup.sql",
        "pg_settings-before.json",
        "pg_settings-after.json",
        "relation-state.json",
    )
    evidence_hashes = {
        name: sha256(evidence / name) for name in auxiliary_evidence
    }
    # Parse every JSON artifact now: a trace with corrupt configuration evidence
    # must not be reported as a successful collection.
    for name in auxiliary_evidence:
        if name.endswith(".json"):
            json.loads((evidence / name).read_text(encoding="utf-8"))
    ready_messages = [item for item in messages if item.get("kind") == "ready"]
    enters = [item for item in messages if item.get("kind") == "enter"]
    leaves = [item for item in messages if item.get("kind") == "leave"]
    runs = []
    for enter in enters:
        run_id = enter["runId"]
        blocks = [
            block
            for item in messages
            if item.get("kind") == "blocks" and item.get("runId") == run_id
            for block in item["blocks"]
        ]
        for sequence, block in enumerate(blocks):
            block["sequence"] = sequence
        runs.append({
            "run_id": run_id,
            "thread_id": enter["threadId"],
            "leaf": enter["leaf"],
            "entered": True,
            "left": any(item.get("runId") == run_id for item in leaves),
            "ordered_blocks": blocks,
        })
    result = {
        "schema": "pgkg-b02-runtime-v1",
        "source": {"commit": commit, "repository": "https://github.com/postgres/postgres.git"},
        "build": identity,
        "target": {"name": TARGET, "rva": target_rva, "size": function_size},
        "observer": {
            "kind": "Frida Stalker",
            "version": frida.__version__,
            "scope": "one backend thread; blocks inside target function only",
            "compile_events_used": False,
            "whole_system_trace": False,
        },
        "module": ready_messages[0]["module"] if ready_messages else None,
        "backend_pid": backend_pid,
        "entry_count": len(enters),
        "leave_count": len(leaves),
        "agent_errors": agent_errors,
        "raw_messages": {"path": raw_path.name, "sha256": sha256(raw_path)},
        "evidence_sha256": evidence_hashes,
        "runs": runs,
        "sql": {
            "setup": "setup.sql",
            "mutation": mutation,
            "workload": f"VACUUM tg_gin_b02; variant={args.workload}",
            "settings_before": "pg_settings-before.json",
            "settings_after": "pg_settings-after.json",
            "relation_state": "relation-state.json",
        },
        "limitations": [
            "Function entry and observed blocks do not by themselves prove the ADDITEMS-to-REPLACE branch.",
            "Stalker observation is local to the selected backend and target function.",
            "No whole-system, multi-backend or shared-library execution claim is made.",
        ],
    }
    output = evidence / "runtime.json"
    output.write_text(json.dumps(result, indent=2, sort_keys=True))
    print(json.dumps({
        "runtime": str(output),
        "entries": len(enters),
        "runs": [{"blocks": len(run["ordered_blocks"]), "left": run["left"]} for run in runs],
        "agent_errors": len(agent_errors),
    }, indent=2))
    if agent_errors or not enters or any(not run["ordered_blocks"] for run in runs):
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
