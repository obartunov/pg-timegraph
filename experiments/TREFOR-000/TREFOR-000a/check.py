"""Reproduce the two-site counterexample with optional Trefor regeneration."""
import itertools
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import tempfile

root = Path(__file__).resolve().parent
golden = (root / "traced.f").read_bytes()
if not __debug__:
    raise SystemExit("Run without -O (checks use assertions)")
with tempfile.TemporaryDirectory() as work:
    wd = Path(work)
    if len(sys.argv) > 1:
        (wd / "traced.trf").write_bytes((root / "traced.trf").read_bytes())
        sp.run([str(Path(sys.argv[1]).resolve()), "traced.trf"], cwd=wd, check=True)
        assert (wd / "traced.f").read_bytes() == golden
    # Trefor's _C mode still spells the trace message as a single-quoted string.
    # Convert only the output syntax, preserving each message and its location.
    code, count = re.subn(r"(?m)^ *log '([<>A-Za-z0-9%_ :\-]+)'$",
                           r'puts("\1");', golden.decode())
    assert count == 8
    (wd / "test.c").write_text(code)
    sp.run([os.environ.get("CC", "gcc"), "-O2", "-Wall", "-include",
            str(root / "probe.h"), "test.c", "-o", "test"], cwd=wd, check=True)
    views = {k:set() for k in ["legacy", "local", "local_parent", "stack",
                                "parent_map", "expanded_site"]}
    losses = 0
    for truth in itertools.product("AB", repeat=8):
        lines = sp.check_output([str(wd / "test"), "".join(truth)], text=True).splitlines()
        legacy = tuple(s for s in lines if not s.startswith("r1 "))
        rows = [s.split() for s in lines if s.startswith("r1 ")]
        assert len(legacy) == 32 and len(rows) == 24
        views["legacy"].add(legacy)
        hits = [r for r in rows if r[4] == "hit"]
        assert len(hits) == 8 and len({r[3] for r in hits}) == 8
        views["local"].add(tuple(tuple(r[:6]) for r in hits))
        views["local_parent"].add(tuple(tuple(r[:7]) for r in hits))
        # Stack decoder sees only the first six fields of all events.
        stack, answer = [], []
        for r in rows:
            run, ev, use, act, kind, value = r[:6]
            if kind == "enter":
                stack.append((act, use))
            elif kind == "leave":
                assert stack.pop() == (act, use)
            else:
                assert kind == "hit" and use == "I"
                answer.append(stack[-1][1])
        assert not stack and tuple(answer) == truth
        views["stack"].add(tuple(answer))
        # Join decoder gets only the parent table and seven-field inner records.
        manifest = {"A/I":"A","B/I":"B"}
        table = {r[3]:r[2] for r in rows if r[4] == "enter"}
        def join():
            return tuple(table.get(r[6], "UNKNOWN") for r in hits)
        assert join() == truth
        views["parent_map"].add(join())
        expanded = tuple(manifest.get(r[7], "UNKNOWN") for r in hits)
        assert expanded == truth
        views["expanded_site"].add(expanded)
        for i, hit in enumerate(hits):
            saved = table.pop(hit[6])
            assert join() == truth[:i] + ("UNKNOWN",) + truth[i+1:]
            table[hit[6]] = saved
            losses += 1
    counts = {k:len(v) for k,v in views.items()}
    assert list(counts.values()) == [1,1,1,256,256,256] and losses == 2048
    print(json.dumps({"distinct_observations":counts, "one_missing_parent_tests":losses},
                     indent=2))
