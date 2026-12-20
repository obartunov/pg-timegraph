"""Finite controller for the unchanged MW-003 events. No journal or trial data."""
from itertools import combinations

ALPHABET = "XYCRTVFNIG"
SETS = ["".join(xs) for n in range(6) for xs in combinations("12345", n)]
EXTRAS = ["O", "123O", "L", "1234L", "123E"]
PROBES = ("D", "RD", "GD", "XD", "YRD")
# Source and destination slots in r,s,t order.
COPY = {"C": (0, 1), "R": (1, 0), "T": (1, 0), "I": (0, 2), "G": (2, 0)}
MASKS = (0, 1, 2, 4, 5, 6, 7)  # 011 cannot arise
BASE = (1, True, False, False, False)  # B@1 true, D pending


def freeze(x):
    """Restore immutable state after a JSON round trip, including nested tags."""
    return tuple(map(freeze, x)) if isinstance(x, list) else x


def pack(q, checked, flags):
    """For Q123 and subsets, the only stored auxiliary field is this integer."""
    if "2" not in q:
        return int("1" in q and checked)
    r, s, t = flags
    index = MASKS.index(4*r + 2*s + t)
    return index if "1" not in q else (1 + index if checked else 0)


def unpack(q, code):
    if "2" not in q:
        return bool(code), [False]*3
    mask = MASKS[max(0, code - int("1" in q))]
    return "1" in q and code > 0, [bool(mask & b) for b in (4, 2, 1)]


def small(q):
    return q in ("", "1", "2", "3", "12", "13", "23", "123")


def start(q):
    if small(q):
        return BASE, 0
    return BASE, (False if "1" in q else None, (None,)*3, (0, 0) if "5" in q else ())


def relative(roots):
    # Rename only live test instances, by first occurrence, never by wall time.
    names = {}
    return tuple(None if x is None else (*x[:2], names.setdefault(x, len(names)))
                 for x in roots)


def step(q, state, e):
    """One event before D. Strictly a function of static q, state and e."""
    (version, truth, *values), mem = freeze(state)
    if small(q):
        checked, marks = unpack(q, mem)
        counts = []
    else:
        checked, old, numbers = mem
        marks = list(old)
        counts = list(numbers)
    if e in ("V", "F"):
        version += 1
        truth ^= e == "F"
        checked = False
        if small(q):
            marks = [False]*3
        elif q == "123E":
            marks = [(v[0], False, v[2]) if v else None for v in marks]
        elif q == "123O":
            marks = [(v[0], False) if v else None for v in marks]
    elif e in ("X", "Y"):
        k = int(e == "Y")
        values[k] = True if k else truth
        if not k:
            checked = True
        if small(q):
            marks[k] = not k and truth
        else:
            tag = ("B", 1) if k else ("A", version)
            if "5" in q:
                counts[k] += 1
                tag += (e, counts[k])
            elif q == "O":
                tag = tag[:1]
            elif q == "123E":
                tag = (tag[0], not k and truth, -1)
            elif q == "123O":
                tag = (tag[0], not k and truth)
            elif "L" in q:
                tag += (-1,)  # fresh, distinct from every canonical live name
            marks[k] = tag
    elif e in COPY:
        src, dst = COPY[e]
        values[dst], marks[dst] = values[src], marks[src]
    elif e != "N":
        raise ValueError("Ожидается нетерминальная операция MW-003")
    base = (version, truth, *values)
    if small(q):
        return base, pack(q, checked, marks)
    tags = relative(marks) if "L" in q or "E" in q else tuple(marks)
    return base, (checked if "1" in q else None, tags, tuple(counts))


def decide(q, state):
    (version, truth, r, _, _), mem = freeze(state)
    if small(q):
        checked, flags = unpack(q, mem)
        permit = flags[0]
        root = None
    else:
        checked, roots, _ = mem
        root = roots[0]
        if q in ("123O", "123E"):
            permit = bool(root and root[1])
        else:
            permit = bool(r and root and root[:2] == ("A", version))
    fields = {"1": checked, "2": permit, "3": truth == r,
              "4": root and root[:2], "5": root}
    if "E" in q:
        fields["E"] = tuple((v[0], v[2]) if v else None for v in roots)
    if "O" in q:
        fields["O"] = root and root[0]
    if "L" in q:
        fields["L"] = roots
    return {i: fields[i] for i in q}


def run(q, word, state=None):
    state = start(q) if state is None else freeze(state)
    for e in word:
        state = step(q, state, e)
    return state


def forecast(q, state, u):
    if not u.endswith("D"):
        raise ValueError("Продолжение должно завершаться D")
    return decide(q, run(q, u[:-1], state))


def profile(q, state):
    return [forecast(q, state, u) for u in PROBES]


def separator(q, left, right):
    left, right = freeze(left), freeze(right)
    if left[0] != right[0]:
        raise ValueError("Для сравнения нужен одинаковый M0")
    for u in PROBES:
        pair = [forecast(q, state, u) for state in (left, right)]
        if pair[0] != pair[1]:
            return dict(U=u, answers=pair)
    return None


if __name__ == "__main__":
    # Single event or D in a fresh Python process. JSON output can be fed back.
    import json
    import sys

    q, state, e = freeze(json.load(sys.stdin))
    if q not in SETS + EXTRAS:
        raise ValueError("Набор вопросов")
    print(json.dumps(decide(q, state) if e == "D" else step(q, state, e)))
