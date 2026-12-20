"""MW-003 Research API. The controller owns the histories, the worker never does."""
import json
from pathlib import Path
import sys
import hashlib

import isolation
import oracle
from machine import MODES, QUESTIONS, ALPHABET, initial
from audit import canonical, SUFFIXES

HERE = Path(__file__).resolve().parent
VERSION = "mw-memory/1"
EVENTS = dict(X="r ← X(A)", Y="s ← Y(B)", C="s ← r", R="r ← s", T="r ← port(s)",
              I="t ← r", G="r ← t", V="A′ ← A", F="A′ ← ¬A", N="пауза", D="if r → accept(A)")
NAMES = {"M0":"Значения", "M1":"Окно", "M2":"Обязательства", "P":"Происхождение",
         "P+":"Происхождение + последний X", "M3":"Связи и обязательства", "M4":"Журнал"}
ASK = dict(timely="Проверка вовремя?", origin="Откуда взят операнд?",
           allowed="Можно принять A?", correct="Выдача A верна?")
CASES = [
    ("Две проверки", "XYCNN", "XYNNN", "RD", "allowed"),
    ("Teodor · перезаписанная r", "XYIGCG", "XYIRCG", "RD", "allowed"),
    ("Teodor · восстановить s", "XYIGCG", "XYIRCG", "CRD", "allowed"),
    ("Проверка без живой копии", "VXYR", "XVYR", "D", "timely"),
    ("Устаревшая версия", "VX", "XV", "D", "allowed"),
    ("Повторное вычисление", "XCX", "XXC", "TD", "origin"),
    ("Передача", "XYC", "XYN", "TD", "origin"),
    ("Проверка с отказом", "FX", "FYR", "D", "correct"),
    ("След стёртого Y", "CN", "YCN", "YRD", "origin"),
    ("Предел декодера P", "XR", "XRN", "D", "timely"),
    ("Забыть старую запись", "NXY", "XNY", "CD", "origin"),
]


def require(test, message="Некорректный вход"):
    if not test:
        raise ValueError(message)


def word(h, end=False, limit=512):
    require(isinstance(h, str) and len(h) <= limit, "Слишком длинное слово")
    if end:
        require(h.endswith("D"), "Завершите продолжение одной D")
        h = h[:-1]
    require(set(h) <= set(ALPHABET), "Неизвестная операция или преждевременная D")


def conf(m,k):
    require(m in MODES and type(k) is int and 0 <= k <= 512, "Проверьте модель и окно")


def capsule(h,m,k):
    return dict(version=VERSION, mode=m, state=oracle.project(h,m,k))


def validate(c):
    require(set(c) == {"version","mode","state"} and c["version"] == VERSION)
    m,s = c["mode"],c["state"]
    conf(m,s.get("k",2))
    require(s.keys() == initial(m).keys(), "Изменена схема состояния")
    if m == "M4":
        word(s["history"])
        return
    require(all(type(s[key]) is bool for key in ("A","B","r","s","t")))
    require(s["B"] and s["out"] is None and type(s["bv"]) is int and s["bv"] == 1)
    def counter(n):
        return type(n) is int and 0 <= n <= 1024
    require(counter(s["av"]) and s["av"] > 0)
    if m == "M1":
        word(s["tail"],limit=s["k"])
    if "check" in s:
        require(s["check"] in ("SATISFIED","OPEN") and s["use"] == "OPEN")
    if "lastX" in s:
        require(s["lastX"] is None or counter(s["lastX"]))
    if "live" in s:
        require(set(s["live"])==set("rst") and s["read"] is None)
        require(set(s["calls"])==set("XY") and all(map(counter,s["calls"].values())))
        for v in s["live"].values():
            require(set(v)=={"write","via","parent","root"} and counter(v["write"]))
            require(v["via"] in (None,"X","Y","C","R","T","I","G"))
            p, r = v["parent"],v["root"]
            if p is not None:
                require(isinstance(p,list) and len(p)==2 and p[0] in ("r","s","t") and counter(p[1]))
            if r is not None:
                require(isinstance(r,list) and len(r)==4 and (r[0],r[2]) in (("A","X"),("B","Y"))
                        and counter(r[1]) and counter(r[3]))


def shortest(hs, q):
    for u in SUFFIXES + [x+y+"D" for x in ALPHABET for y in ALPHABET]:
        vals = [oracle.inspect(h+u)["answers"][q] for h in hs]
        if vals[0] != vals[1]:
            return dict(U=u, answers=vals)
    return None


def project(a):
    require(set(a)=={"H","mode","k","U","question"})
    hs, m, k, u, q = (a[x] for x in ("H","mode","k","U","question"))
    require(isinstance(hs,list) and len(hs)==2 and q in QUESTIONS)
    conf(m,k)
    for h in hs:
        word(h)
    word(u,True,32)
    cuts = [capsule(h,m,k) for h in hs]
    forecasts = [api("resume",dict(capsule=c,U=u))["frames"] for c in cuts]
    # The full-history control is revealed only after both predictions.
    frames = []
    first, loss, closure = None, None, None
    for i in range(len(u)+1):
        H = [h+u[:i] for h in hs]
        records = [oracle.inspect(h) for h in H]
        actual = [oracle.project(h,m,k,r) for h,r in zip(H,records)]
        guesses = [f[i] for f in forecasts]
        truth = [r["answers"][q] for r in records]
        pred = [g["answers"][q] for g in guesses]
        same = actual[0]==actual[1]
        if truth[0]!=truth[1] and first is None:
            first = i
        if not same and i and frames[-1]["same"] and closure is None:
            closure = i
        if same and loss is None and records[0]["answers"][q]!=records[1]["answers"][q]:
            loss = i
        frames.append(dict(i=i, event=u[i-1] if i else None, same=same, predicted=pred, truth=truth,
                           update=[g["state"]==s for g,s in zip(guesses,actual)],
                           actual=actual, worker=guesses, judge=records))
    witness = frames[0]["same"] and frames[-1]["truth"][0]!=frames[-1]["truth"][1]
    return dict(version=VERSION, request=a, cuts=cuts, frames=frames, witness=witness,
                firstDifferentNow=first, firstCollisionNow=loss, closureBreak=closure,
                shortest=shortest(hs,q), horizon=3,
                bytes=[len(canonical(c["state"]).encode()) for c in cuts])


def api(op, args=None):
    if op=="catalog":
        return dict(version=VERSION, events=EVENTS, modes=NAMES, questions=ASK,
                    cases=[dict(label=name,H=[a,b],U=u,question=q) for name,a,b,u,q in CASES])
    if op=="cut":
        word(args["H"])
        conf(args["mode"],args["k"])
        return capsule(args["H"],args["mode"],args["k"])
    if op=="resume":
        c = args["capsule"]
        validate(c)
        word(args["U"],True,32)
        return dict(version=VERSION,frames=isolation.resume(c["state"],args["U"]))
    if op in ("project","why"):
        return project(args)
    if op=="view.save":
        r = project(args["request"])
        i = args["cursor"]
        require(type(i) is int and 0<=i<len(r["frames"]))
        return dict(version=VERSION, request=r["request"], cursor=i,
                    digest=hashlib.sha256(canonical(r).encode()).hexdigest())
    if op=="view.open":
        require(args==api("view.save",args),"Смена версии или данных")
        return project(args["request"])
    raise ValueError("Неизвестная операция")


if __name__ == "__main__":
    try:
        print(canonical(api(sys.argv[1],json.load(sys.stdin) if sys.argv[1]!="catalog" else None)))
    except (ValueError,TypeError,KeyError,IndexError,AttributeError) as e:
        print(canonical(dict(status="MALFORMED",reason=str(e))))
        sys.exit(2)
