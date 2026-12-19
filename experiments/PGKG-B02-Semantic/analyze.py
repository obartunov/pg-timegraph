#!/usr/bin/env python3
"""Extend TG-003 and execute the frozen graph-driven hstore change analysis."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parents[1]
sys.path.insert(0, str(PROJECT))
from timegraph.adapters.pgkg_b02_semantic import (  # noqa: E402
    analyze_change,
    build_histories,
    extend_tg003,
    load_json,
    sha256,
    verify_extended_graph,
    write_json,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    root = args.root.resolve()
    prereg = load_json(root / "preregistration.json")
    protocol = load_json(root / "protocol.json")
    catalog = load_json(root / protocol["catalog"])
    base = load_json(root / protocol["base_graph"])
    if sha256(root / "protocol.json") != prereg["protocol_sha256"]:
        raise RuntimeError("protocol changed after preregistration")
    if sha256(root / protocol["catalog"]) != prereg["catalog_sha256"]:
        raise RuntimeError("semantic catalog changed after preregistration")
    if sha256(root / protocol["base_graph"]) != prereg["base_graph_sha256"]:
        raise RuntimeError("base TG-003 graph changed after preregistration")
    if sha256(root / protocol["change"]["patch"]) != prereg["patch_sha256"]:
        raise RuntimeError("patch changed after preregistration")

    extended = extend_tg003(base, catalog)
    extension_verification = verify_extended_graph(base, extended)
    analysis = analyze_change(catalog, protocol, root)
    analysis["extension_verification"] = extension_verification
    analysis["input_hashes"] = {
        "protocol_sha256": prereg["protocol_sha256"],
        "catalog_sha256": prereg["catalog_sha256"],
        "base_graph_sha256": prereg["base_graph_sha256"],
        "patch_sha256": prereg["patch_sha256"],
    }
    analysis["valid"] = analysis["valid"] and extension_verification["valid"]
    histories = build_histories(catalog, protocol, analysis)

    write_json(root / "pgkg-hstore-extended.json", extended)
    write_json(root / "analysis.json", analysis)
    write_json(root / "histories.json", histories)
    print({
        "valid": analysis["valid"],
        "base_nodes_preserved": len(base["nodes"]),
        "extended_nodes": len(extended["nodes"]),
        "affected_operations": [item["operation"] for item in analysis["answers"]["q1_affected_operations"]["operations"]],
        "old_index_read_compatible_static": analysis["answers"]["q2_index_compatibility"]["old_index_read_compatible_static"],
        "fresh_index_sql_correct_static": analysis["answers"]["q2_index_compatibility"]["fresh_index_sql_correct_static"],
        "postgresql_executed": False,
    })
    return 0 if analysis["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
