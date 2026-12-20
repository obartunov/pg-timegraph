"""Standalone reducer. Executed from source in an empty directory with -I -S."""
import json
import sys

MODES = ("M0", "M1", "M2", "P", "P+", "M3", "M4")
ALPHABET = "XYCRTVFNIG"
QUESTIONS = ("timely", "origin", "allowed", "correct")
MOVES = {"C": ("s", "r"), "R": ("r", "s"), "T": ("r", "s"),
         "I": ("t", "r"), "G": ("r", "t")}
UNKNOWN = "UNKNOWN"


def initial(mode, k=2):
    if mode == "M4":
        return {"history": ""}
    s = dict(A=True, B=True, av=1, bv=1, r=False, s=False, t=False, out=None)
    if mode == "M1":
        s.update(k=k, tail="")
    if mode in ("M2", "M3"):
        s.update(check="OPEN", use="OPEN")
    if mode in ("M3", "P", "P+"):
        s.update(calls=dict(X=0, Y=0), read=None,
                 live={p: dict(write=0, via=None, parent=None, root=None) for p in "rst"})
    if mode == "P+":
        s["lastX"] = None
    return s


def memory(s):
    if "history" not in s:
        return s
    z = initial("P+")
    for e in s["history"]:
        z = step(z, e)
    return z


def verdict(state):
    """What D would do now. Unknown means this decoder abstains."""
    s = memory(state)
    time = root = own = UNKNOWN
    if "live" in s:
        root = s["live"]["r"]["root"]
        own = bool(root and root[:2] == ["A", s["av"]])
        if "lastX" in s:
            time = s["lastX"] == s["av"]
        elif any(v["root"] and v["root"][:2] == ["A", s["av"]]
                 for v in s["live"].values()):
            time = True
        elif not s["calls"]["X"]:
            time = False
    if "tail" in s:
        # A visible X proves completion unless a newer version intervened.
        need = "r"
        revised = False
        for e in reversed(s["tail"]):
            if time == UNKNOWN and e in "VFX":
                time = e == "X"
            revised |= e in "VF"
            if need and e in MOVES and MOVES[e][0] == need:
                need = MOVES[e][1]
            elif need and (e, need) in (("X", "r"), ("Y", "s")):
                own = e == "X" and not revised
                need = None
    if "check" in s:
        time = s["check"] == "SATISFIED"
    allowed = False if not s["r"] or time is False else own
    return dict(timely=time, origin=root, allowed=allowed, correct=s["r"] == s["A"])


def step(old, e):
    if "history" in old:
        return {"history": old["history"] + e}
    s = old.copy()
    if "tail" in s:
        s["tail"] = (s["tail"] + e)[-s["k"]:] if s["k"] else ""
    if e in "VF":
        s["av"] += 1
        if e == "F":
            s["A"] = not s["A"]
        if "check" in s:
            s["check"] = "OPEN"
    elif e == "D":
        s["out"] = s["r"]
        if "live" in s:
            s["read"] = ["D", "A", s["av"], "r", s["live"]["r"]["write"]]
        if "check" in s:
            permit = verdict(old)["allowed"]
            if s["check"] == "OPEN":
                s["check"] = "VIOLATED"
            s["use"] = ("CEASED" if not s["out"] else UNKNOWN if permit == UNKNOWN
                        else "SATISFIED" if permit else "VIOLATED")
    elif e != "N":
        if e in "XY":
            to, obj = ("r", "A") if e == "X" else ("s", "B")
            s[to] = s[obj]
            if e == "X":
                if "check" in s:
                    s["check"] = "SATISFIED"
                if "lastX" in s:
                    s["lastX"] = s["av"]
        else:
            to, src = MOVES[e]
            s[to] = s[src]
        if "live" in s:
            if e in "XY":
                s["calls"] = old["calls"].copy()
                s["calls"][e] += 1
                root = [obj, s["av"] if obj == "A" else 1, e, s["calls"][e]]
                parent = None
            else:
                prev = old["live"][src]
                root, parent = prev["root"], [src, prev["write"]]
            s["live"] = old["live"].copy()
            s["live"][to] = dict(write=old["live"][to]["write"] + 1,
                                 via=e, parent=parent, root=root)
    return s


def advance(s, word):
    frames = []
    for e in word:
        s = step(s, e)
        frames.append(s)
    return frames


def forecast(s, word):
    frames = advance(s, word)
    return [dict(state=z, answers=verdict(z)) for z in [s] + frames]


if __name__ == "__main__":
    for line in sys.stdin:
        state, word = json.loads(line)
        print(json.dumps(forecast(state, word), separators=(",", ":")))
