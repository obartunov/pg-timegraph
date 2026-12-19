"""Offline PostgreSQL evidence adapter.

The adapter accepts real pg_settings-shaped rows, but performs no live connection.
It never infers loaded configuration from a configuration file.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from ..core import obj, object_id


PROVENANCE_FIELDS = (
    "source",
    "sourcefile",
    "sourceline",
    "pending_restart",
    "boot_val",
    "reset_val",
    "context",
)


def configuration_artifact(path: str | Path, content: bytes) -> dict[str, Any]:
    path = Path(path)
    return obj(
        "ConfigurationState",
        f"config-artifact:{hashlib.sha256(content).hexdigest()}",
        {
            "stage": "artifact",
            "adapter": "postgresql",
            "path": str(path),
            "sha256": hashlib.sha256(content).hexdigest(),
            "size": len(content),
            "entries": {},
            "note": "raw artifact identity only; include resolution and loaded state are not inferred",
        },
    )


def configuration_artifact_from_file(path: str | Path) -> dict[str, Any]:
    path = Path(path)
    return configuration_artifact(path, path.read_bytes())


def configuration_from_pg_settings(
    rows: list[dict[str, Any]],
    *,
    context: dict[str, Any],
    state_id: str | None = None,
    stage: str = "effective",
) -> dict[str, Any]:
    entries: dict[str, Any] = {}
    for row in rows:
        if "name" not in row or "setting" not in row:
            raise ValueError("each pg_settings row requires name and setting")
        name = row["name"]
        if name in entries:
            raise ValueError(f"duplicate pg_settings row: {name}")
        entries[name] = {
            "value": row["setting"],
            "provenance": {
                key: row[key]
                for key in PROVENANCE_FIELDS
                if key in row and row[key] is not None
            },
        }
    payload = {
        "stage": stage,
        "adapter": "postgresql",
        "source_view": "pg_catalog.pg_settings",
        "context": context,
        "entries": entries,
    }
    state_id = state_id or object_id("config-postgresql", payload)
    return obj("ConfigurationState", state_id, payload)


def configuration_from_json(
    path: str | Path,
    *,
    context: dict[str, Any] | None = None,
    state_id: str | None = None,
) -> dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    rows = data["rows"] if isinstance(data, dict) else data
    if context is None:
        context = data.get("context", {}) if isinstance(data, dict) else {}
    return configuration_from_pg_settings(
        rows, context=context, state_id=state_id
    )
