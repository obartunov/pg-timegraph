"""Full-history judge. Rebuild writes, then follow reaching definitions backwards."""
def inspect(h):
    value = {"r": False, "s": False, "t": False}
    writes = {p: [] for p in value}
    tests = {"X": [], "Y": []}
    version, truth = 1, True
    for op in h:
        if op == "V" or op == "F":
            version += 1
            truth ^= op == "F"
        if op in ("V", "F", "N", "D"):
            continue
        if op == "X" or op == "Y":
            p = "r" if op == "X" else "s"
            value[p] = truth if p == "r" else True
            test = ["A" if p == "r" else "B", version if p == "r" else 1,
                    op, len(tests[op]) + 1]
            tests[op].append(test)
            writes[p].append((op, None, test))
        else:
            src, dst = {"R": "sr", "T": "sr", "C": "rs", "I": "rt", "G": "tr"}[op]
            value[dst] = value[src]
            writes[dst].append((op, [src, len(writes[src])], None))

    def resolve(slot):
        n = len(writes[slot])
        path = [[slot, n]]
        while n:
            _, earlier, test = writes[slot][n-1]
            if test:
                return test, path
            path.append(earlier)
            slot, n = earlier
        return None, path

    live, paths = {}, {}
    for p, records in writes.items():
        root, paths[p] = resolve(p)
        op, parent, _ = records[-1] if records else (None, None, None)
        live[p] = dict(write=len(records), via=op, parent=parent, root=root)
    done = h.endswith("D")
    inspected = [x for x in tests["X"] if x[1] == version]
    root = live["r"]["root"]
    accepted = value["r"]
    allowed = accepted and root in inspected
    answers = dict(timely=bool(inspected), origin=root, allowed=allowed,
                   correct=({1} if accepted else set()) == ({1} if truth else set()))
    facts = dict(A=truth, B=True, av=version, bv=1, **value, out=accepted if done else None)
    check = "SATISFIED" if inspected else "VIOLATED" if done else "OPEN"
    use = "OPEN" if not done else "CEASED" if not accepted else "SATISFIED" if allowed else "VIOLATED"
    duties = dict(check=check, use=use)
    flow = dict(calls={x: len(v) for x,v in tests.items()}, live=live,
                read=["D", "A", version, "r", len(writes["r"])] if done else None)
    return dict(facts=facts, duties=duties, flow=flow, paths=paths, answers=answers,
                lastX=tests["X"][-1][1] if tests["X"] else None)


def project(h, mode, k=2, record=None):
    if mode == "M4":
        return {"history": h}
    a = record or inspect(h)
    s = a["facts"].copy()
    if mode == "M1":
        s.update(k=k, tail=h[-k:] if k else "")
    if mode in ("M2", "M3"):
        s.update(a["duties"])
    if mode in ("P", "P+", "M3"):
        s.update(a["flow"])
    if mode == "P+":
        s.update(lastX=a["lastX"])
    return s
