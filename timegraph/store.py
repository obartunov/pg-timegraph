"""Immutable, hash-chained storage for TimeGraph objects and relations."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


class StoreError(RuntimeError):
    pass


class ValidationError(StoreError):
    pass


def canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _object(value: dict[str, Any]) -> dict[str, Any]:
    if not value.get("id") or not value.get("kind"):
        raise ValidationError("object requires non-empty id and kind")
    if "payload" not in value or not isinstance(value["payload"], dict):
        raise ValidationError(f"object {value['id']} requires a JSON object payload")
    return {"id": value["id"], "kind": value["kind"], "payload": value["payload"]}


def _relation(value: dict[str, Any]) -> dict[str, Any]:
    required = ("id", "kind", "source", "target")
    if any(not value.get(key) for key in required):
        raise ValidationError("relation requires non-empty id, kind, source and target")
    payload = value.get("payload", {})
    if not isinstance(payload, dict):
        raise ValidationError(f"relation {value['id']} payload must be an object")
    return {
        "id": value["id"],
        "kind": value["kind"],
        "source": value["source"],
        "target": value["target"],
        "payload": payload,
    }


class Store:
    """SQLite reference backend. Application-level objects are never updated."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @contextmanager
    def _connect(self):
        con = sqlite3.connect(self.path)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys = ON")
        con.execute("PRAGMA journal_mode = WAL")
        try:
            with con:
                yield con
        finally:
            con.close()

    def _initialize(self) -> None:
        with self._connect() as con:
            con.executescript(
                """
                CREATE TABLE IF NOT EXISTS commits (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    recorded_at TEXT NOT NULL,
                    previous_hash TEXT NOT NULL,
                    commit_hash TEXT NOT NULL UNIQUE,
                    metadata TEXT NOT NULL CHECK(json_valid(metadata))
                );
                CREATE TABLE IF NOT EXISTS objects (
                    id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    payload TEXT NOT NULL CHECK(json_valid(payload)),
                    commit_seq INTEGER NOT NULL REFERENCES commits(seq)
                );
                CREATE TABLE IF NOT EXISTS relations (
                    id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    source_id TEXT NOT NULL REFERENCES objects(id),
                    target_id TEXT NOT NULL REFERENCES objects(id),
                    payload TEXT NOT NULL CHECK(json_valid(payload)),
                    commit_seq INTEGER NOT NULL REFERENCES commits(seq)
                );
                CREATE INDEX IF NOT EXISTS objects_kind_idx ON objects(kind);
                CREATE INDEX IF NOT EXISTS relations_kind_idx ON relations(kind);
                CREATE INDEX IF NOT EXISTS relations_source_idx ON relations(source_id);
                CREATE INDEX IF NOT EXISTS relations_target_idx ON relations(target_id);
                CREATE INDEX IF NOT EXISTS objects_commit_idx ON objects(commit_seq);
                CREATE INDEX IF NOT EXISTS relations_commit_idx ON relations(commit_seq);

                CREATE TRIGGER IF NOT EXISTS objects_no_update
                BEFORE UPDATE ON objects BEGIN SELECT RAISE(ABORT, 'objects are append-only'); END;
                CREATE TRIGGER IF NOT EXISTS objects_no_delete
                BEFORE DELETE ON objects BEGIN SELECT RAISE(ABORT, 'objects are append-only'); END;
                CREATE TRIGGER IF NOT EXISTS relations_no_update
                BEFORE UPDATE ON relations BEGIN SELECT RAISE(ABORT, 'relations are append-only'); END;
                CREATE TRIGGER IF NOT EXISTS relations_no_delete
                BEFORE DELETE ON relations BEGIN SELECT RAISE(ABORT, 'relations are append-only'); END;
                CREATE TRIGGER IF NOT EXISTS commits_no_update
                BEFORE UPDATE ON commits BEGIN SELECT RAISE(ABORT, 'commits are append-only'); END;
                CREATE TRIGGER IF NOT EXISTS commits_no_delete
                BEFORE DELETE ON commits BEGIN SELECT RAISE(ABORT, 'commits are append-only'); END;
                """
            )

    @staticmethod
    def _commit_material(
        seq: int,
        recorded_at: str,
        previous_hash: str,
        metadata: dict[str, Any],
        objects: list[dict[str, Any]],
        relations: list[dict[str, Any]],
    ) -> dict[str, Any]:
        return {
            "seq": seq,
            "recorded_at": recorded_at,
            "previous_hash": previous_hash,
            "metadata": metadata,
            "objects": sorted(objects, key=lambda item: item["id"]),
            "relations": sorted(relations, key=lambda item: item["id"]),
        }

    def record(
        self,
        objects: Iterable[dict[str, Any]] = (),
        relations: Iterable[dict[str, Any]] = (),
        *,
        metadata: dict[str, Any] | None = None,
        recorded_at: str | None = None,
    ) -> dict[str, Any]:
        objects = [_object(item) for item in objects]
        relations = [_relation(item) for item in relations]
        metadata = metadata or {}
        recorded_at = recorded_at or utc_now()
        if len({item["id"] for item in objects}) != len(objects):
            raise ValidationError("duplicate object id inside batch")
        if len({item["id"] for item in relations}) != len(relations):
            raise ValidationError("duplicate relation id inside batch")

        with self._connect() as con:
            # Serialize the read-hash/write-commit sequence across store writers.
            con.execute("BEGIN IMMEDIATE")
            previous = con.execute(
                "SELECT seq, commit_hash FROM commits ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            seq = 1 if previous is None else previous["seq"] + 1
            previous_hash = "0" * 64 if previous is None else previous["commit_hash"]

            new_objects: list[dict[str, Any]] = []
            for item in objects:
                old = con.execute(
                    "SELECT kind, payload FROM objects WHERE id = ?", (item["id"],)
                ).fetchone()
                if old is None:
                    new_objects.append(item)
                elif old["kind"] != item["kind"] or json.loads(old["payload"]) != item["payload"]:
                    raise ValidationError(f"object id conflict: {item['id']}")

            new_relations: list[dict[str, Any]] = []
            for item in relations:
                old = con.execute(
                    "SELECT kind, source_id, target_id, payload FROM relations WHERE id = ?",
                    (item["id"],),
                ).fetchone()
                current = (item["kind"], item["source"], item["target"], item["payload"])
                if old is None:
                    new_relations.append(item)
                elif (old["kind"], old["source_id"], old["target_id"], json.loads(old["payload"])) != current:
                    raise ValidationError(f"relation id conflict: {item['id']}")

            material = self._commit_material(
                seq, recorded_at, previous_hash, metadata, new_objects, new_relations
            )
            commit_hash = digest(material)
            con.execute(
                "INSERT INTO commits(seq, recorded_at, previous_hash, commit_hash, metadata) VALUES (?,?,?,?,?)",
                (seq, recorded_at, previous_hash, commit_hash, canonical(metadata)),
            )
            for item in new_objects:
                con.execute(
                    "INSERT INTO objects(id, kind, payload, commit_seq) VALUES (?,?,?,?)",
                    (item["id"], item["kind"], canonical(item["payload"]), seq),
                )
            for item in new_relations:
                con.execute(
                    "INSERT INTO relations(id, kind, source_id, target_id, payload, commit_seq) VALUES (?,?,?,?,?,?)",
                    (
                        item["id"],
                        item["kind"],
                        item["source"],
                        item["target"],
                        canonical(item["payload"]),
                        seq,
                    ),
                )
        return {
            "seq": seq,
            "commit_hash": commit_hash,
            "new_objects": len(new_objects),
            "new_relations": len(new_relations),
        }

    def get(self, object_id: str) -> dict[str, Any] | None:
        with self._connect() as con:
            row = con.execute(
                "SELECT id, kind, payload, commit_seq FROM objects WHERE id = ?", (object_id,)
            ).fetchone()
        return self._object_row(row) if row is not None else None

    @staticmethod
    def _object_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "kind": row["kind"],
            "payload": json.loads(row["payload"]),
            "commit_seq": row["commit_seq"],
        }

    @staticmethod
    def _relation_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "kind": row["kind"],
            "source": row["source_id"],
            "target": row["target_id"],
            "payload": json.loads(row["payload"]),
            "commit_seq": row["commit_seq"],
        }

    def objects(self, kind: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT id, kind, payload, commit_seq FROM objects"
        args: tuple[Any, ...] = ()
        if kind is not None:
            sql += " WHERE kind = ?"
            args = (kind,)
        sql += " ORDER BY id"
        with self._connect() as con:
            rows = con.execute(sql, args).fetchall()
        return [self._object_row(row) for row in rows]

    def relations(
        self,
        *,
        kind: str | None = None,
        source: str | None = None,
        target: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        args: list[Any] = []
        for column, value in (("kind", kind), ("source_id", source), ("target_id", target)):
            if value is not None:
                clauses.append(f"{column} = ?")
                args.append(value)
        sql = "SELECT id, kind, source_id, target_id, payload, commit_seq FROM relations"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY id"
        with self._connect() as con:
            rows = con.execute(sql, tuple(args)).fetchall()
        return [self._relation_row(row) for row in rows]

    def summary(self) -> dict[str, Any]:
        with self._connect() as con:
            object_rows = con.execute(
                "SELECT kind, COUNT(*) AS count FROM objects GROUP BY kind ORDER BY kind"
            ).fetchall()
            relation_rows = con.execute(
                "SELECT kind, COUNT(*) AS count FROM relations GROUP BY kind ORDER BY kind"
            ).fetchall()
            commits = con.execute("SELECT COUNT(*) FROM commits").fetchone()[0]
        return {
            "commits": commits,
            "objects": sum(row["count"] for row in object_rows),
            "relations": sum(row["count"] for row in relation_rows),
            "object_kinds": {row["kind"]: row["count"] for row in object_rows},
            "relation_kinds": {row["kind"]: row["count"] for row in relation_rows},
        }

    def verify(self) -> dict[str, Any]:
        with self._connect() as con:
            commits = con.execute("SELECT * FROM commits ORDER BY seq").fetchall()
            previous_hash = "0" * 64
            for expected_seq, commit in enumerate(commits, 1):
                if commit["seq"] != expected_seq:
                    raise StoreError(f"non-contiguous commit sequence at {expected_seq}")
                if commit["previous_hash"] != previous_hash:
                    raise StoreError(f"broken previous hash at commit {expected_seq}")
                objects = [
                    {"id": row["id"], "kind": row["kind"], "payload": json.loads(row["payload"])}
                    for row in con.execute(
                        "SELECT id, kind, payload FROM objects WHERE commit_seq = ?", (expected_seq,)
                    )
                ]
                relations = [
                    {
                        "id": row["id"],
                        "kind": row["kind"],
                        "source": row["source_id"],
                        "target": row["target_id"],
                        "payload": json.loads(row["payload"]),
                    }
                    for row in con.execute(
                        "SELECT id, kind, source_id, target_id, payload FROM relations WHERE commit_seq = ?",
                        (expected_seq,),
                    )
                ]
                material = self._commit_material(
                    expected_seq,
                    commit["recorded_at"],
                    previous_hash,
                    json.loads(commit["metadata"]),
                    objects,
                    relations,
                )
                if digest(material) != commit["commit_hash"]:
                    raise StoreError(f"commit hash mismatch at {expected_seq}")
                previous_hash = commit["commit_hash"]
            dangling = con.execute(
                """
                SELECT r.id FROM relations r
                LEFT JOIN objects s ON s.id = r.source_id
                LEFT JOIN objects t ON t.id = r.target_id
                WHERE s.id IS NULL OR t.id IS NULL
                """
            ).fetchall()
        if dangling:
            raise StoreError(f"dangling relations: {[row[0] for row in dangling]}")
        return {"valid": True, "commits": len(commits), "head": previous_hash}

    def export(self) -> dict[str, Any]:
        with self._connect() as con:
            commits = [
                {
                    "seq": row["seq"],
                    "recorded_at": row["recorded_at"],
                    "previous_hash": row["previous_hash"],
                    "commit_hash": row["commit_hash"],
                    "metadata": json.loads(row["metadata"]),
                }
                for row in con.execute("SELECT * FROM commits ORDER BY seq")
            ]
        return {
            "schema": "timegraph-mvp-export-v1",
            "verification": self.verify(),
            "commits": commits,
            "objects": self.objects(),
            "relations": self.relations(),
        }
