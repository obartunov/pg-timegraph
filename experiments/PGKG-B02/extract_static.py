#!/usr/bin/env python3
"""Extract guarded local assignments from one exact-build GCC tree CFG.

Target selection is manual. Candidate enumeration, constant recovery, caller
context extraction and DWARF/machine binding are automatic inside that target.
This is not open-world obligation discovery and does not prove path feasibility.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any


BLOCK_RE = re.compile(r"^\s*<bb (\d+)>.*:")
GOTO_RE = re.compile(r"goto <bb (\d+)>")
ASSIGN_RE = re.compile(r"^([A-Za-z_]\w*) = (.+);$")
PREDICATE_RE = re.compile(r"^(.+?)\s(==|!=|>=|<=|>|<)\s(.+)$")
INSTRUCTION_RE = re.compile(r"^\s*([0-9a-f]+):\s+(\S+)(?:\s+(.*?))?\s*$")
LINE_RE = re.compile(r"^(/.*):(\d+)(?:\s+\(.*\))?$")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def integer(value: str) -> int | None:
    value = value.strip()
    return int(value) if re.fullmatch(r"-?\d+", value) else None


def parse_constants(path: Path) -> dict[str, int]:
    result: dict[str, int] = {}
    pattern = re.compile(r"^#define\s+(GIN_SEGMENT_[A-Z0-9_]+)\s+(-?\d+)\b")
    for line in path.read_text(encoding="utf-8").splitlines():
        match = pattern.match(line)
        if match:
            result[match.group(1)] = int(match.group(2))
    return result


def macro_excerpt(path: Path, name: str) -> str:
    lines = path.read_text(encoding="utf-8").splitlines()
    start = next(
        (i for i, line in enumerate(lines) if line.startswith(f"#define {name}")),
        None,
    )
    if start is None:
        raise ValueError(f"macro not found: {name} in {path}")
    result = []
    for line in lines[start:]:
        result.append(line.rstrip())
        if not line.rstrip().endswith("\\"):
            break
    return "\n".join(result)


def parse_cfg(path: Path, target: str) -> tuple[list[dict], dict[int, dict]]:
    lines = path.read_text(encoding="utf-8").splitlines()
    marker = f";; Function {target} ("
    try:
        start = next(i for i, line in enumerate(lines) if line.startswith(marker))
    except StopIteration as error:
        raise ValueError(f"target CFG function not found: {target}") from error
    end = next(
        (i for i in range(start + 1, len(lines))
         if lines[i].startswith(";; Function ")),
        len(lines),
    )
    section = lines[start:end]
    successors: dict[int, list[int]] = {}
    for line in section:
        match = re.match(r";; (\d+) succs \{([^}]*)\}", line)
        if match:
            successors[int(match.group(1))] = [
                int(value) for value in match.group(2).split()
            ]
    blocks: dict[int, dict] = {}
    current: dict | None = None
    for line in section:
        match = BLOCK_RE.match(line)
        if match:
            number = int(match.group(1))
            current = {"id": number, "statements": []}
            blocks[number] = current
        elif current is not None and line.strip():
            current["statements"].append(line.strip())
    ordered = []
    for number in sorted(blocks):
        block = blocks[number]
        block["successors"] = [
            item for item in successors.get(number, []) if item in blocks
        ]
        ordered.append(block)
    conditions: dict[int, dict] = {}
    for block in ordered:
        statements = block["statements"]
        for index, statement in enumerate(statements):
            if not statement.startswith("if (") or not statement.endswith(")"):
                continue
            expression = statement[4:-1]
            predicate = PREDICATE_RE.match(expression)
            targets = [
                int(match.group(1))
                for item in statements[index + 1:index + 5]
                if (match := GOTO_RE.search(item))
            ]
            if predicate is None or len(targets) < 2:
                continue
            conditions[block["id"]] = {
                "block": block["id"],
                "expression": expression,
                "left": predicate.group(1).strip(),
                "operator": predicate.group(2),
                "right": predicate.group(3).strip(),
                "true_target": targets[0],
                "false_target": targets[1],
            }
    return ordered, conditions


def expand(expression: str, definitions: dict[str, str], depth: int = 0) -> str:
    if depth > 12:
        return expression
    def replace(match: re.Match) -> str:
        name = match.group(0)
        if name not in definitions:
            return name
        return "(" + expand(definitions[name], definitions, depth + 1) + ")"
    return re.sub(r"\b_\d+\b", replace, expression)


def guarded_candidates(
    blocks: list[dict], conditions: dict[int, dict], constants: dict[str, int]
) -> list[dict]:
    predecessors: dict[int, list[int]] = {block["id"]: [] for block in blocks}
    definitions: dict[str, str] = {}
    for block in blocks:
        for successor in block["successors"]:
            predecessors[successor].append(block["id"])
        for statement in block["statements"]:
            match = re.match(r"^(_\d+|[A-Za-z_]\w*(?:\.\w+)?) = (.+);$", statement)
            if match:
                definitions[match.group(1)] = match.group(2)
    names_by_value: dict[int, list[str]] = {}
    for name, value in constants.items():
        names_by_value.setdefault(value, []).append(name)

    candidates = []
    for block in blocks:
        for statement_index, statement in enumerate(block["statements"]):
            match = ASSIGN_RE.match(statement)
            if match is None:
                continue
            variable, assigned = match.groups()
            reverse_path: list[int] = []
            reverse_guards: list[dict] = []
            current = block["id"]
            visited = {current}
            while len(predecessors.get(current, [])) == 1 and len(reverse_guards) < 8:
                predecessor = predecessors[current][0]
                condition = conditions.get(predecessor)
                if condition is None or predecessor in visited:
                    break
                if condition["true_target"] == current:
                    outcome = True
                elif condition["false_target"] == current:
                    outcome = False
                else:
                    break
                guard = dict(condition)
                guard["required_outcome"] = outcome
                guard["left_expansion"] = expand(condition["left"], definitions)
                guard["right_expansion"] = expand(condition["right"], definitions)
                for side in ("left", "right", "assigned"):
                    value = integer(assigned if side == "assigned" else condition[side])
                    if value is not None:
                        guard[f"{side}_constant_names"] = names_by_value.get(value, [])
                reverse_guards.append(guard)
                reverse_path.append(predecessor)
                visited.add(predecessor)
                current = predecessor
            if not reverse_guards:
                continue
            guards = list(reversed(reverse_guards))
            path = list(reversed(reverse_path)) + [block["id"]]
            candidates.append({
                "id": f"guarded-assignment:{'-'.join(map(str, path))}:{variable}:{statement_index}",
                "kind": "local-guarded-assignment",
                "status": "structural-candidate",
                "variable": variable,
                "assignment": {
                    "block": block["id"],
                    "statement": statement,
                    "expression": assigned,
                    "constant_names": names_by_value.get(integer(assigned), []),
                },
                "guards": guards,
                "structural_path": path,
                "scope_note": "A CFG path candidate only; feasibility and execution are not implied.",
            })
    return candidates


def caller_contexts(source: Path, target: str) -> list[dict]:
    lines = source.read_text(encoding="utf-8").splitlines()
    result = []
    for index, line in enumerate(lines):
        if f"{target}(" not in line or line.lstrip().startswith(("static void", "*")):
            continue
        if index > 0 and lines[index - 1].strip() == "static void":
            continue
        caller = None
        for previous in range(index - 1, -1, -1):
            match = re.match(r"^([A-Za-z_]\w*)\(", lines[previous])
            if match:
                caller = match.group(1)
                break
        guard = None
        if index > 0 and "if (" in lines[index - 1]:
            guard = lines[index - 1].strip()
        result.append({
            "caller": caller,
            "line": index + 1,
            "statement": line.strip(),
            "guard": guard,
            "status": "static-source-context",
        })
    return result


def parse_disassembly(path: Path, target_rva: int, target_size: int) -> tuple[list[dict], list[int]]:
    instructions: list[dict] = []
    current_line: int | None = None
    current_source = ""
    for raw in path.read_text(encoding="utf-8").splitlines():
        marker = LINE_RE.match(raw)
        if marker:
            current_line = int(marker.group(2))
            continue
        match = INSTRUCTION_RE.match(raw)
        if match:
            instructions.append({
                "rva": int(match.group(1), 16),
                "mnemonic": match.group(2),
                "operands": (match.group(3) or "").strip(),
                "source_line": current_line,
                "source_text": current_source.strip(),
            })
        elif raw.strip() and not raw.lstrip().startswith(("Disassembly", "0x")):
            current_source = raw
    # Stalker block events on a contiguous fallthrough execution start after
    # the preceding control-flow instruction. An internal branch target does
    # not split that observed region when execution falls through it.
    leaders = {target_rva}
    for index, item in enumerate(instructions):
        mnemonic = item["mnemonic"]
        if (mnemonic.startswith("j") or mnemonic.startswith("ret")) and index + 1 < len(instructions):
            leaders.add(instructions[index + 1]["rva"])
    limit = target_rva + target_size
    return [item for item in instructions if target_rva <= item["rva"] < limit], sorted(leaders)


def containing_block(rva: int, leaders: list[int]) -> int:
    eligible = [leader for leader in leaders if leader <= rva]
    if not eligible:
        raise ValueError(f"no machine block leader for {rva:#x}")
    return max(eligible)


def bind_machine(candidates: list[dict], instructions: list[dict], leaders: list[int]) -> None:
    for candidate in candidates:
        assigned = integer(candidate["assignment"]["expression"])
        direct_guards = [
            guard for guard in candidate["guards"]
            if guard["left"] == candidate["variable"]
            and guard["operator"] == "=="
            and integer(guard["right"]) is not None
            and guard["required_outcome"]
        ]
        if assigned is None or not direct_guards:
            continue
        guard_value = integer(direct_guards[-1]["right"])
        effects = [
            (index, item) for index, item in enumerate(instructions)
            if item["mnemonic"].startswith("mov")
            and item["operands"].startswith(f"$0x{assigned:x},")
            and f"{candidate['variable']} =" in item["source_text"]
        ]
        for effect_index, effect in effects:
            destination = effect["operands"].split(",")[-1].strip()
            guards = [
                (index, item) for index, item in enumerate(instructions[:effect_index])
                if item["mnemonic"].startswith("cmp")
                and item["operands"].startswith(f"$0x{guard_value:x},")
                and item["operands"].split(",")[-1].strip() == destination
            ]
            if not guards:
                continue
            guard_index, guard = guards[-1]
            comparisons = [
                item for item in instructions[guard_index + 1:effect_index]
                if item["mnemonic"] == "cmp" and "$" not in item["operands"]
            ]
            if not comparisons:
                continue
            comparison = comparisons[-1]
            machine = {}
            for role, item in (
                ("guard", guard), ("comparison", comparison), ("effect", effect)
            ):
                machine[role] = {
                    **item,
                    "block_start_rva": containing_block(item["rva"], leaders),
                }
            candidate["machine"] = machine
            candidate["machine_path_rvas"] = [
                machine[role]["block_start_rva"]
                for role in ("guard", "comparison", "effect")
            ]
            candidate["source_lines"] = {
                role: machine[role]["source_line"] for role in machine
            }
            break


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).parent / "evidence")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    revision = load(root / "source/revision.json")
    build = load(root / "build/build.json")
    target = build["target"]["name"]
    source = root / revision["files"]["target"]
    constants_path = root / revision["files"]["constants"]
    for item in (build["binary"], build["target_object"], build["rebuilt_object"]):
        actual = sha256(root / item["path"])
        if actual != item["sha256"]:
            raise ValueError(f"build artifact hash mismatch: {item['path']}")
    constants = parse_constants(constants_path)
    blocks, conditions = parse_cfg(root / build["static_evidence"]["cfg"], target)
    candidates = guarded_candidates(blocks, conditions, constants)
    instructions, leaders = parse_disassembly(
        root / build["static_evidence"]["disassembly"],
        build["target"]["rva"], build["target"]["size"],
    )
    bind_machine(candidates, instructions, leaders)
    result = {
        "schema": "pgkg-b02-static-v1",
        "source": {
            **revision,
            "target_sha256": sha256(source),
            "constants_sha256": sha256(constants_path),
            "relation_wal_sha256": sha256(root / revision["files"]["relation_wal"]),
            "xlog_sha256": sha256(root / revision["files"]["xlog"]),
        },
        "build": build,
        "wal_prerequisite_macros": {
            "RelationIsPermanent": macro_excerpt(
                root / revision["files"]["relation_wal"], "RelationIsPermanent"
            ),
            "RelationNeedsWAL": macro_excerpt(
                root / revision["files"]["relation_wal"], "RelationNeedsWAL"
            ),
            "XLogIsNeeded": macro_excerpt(
                root / revision["files"]["xlog"], "XLogIsNeeded"
            ),
        },
        "constants": constants,
        "cfg": {
            "blocks": blocks,
            "conditions": list(conditions.values()),
            "edge_count": sum(len(block["successors"]) for block in blocks),
        },
        "candidates": candidates,
        "caller_contexts": caller_contexts(source, target),
        "machine_instruction_count": len(instructions),
        "limitations": [
            "Target function selection is manual; candidate enumeration is local to that function.",
            "This is not open-world obligation discovery.",
            "A structural CFG path is not proof of feasibility or execution.",
            "Enum names are recovered by numeric value from the packaged GIN header.",
            "Machine blocks are derived from exact-build disassembly and DWARF, independently of Frida traces.",
        ],
    }
    output = args.output or root / "static.json"
    output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({
        "output": str(output),
        "cfg_blocks": len(blocks),
        "guarded_candidates": len(candidates),
        "machine_bound_candidates": [item["id"] for item in candidates if "machine" in item],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
