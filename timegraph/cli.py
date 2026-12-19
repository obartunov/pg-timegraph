"""Command-line interface for the TimeGraph reference backend."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .adapters.pgkg_b01 import import_pgkg_b01, verify_pgkg_b01_evidence
from .adapters.pgkg_b02 import import_pgkg_b02, verify_pgkg_b02_evidence
from .adapters.postgresql import configuration_artifact_from_file, configuration_from_json
from .core import TimeGraph
from .store import StoreError


def _print(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True))


def _write(path: str | None, content: str) -> None:
    if path:
        Path(path).write_text(content, encoding="utf-8")
    else:
        print(content, end="")


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(prog="timegraph")
    sub = result.add_subparsers(dest="command", required=True)

    for name in ("summary", "verify"):
        command = sub.add_parser(name)
        command.add_argument("database")
        if name == "verify":
            command.add_argument("--evidence-root")
            command.add_argument("--b02-evidence-root")

    command = sub.add_parser("import-pgkg")
    command.add_argument("database")
    command.add_argument("root")

    command = sub.add_parser("import-pgkg-b02")
    command.add_argument("database")
    command.add_argument("root")

    command = sub.add_parser("import-pg-settings")
    command.add_argument("database")
    command.add_argument("rows_json")
    command.add_argument("--context", default="{}", help="JSON object describing the effective context")
    command.add_argument("--id")

    command = sub.add_parser("import-pg-config")
    command.add_argument("database")
    command.add_argument("path")

    for name in ("why", "recheck"):
        command = sub.add_parser(name)
        command.add_argument("database")
        command.add_argument("object_id")

    command = sub.add_parser("diff-config")
    command.add_argument("database")
    command.add_argument("left")
    command.add_argument("right")

    command = sub.add_parser("export")
    command.add_argument("database")
    command.add_argument("--output")

    command = sub.add_parser("dot")
    command.add_argument("database")
    command.add_argument("--output")
    return result


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    tg = TimeGraph(args.database)
    try:
        if args.command == "summary":
            _print(tg.store.summary())
        elif args.command == "verify":
            result = {"store": tg.store.verify()}
            if args.evidence_root:
                result["external_evidence"] = verify_pgkg_b01_evidence(
                    tg, args.evidence_root
                )
                if not result["external_evidence"]["valid"]:
                    _print(result)
                    return 1
            if args.b02_evidence_root:
                result["b02_external_evidence"] = verify_pgkg_b02_evidence(
                    tg, args.b02_evidence_root
                )
                if not result["b02_external_evidence"]["valid"]:
                    _print(result)
                    return 1
            _print(result)
        elif args.command == "import-pgkg":
            _print(import_pgkg_b01(tg, args.root))
        elif args.command == "import-pgkg-b02":
            _print(import_pgkg_b02(tg, args.root))
        elif args.command == "import-pg-settings":
            context = json.loads(args.context)
            if not isinstance(context, dict):
                raise ValueError("--context must be a JSON object")
            item = configuration_from_json(
                args.rows_json, context=context, state_id=args.id
            )
            tg.record([item], metadata={"operation": "import_pg_settings"})
            _print(item)
        elif args.command == "import-pg-config":
            item = configuration_artifact_from_file(args.path)
            tg.record([item], metadata={"operation": "import_pg_configuration_artifact"})
            _print(item)
        elif args.command == "why":
            _print(tg.why(args.object_id))
        elif args.command == "recheck":
            _print(tg.recheck_set(args.object_id))
        elif args.command == "diff-config":
            _print(tg.diff_configuration(args.left, args.right))
        elif args.command == "export":
            _write(args.output, json.dumps(tg.store.export(), ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        elif args.command == "dot":
            _write(args.output, tg.export_dot())
        return 0
    except (StoreError, ValueError, json.JSONDecodeError) as error:
        print(f"timegraph: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
