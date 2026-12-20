"""Finite experiment, using MW-003 as an oracle, plus separate saturation checks."""
from collections import Counter
import gzip
import json
from itertools import combinations
from pathlib import Path
import sys

import memory as m
import partitions as p
from original import judge


def save(path,data):
    if path.suffix==".gz":
        raw=json.dumps(data, ensure_ascii=False, separators=(",",":"),sort_keys=True).encode()
        # Stable gzip header, independent of path and clock.
        with path.open("xb") as file:
            with gzip.GzipFile(filename="",mode="wb",mtime=0,fileobj=file) as f:
                f.write(raw)
    else:
        path.write_text(json.dumps(data,ensure_ascii=False,indent=2,sort_keys=True)+"\n")


def observed(h):
    rec=judge.inspect(h)
    f=rec["facts"]
    base=tuple(f[k] for k in ("av","A","r","s","t"))
    x=rec["answers"]
    root=x["origin"] and tuple(x["origin"])
    live=[v["root"] for v in rec["flow"]["live"].values()]
    # The reference uses positions in an ordered list of distinct raw calls.
    names=[]
    tags=[]
    for src in live:
        if src is None:
            tags.append(None)
        else:
            if src not in names:
                names.append(src)
            tags.append((src[0],src[1],names.index(src)))
    return base, {"1":x["timely"],"2":x["allowed"],"3":x["correct"],
                  "4":root and root[:2],"5":root,"O":root and root[0],
                  "L":tuple(tags),"E":tuple((t[0],t[2]) if t else None for t in tags)}


def verify_short(out):
    hs=p.words(4)
    reference={h:[observed(h+u)[1] for u in m.PROBES] for h in hs}
    base={h:observed(h)[0] for h in hs}
    summary={}
    for q in m.SETS+m.EXTRAS:
        cert=p.certificates(q)
        seen=set()
        lengths=Counter()
        for row in cert:
            profiles=set()
            for group in row["classes"]:
                key=tuple(tuple(r[i] for i in q) for r in group["answers"])
                assert key not in profiles
                profiles.add(key)
                for h in group["members"]:
                    assert h not in seen and row["M0"]==base[h]
                    seen.add(h)
                    assert key==tuple(tuple(r[i] for i in q) for r in reference[h]), (h,q)
            lengths.update(u for _,_,u in row["pairs"])
        assert seen==set(hs)
        summary[q]=dict(p.stats(q), pairs=sum(lengths.values()), separators=lengths)
        save(out/("Q"+(q or "empty")+".json.gz"),cert)
    save(out/"summary.json",summary)
    print("PASS exact partitions",len(summary),"sets",len(hs),"histories",
          len(hs)*len(m.PROBES),"full-history probe runs",flush=True)


def verify_bound(out):
    results={}
    for q in ["","1","2","3","12","13","23","123","O","123O","123E"]:
        n=p.structural_bound(q)
        family=p.split(p.saturation(q,3))
        b,classes=max(family.items(),key=lambda x:len(x[1]))
        assert len(classes)==n and p.bits(n)==p.width(q)
        witnesses=[]
        for h,mem in classes:
            assert observed(h)[0]==b
            for u,answer in zip(m.PROBES,m.profile(q,(b,mem))):
                assert answer=={i:observed(h+u)[1][i] for i in q}
        for (h,x),(k,y) in combinations(classes,2):
            sep=m.separator(q,(b,x),(b,y))
            assert sep
            witnesses.append(dict(H=[h,k],**sep))
        results[q]=dict(M0=b,states=classes,peak=n,bits=p.bits(n),witnesses=witnesses)
    save(out/"bounds.json",results)
    table={}
    for q in ["4","1234","L","1234L"]:
        family=p.split(p.saturation(q,8))
        table[q]=[]
        for version in range(1,9):
            counts=[(b,len(v)) for b,v in family.items() if b[0]==version]
            peak=max(n for _,n in counts)
            table[q].append(dict(version=version,peak=peak,bits=p.bits(peak),counts=counts))
    save(out/"versions.json",table)
    print("PASS closed graphs, fixed-base witnesses and versions 1..8",flush=True)


def verify_examples(out):
    pairs=[("FX","FXR"),("CN","YCN"),("XYC","XYR"),("XC","XXC"),
           ("XC","XCX"),("VX","XV"),("NXC","XXC"),("VXYR","XVYR")]
    rows=[]
    for a,b in pairs:
        assert observed(a)[0]==observed(b)[0]
        record=dict(H=[a,b], results={})
        for q in m.SETS+m.EXTRAS:
            x,y=[m.run(q,h) for h in (a,b)]
            sep=m.separator(q,x,y)
            assert bool(sep)==(x!=y)
            record["results"][q]=dict(memory=[x[1],y[1]],separator=sep)
        rows.append(record)
    save(out/"cases.json",rows)
    print("PASS identity controls",flush=True)


def main(out):
    assert __debug__
    out.mkdir(exist_ok=False)
    verify_short(out)
    verify_bound(out)
    verify_examples(out)


if __name__=="__main__":
    main(Path(sys.argv[1]))
