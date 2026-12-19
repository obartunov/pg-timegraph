"""TREFOR-000b: recursive context loss and nonlocal exits.

Run without arguments to use the saved Trefor output. Pass the historical
Trefor executable to regenerate both fixtures and compare them byte-for-byte.
"""
import itertools
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
if not __debug__:
    raise SystemExit("Run without -O (checks use assertions)")


def rows_for(executable, argument):
    lines = sp.check_output([str(executable), argument], text=True).splitlines()
    legacy = tuple(s for s in lines if not s.startswith("r1 "))
    rows = [s.split() for s in lines if s.startswith("r1 ")]
    return legacy, rows


def origin_decoder(hits, table):
    """Climb only parent links; a missing row makes the answer UNKNOWN."""
    answer = []
    for hit in hits:
        parent = hit[6]
        seen = set()
        origin = "UNKNOWN"
        while parent != "0" and parent not in seen:
            seen.add(parent)
            row = table.get(parent)
            if row is None:
                break
            parent, use = row
            if use in ("A", "B"):
                origin = use
                break
        answer.append(origin)
    return tuple(answer)


def stack_decoder(rows, include_abort):
    """Decode origin from enter/leave nesting, optionally handling abort."""
    stack = []
    answer = []
    malformed = False
    for r in rows:
        _run, _ev, use, act, kind, value, _parent = r[:7]
        if kind == "enter":
            stack.append((act, use))
        elif kind == "leave":
            if not stack or stack[-1] != (act, use):
                malformed = True
            else:
                stack.pop()
        elif kind == "hit":
            origin = next((u for _a, u in reversed(stack) if u in ("A", "B")),
                          "UNKNOWN")
            answer.append(origin)
        elif kind == "abort" and include_abort:
            target = value
            ids = [a for a, _u in stack]
            if act not in ids or target not in ids:
                malformed = True
            else:
                while stack:
                    current, _use = stack.pop()
                    if current == target:
                        break
    if stack:
        malformed = True
    return malformed, tuple(answer)


with tempfile.TemporaryDirectory() as work:
    wd = Path(work)
    trefor = sys.argv[1] if len(sys.argv) > 1 else None
    executables = {}
    for name in ("recursive", "nonlocal"):
        golden = (ROOT / f"{name}.f").read_bytes()
        if trefor:
            (wd / f"{name}.trf").write_bytes((ROOT / f"{name}.trf").read_bytes())
            sp.run([str(Path(trefor).resolve()), f"{name}.trf"], cwd=wd, check=True)
            assert (wd / f"{name}.f").read_bytes() == golden
        code, count = re.subn(r"(?m)^ *log '([<>A-Za-z0-9%_ :\-]+)'$",
                              r'puts("\1");', golden.decode())
        assert count == 8
        source = wd / f"{name}.c"
        source.write_text(code)
        executable = wd / name
        sp.run([os.environ.get("CC", "gcc"), "-std=c99", "-O2", "-Wall",
                "-Wextra", "-include", str(ROOT / f"{name}.h"),
                str(source), "-o", str(executable)], check=True)
        executables[name] = executable

    # Part 1: eight A/B choices, three recursive I activations per choice.
    views = {k: set() for k in ("legacy", "local", "parent_map", "summary",
                                "expanded")}
    level_names = ("root", "I1", "I2", "I3")
    deletions = {name: 0 for name in level_names}
    unknown_hits = {name: 0 for name in level_names}
    for truth in itertools.product("AB", repeat=8):
        legacy, rows = rows_for(executables["recursive"], "".join(truth))
        hits = [r for r in rows if r[4] == "hit"]
        enters = [r for r in rows if r[4] == "enter"]
        assert len(legacy) == 32 and len(rows) == 88
        assert len(hits) == 24 and len(enters) == 32
        expected_origins = tuple(c for c in truth for _depth in (1, 2, 3))
        expected_paths = tuple(c + "/I" * depth for c in truth
                               for depth in (1, 2, 3))
        views["legacy"].add(legacy)
        views["local"].add(tuple(tuple(r[:7]) for r in hits))
        table = {r[3]: (r[6], r[2]) for r in enters}
        decoded = origin_decoder(hits, table)
        assert decoded == expected_origins
        views["parent_map"].add(decoded)
        summary = tuple(r[7] for r in hits)
        expanded = tuple(r[8] for r in hits)
        assert summary == expected_origins and expanded == expected_paths
        views["summary"].add(summary)
        views["expanded"].add(expanded)

        # Every activation row is deleted independently. The hit itself carries
        # its parent, so loss affects descendants, not necessarily that hit.
        for outer in range(8):
            group = enters[outer * 4:(outer + 1) * 4]
            assert [r[2] for r in group] == [truth[outer], "I", "I", "I"]
            for level, row in enumerate(group):
                saved = table.pop(row[3])
                expected = list(expected_origins)
                for depth in range(level, 3):
                    expected[outer * 3 + depth] = "UNKNOWN"
                assert origin_decoder(hits, table) == tuple(expected)
                table[row[3]] = saved
                deletions[level_names[level]] += 1
                unknown_hits[level_names[level]] += 3 - level
    counts = {k: len(v) for k, v in views.items()}
    assert list(counts.values()) == [1, 1, 256, 256, 256]
    assert set(deletions.values()) == {2048}
    assert list(unknown_hits.values()) == [6144, 4096, 2048, 0]

    # Part 2: lower case = normal return, upper case = longjmp at I2.
    normal = 0
    abnormal = 0
    base_malformed = 0
    base_answer_mismatches = 0
    abort_aware_exact = 0
    for truth in itertools.product("aAbB", repeat=4):
        _legacy, rows = rows_for(executables["nonlocal"], "".join(truth))
        hits = [r for r in rows if r[4] == "hit"]
        aborts = [r for r in rows if r[4] == "abort"]
        assert len(aborts) == sum(c.isupper() for c in truth)
        expected = tuple("A" if c in ("a", "A") else "B" for c in truth
                         for _hit in range(2 if c.isupper() else 3))
        assert tuple(r[7] for r in hits) == expected
        base_bad, base_answer = stack_decoder(rows, include_abort=False)
        extended_bad, extended_answer = stack_decoder(rows, include_abort=True)
        if all(c.islower() for c in truth):
            normal += 1
            assert not base_bad and base_answer == expected
        else:
            abnormal += 1
            assert base_bad
            base_malformed += 1
            if base_answer != expected:
                base_answer_mismatches += 1
        assert not extended_bad and extended_answer == expected
        abort_aware_exact += 1
    assert (normal, abnormal) == (16, 240)
    assert base_malformed == 240

    result = {
        "recursive": {
            "distinct_observations": counts,
            "records_per_run": {"parent_map": 56, "summary": 24,
                                "expanded": 24},
            "one_deleted_activation_tests": deletions,
            "unknown_hits_after_one_deletion": unknown_hits,
        },
        "nonlocal": {
            "sequences": 256,
            "normal_sequences": normal,
            "longjmp_sequences": abnormal,
            "base_stack_malformed": base_malformed,
            "base_stack_answer_mismatches": base_answer_mismatches,
            "abort_aware_exact": abort_aware_exact,
        },
    }
    print(json.dumps(result, indent=2))
