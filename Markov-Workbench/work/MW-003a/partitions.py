"""Enumerate the conditional quotient. Class numbers are presentation only."""
from collections import defaultdict, deque
from functools import lru_cache
from itertools import product, combinations

import memory as m


def words(bound):
    return ["".join(w) for n in range(bound+1) for w in product(m.ALPHABET, repeat=n)]


def bits(n):
    return (n-1).bit_length()


def width(q):
    if "5" in q or "4" in q or "L" in q:
        return None
    if q in ("O", "123O", "123E"):
        return bits(structural_bound(q))
    if "2" in q:
        return 3
    return int("1" in q)


@lru_cache(maxsize=36)
def groups(q):
    # Every word has a unique parent, which is already present.
    states = {"": m.start(q)}
    rows = defaultdict(dict)
    for h in words(4):
        if h:
            states[h] = m.step(q, states[h[:-1]], h[-1])
        b, mem = states[h]
        rows[b].setdefault(mem, []).append(h)
    return dict(rows)


def stats(q):
    blocks = groups(q)
    peak = max(map(len,blocks.values()))
    return dict(classes=sum(map(len,blocks.values())), peak=peak, bits=bits(peak),
                bases=len(blocks), worst=next(k for k,g in blocks.items() if len(g)==peak),
                globalBits=width(q))


def saturation(q, cap):
    """Stop only at an edge to a higher version, which can never return."""
    if "5" in q:
        raise ValueError("Неограниченные номера вызовов")
    start = m.start(q)
    known = {start: ""}
    queue = deque([start])
    while queue:
        s = queue.popleft()
        for e in m.ALPHABET:
            t = m.step(q, s, e)
            if t[0][0] <= cap and t not in known:
                known[t] = known[s]+e
                queue.append(t)
    return known


def split(states):
    per_base = defaultdict(list)
    for (b, v), h in states.items():
        per_base[b].append((h,v))
    return per_base


def certificates(q):
    """Lossless membership plus representative and shortest probe for every pair."""
    result = []
    for base, block in groups(q).items():
        classes = []
        for mem, hs in block.items():
            classes.append(dict(memory=mem, H=hs[0], members=hs, answers=m.profile(q,(base,mem))))
        pairs = []
        for i,j in combinations(range(len(classes)),2):
            a,b = classes[i], classes[j]
            n = next(k for k in range(len(m.PROBES)) if a["answers"][k]!=b["answers"][k])
            pairs.append((i,j,m.PROBES[n]))
        result.append(dict(M0=base, classes=classes, pairs=pairs))
    return result


def structural_bound(q):
    """Project out the version number only for controllers not reading it.
    Enumerate a closed finite graph. Projection can only enlarge a fibre.
    A matching lower bound must use a real, common version.
    """
    if not (m.small(q) or q in ("O", "123O", "123E")):
        raise ValueError(q)
    initial = m.start(q)
    reached = {initial}
    stack = [initial]
    while stack:
        state = stack.pop()
        for e in m.ALPHABET:
            b, mem = m.step(q, state, e)
            key = ((1, *b[1:]), mem)
            if key not in reached:
                reached.add(key)
                stack.append(key)
    counts = defaultdict(int)
    for b, _ in reached:
        counts[b] += 1
    return max(counts.values())
