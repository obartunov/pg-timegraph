"""Exact collision search. Full histories stay with the judge."""
from itertools import product
from collections import Counter
import json

import oracle
from machine import ALPHABET, MODES, QUESTIONS, UNKNOWN, initial
from isolation import batch

SUFFIXES = ["D"] + [e + "D" for e in ALPHABET]


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def words(limit):
    return ["".join(w) for n in range(limit+1) for w in product(ALPHABET, repeat=n)]


def differences(pred, actual):
    return [q for q in QUESTIONS if pred[q] != UNKNOWN and pred[q] != actual[q]]


def exhaust(limit=4):
    histories = words(limit)
    # Equality classes depend on the cut, not on the future suffix.
    states = {m: [] for m in MODES}
    classes = {}
    stats = {}
    for h in histories:
        truth = oracle.inspect(h)
        for m in MODES:
            states[m].append(oracle.project(h, m, record=truth))
    for m in MODES:
        ids = {}
        reps = [ids.setdefault(canonical(s), i) for i,s in enumerate(states[m])]
        classes[m] = reps
        merged = next(([histories[j], histories[i]] for i,j in enumerate(reps) if i!=j), None)
        stats[m] = dict(classes=len(ids), merged=merged, collisions={}, closure=None,
                        unknown=Counter(), updates=0, unequal=0)
        assert initial(m) == states[m][0]
    for suffix in SUFFIXES:
        print("Checking", suffix, flush=True)
        seen = {m: [] for m in MODES}
        for start in range(0, len(histories), 512):
            chunk = histories[start:start+512]
            traces = [[oracle.inspect(h+suffix[:i]) for i in range(len(suffix)+1)] for h in chunk]
            for m in MODES:
                row = stats[m]
                cuts = states[m][start:start+len(chunk)]
                predictions = batch([(s, suffix) for s in cuts])
                for offset,(h, trace, s, frames) in enumerate(zip(chunk, traces, cuts, predictions, strict=True)):
                    i = start + offset
                    j = classes[m][i]
                    seen[m].append(trace[-1]["answers"])
                    if i != j:
                        for q in QUESTIONS:
                            pair = [seen[m][j][q], seen[m][i][q]]
                            if pair[0] != pair[1] and q not in row["collisions"]:
                                row["collisions"][q] = dict(H=[histories[j], h], U=suffix, answers=pair, S=s)
                    assert frames[0]["state"] == s
                    for n,(f,rec) in enumerate(zip(frames, trace, strict=True)):
                        assert not differences(f["answers"], rec["answers"]), (m,h,suffix,n,f,rec)
                        if not n:
                            continue
                        expected = oracle.project(h+suffix[:n], m, record=rec)
                        row["updates"] += 1
                        if f["state"] != expected:
                            row["unequal"] += 1
                            assert m == "M2" and suffix[n-1] == "D" and f["state"]["use"] == UNKNOWN
                            assert dict(f["state"], use=expected["use"]) == expected
                    row["unknown"].update(q for q in QUESTIONS if frames[-1]["answers"][q] == UNKNOWN)
                    # Direct closure test on equal S, independent of how F was implemented.
                    if i != j and row["closure"] is None:
                        other = histories[j] + suffix[0]
                        a = oracle.project(other, m)
                        b = oracle.project(h+suffix[0], m, record=trace[1])
                        if a != b:
                            row["closure"] = dict(H=[histories[j],h], e=suffix[0], S=s, nextStates=[a,b])
    for m, row in stats.items():
        assert bool(row["unequal"]) == bool(row["closure"]), m
        for q in QUESTIONS:
            if q not in row["collisions"] and m in ("P+", "M3", "M4"):
                assert not row["unknown"][q]
    return dict(limit=limit, histories=len(histories), suffixes=SUFFIXES,
                trials=len(histories)*len(SUFFIXES), k=2, models=stats)


def sizes():
    rows = []
    for n in [0, 1, 2, 8, 64, 512, 4096, 32768]:
        for op in ("N", "X", "C"):
            h = "XYC"+op*n
            truth = oracle.inspect(h)
            sizes = {m: len(canonical(oracle.project(h,m,record=truth)).encode()) for m in MODES}
            rows.append(dict(op=op, n=n, bytes=sizes))
    return rows


if __name__ == "__main__":
    from pathlib import Path
    import sys
    out = Path(sys.argv[1])
    out.mkdir(exist_ok=False)
    for name, result in (("matrix", exhaust()), ("sizes", sizes())):
        (out/(name+".json")).write_text(json.dumps(result, indent=2, sort_keys=True)+"\n")
    print("PASS")
