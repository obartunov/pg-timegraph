"""One programmatic API for the command line, Python and the browser."""
from pathlib import Path
from functools import lru_cache
import sys
import json

import memory as m
import partitions as p
from original import read

HERE=Path(__file__).resolve().parent
VERSION="mw-003a/1"
NAMES={"1":"Срок проверки", "2":"Можно принять A", "3":"Выдача верна",
       "4":"Объект и версия", "5":"Экземпляр проверки"}
CASES=[
    ("Копия в s", "YRIX", "YRIXC", "RD"),
    ("Проверка уже стёрта", "YRI", "YRIXR", "D"),
    ("Отрицательная A", "FX", "FXR", "D"),
    ("Номер стёртого Y", "CN", "YCN", "YRD"),
    ("Повторная X", "XC", "XXC", "D"),
    ("Общая или раздельная X", "XCX", "XXC", "RD"),
    ("Старая версия", "XV", "VX", "D"),
]
EVENTS=dict(X="r ← X(A)",Y="s ← Y(B)",C="s ← r",R="r ← s",G="r ← t",I="t ← r",
            T="r ← port(s)",V="новая A",F="новая ¬A",N="пауза",D="решение")


def require(ok, msg="Некорректный запрос"):
    if not ok:
        raise ValueError(msg)


def validate(q,h):
    require(q in m.SETS,"Нужны номера без повторов по возрастанию")
    require(isinstance(h,str) and len(h)<=512 and set(h)<=set(m.ALPHABET),
            "До D допустимы только буквы машины, до 512 операций")


def needs(q):
    fields=[]
    if "1" in q:
        fields.append("факт проверки текущей A")
    if "5" in q:
        fields.extend(["объект и версия источников","номера живых вызовов","счётчики X и Y"])
    elif "4" in q:
        fields.append("объект и версия источников")
    elif "2" in q:
        fields.append("метки положительного X текущей A")
    return fields


def description(q,s):
    mem=s[1]
    if m.small(q):
        c,flags=m.unpack(q,mem)
        n=p.width(q)
        return dict(code=format(mem,"0"+str(n)+"b") if n else "∅",
                    checked=c if "1" in q else None, flags=flags if "2" in q else None)
    return dict(checked=mem[0],roots=mem[1],calls=mem[2])


@lru_cache(maxsize=32)
def overview(q):
    row=p.stats(q)
    changes=[]
    for i in q:
        sub=q.replace(i,"")
        r=p.stats(sub)
        changes.append(dict(remove=i,remaining=sub,classes=r["classes"],bits=r["bits"],
                            merged=row["classes"]-r["classes"],needs=needs(sub)))
    # Concrete lower bound at a common M0, using arbitrary lengths for Q1..3.
    if m.small(q):
        blocks=p.split(p.saturation(q,1))
        base, reps=max(blocks.items(), key=lambda item:len(item[1]))
        domain="Все длины, достигается при версии 1"
    else:
        base=row["worst"]
        reps=[(hs[0],mem) for mem,hs in p.groups(q)[base].items()]
        domain="Сетка до четырёх событий"
    return dict(stats=row, deletions=changes, needs=needs(q),
                family=dict(domain=domain,base=base,
                  rows=[dict(H=h,memory=description(q,(base,mem)),probes=m.profile(q,(base,mem)))
                        for h,mem in reps]))


def forget(packet,to):
    """Project a saved capsule onto a subset without access to the prefix."""
    old=packet["q"]
    validate(old,"")
    validate(to,"")
    require(set(to)<=set(old),"Для добавления вопроса нужен исходный срез")
    base,mem=m.freeze(packet["state"])
    if m.small(old):
        c,flags=m.unpack(old,mem)
    else:
        c,roots,calls=mem
        flags=[bool(r and r[:2]==("A",base[0]) and bit)
               for bit,r in zip(base[2:],roots,strict=True)]
    if m.small(to):
        reduced=m.pack(to,c,flags)
    else:
        tags=roots if "5" in to else tuple(r and r[:2] for r in roots)
        reduced=(c if "1" in to else None,tags,calls if "5" in to else ())
    return dict(q=to,state=(base,reduced))


def observed_answer(h,u,q):
    _,v=read(h+u)
    return {i:v[int(i)-1] for i in q}


def project(a):
    q,hs,u=a["q"],a["H"],a["U"]
    require(isinstance(hs,list) and len(hs)==2)
    require(isinstance(u,str) and u.endswith("D"),"Продолжение заканчивается D")
    validate(q,u[:-1])
    for h in hs:
        validate(q,h)
    states=[m.run(q,h) for h in hs]
    require(states[0][0]==states[1][0],"Разные M0. Выберите пару с равным M0.")
    if "from" in a:
        packets=a["from"]
        require(isinstance(packets,list) and len(packets)==2)
        reduced=[forget(packet,q)["state"] for packet in packets]
        require(states==reduced,"Снимок не соответствует выбранным историям")
        states=reduced
    answers=[m.forecast(q,s,u) for s in states]
    reference=[observed_answer(h,u,q) for h in hs]
    if answers!=reference:
        raise RuntimeError("Расхождение с MW-003")
    equal=states[0]==states[1]
    witness=m.separator(q,*states)
    return dict(version=VERSION,q=q,H=hs,U=u,**overview(q),M0=states[0][0],
                cuts=[dict(q=q,state=z) for z in states],
                equivalent=equal, shortest=witness, answers=answers, reference=reference,
                memory=[description(q,s) for s in states],
                relations=[dict(objects=m.run("123O",h)[1],
                                relative=m.run("123E",h)[1],
                                versions=m.run("1234L",h)[1]) for h in hs])


def api(op,a=None):
    if op=="catalog":
        return dict(version=VERSION,questions=NAMES,events=EVENTS,probes=m.PROBES,
                    cases=[dict(label=name,H=[x,y],U=u) for name,x,y,u in CASES])
    if op=="batch":
        require(isinstance(a,list) and len(a)<=256)
        return [project(x) for x in a]
    if op in ("project","why"):
        return project(a)
    if op=="partition":
        validate(a["q"],"")
        return p.certificates(a["q"])
    if op=="cut":
        validate(a["q"],a["H"])
        return dict(q=a["q"],state=m.run(a["q"],a["H"]))
    if op=="forget":
        return forget(a["cut"],a["q"])
    if op=="resume":
        packet,u=a["cut"],a["U"]
        require(isinstance(u,str) and u.endswith("D"))
        validate(packet["q"],u[:-1])
        return m.forecast(packet["q"],packet["state"],u)
    if op=="view.save":
        r=project(a)
        return dict(version=VERSION,request={k:r[k] for k in ("q","H","U")})
    if op=="view.open":
        require(a.get("version")==VERSION,"Неизвестная версия")
        return project(a["request"])
    raise ValueError("Неизвестная операция")


if __name__=="__main__":
    try:
        answer=api(sys.argv[1],json.load(sys.stdin) if sys.argv[1]!="catalog" else None)
        print(json.dumps(answer,ensure_ascii=False))
    except (ValueError,TypeError,KeyError,AttributeError,IndexError) as e:
        print(json.dumps(dict(status="MALFORMED",reason=str(e)),ensure_ascii=False))
        sys.exit(2)
