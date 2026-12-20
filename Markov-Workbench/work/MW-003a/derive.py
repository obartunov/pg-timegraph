"""Contract residuals -> partition refinement -> check against packed controller.
No packed flags, class bound or separating words as input to refinement.
"""
from collections import Counter
import json
from pathlib import Path
import sys
import memory as m

# Manual domain abstraction for the two original obligations. Actual version
# stays in M0. Here we retain equality to it, not its absolute number.
INIT = ((True,False,False,False), "OPEN", ("empty",)*3)
PARAMETERS = dict(C="rs", R="sr", T="sr", I="rt", G="tr")


def move(s, op):
    (a,*bits), check, sources = s
    roots = list(sources)
    if op in ("V","F"):
        a ^= op=="F"
        check="OPEN"
        roots=["expired" if v=="current" else v for v in roots]
    elif op=="X":
        check="SATISFIED"
        bits[0],roots[0]=a,"current"
    elif op=="Y":
        bits[1],roots[1]=True,"other"
    elif op in PARAMETERS:
        i,j=map("rst".index,PARAMETERS[op])
        bits[j],roots[j]=bits[i],roots[i]
    return (a,*bits),check,tuple(roots)


def terminal(s):
    (a,r,_,_),check,roots=s
    use="CEASED" if not r else "SATISFIED" if roots[0]=="current" else "VIOLATED"
    return check=="SATISFIED",use=="SATISFIED",r==a


def number(items):
    ids={}
    return [ids.setdefault(key,len(ids)) for key in items]


def derive():
    states=[INIT]
    words=[""]
    index={INIT:0}
    edges=[]
    for i,s in enumerate(states):
        row=[]
        for e in m.ALPHABET:
            t=move(s,e)
            if t not in index:
                index[t]=len(states)
                states.append(t)
                words.append(words[i]+e)
            row.append(index[t])
        edges.append(row)
    result={}
    for q in ["","1","2","3","12","13","23","123"]:
        initial=[(s[0],tuple(terminal(s)[int(j)-1] for j in q)) for s in states]
        blocks=number(initial)
        trace=[len(set(blocks))]
        while True:
            new=number((blocks[i],tuple(blocks[j] for j in row)) for i,row in enumerate(edges))
            trace.append(len(set(new)))
            if new==blocks:
                break
            blocks=new
        # Compare AFTER fixed point. Also verify the homomorphism on every edge.
        codes=[m.run(q,w)[1] for w in words]
        assert blocks==number((s[0],c) for s,c in zip(states,codes))
        table={}
        for i,s in enumerate(states):
            b=(1,*s[0])
            assert tuple(m.decide(q,(b,codes[i])).values())==initial[i][1]
            for e,j in zip(m.ALPHABET,edges[i]):
                t,k=m.step(q,(b,codes[i]),e)
                assert t[1:]==states[j][0] and k==codes[j]
            table.setdefault(blocks[i],dict(base=s[0],code=codes[i],H=words[i],
                            answers=initial[i][1],next=[blocks[j] for j in edges[i]]))
        peak=max(Counter(v["base"] for v in table.values()).values())
        result[q]=dict(trace=trace,peak=peak,quotient=list(table.values()))
    return dict(columns=m.ALPHABET,states=len(states),edges=len(states)*len(m.ALPHABET),sets=result)


if __name__=="__main__":
    data=derive()
    print(data["states"],data["edges"],{q:(x["trace"],x["peak"]) for q,x in data["sets"].items()})
    Path(sys.argv[1]).write_text(json.dumps(data,indent=2,sort_keys=True)+"\n")
