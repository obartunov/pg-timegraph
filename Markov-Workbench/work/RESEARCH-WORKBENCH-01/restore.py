#!/usr/bin/env python3
"""Restore the exact RESEARCH-WORKBENCH-01 source tree from its GitHub snapshot."""
from __future__ import annotations

import base64
import hashlib
import io
import lzma
from pathlib import Path, PurePosixPath
import tarfile

ROOT = Path(__file__).resolve().parent
PARTS = [ROOT / f"source.txz.b64.{index:02d}" for index in range(7)]
EXPECTED = "04d40748493cfa9f29de609ea7f646f2b5bbe19ee676f75bbb109fada84441e9"

compressed = base64.b64decode(b"".join(part.read_bytes() for part in PARTS))
actual = hashlib.sha256(compressed).hexdigest()
if actual != EXPECTED:
    raise SystemExit(f"Snapshot hash mismatch: expected {EXPECTED}, got {actual}")

with tarfile.open(fileobj=io.BytesIO(lzma.decompress(compressed)), mode="r:") as archive:
    members = []
    for member in archive.getmembers():
        path = PurePosixPath(member.name)
        if path.is_absolute() or ".." in path.parts or not (member.isfile() or member.isdir()):
            raise SystemExit(f"Unsafe archive member: {member.name}")
        if path.parts and path.parts[0] == "evidence":
            continue
        members.append(member)
    archive.extractall(ROOT, members=members, filter="data")

print(f"Restored source snapshot {actual} into {ROOT}")
