"""Finite-state proof for the bounded families. No imports from MW-003a.

Encode each live test instance by a set of register positions that currently
contain that instance. Positions outside the blocks have no test instance.
A root from X has kind a (other) or + (positive, current). Y has kind b.
"""
from pathlib import Path
from collections import defaultdict,deque
from itertools import combinations
import json
D=Path(__file__).parent.resolve()
assert __debug__
small=[''.join(t) for i in range(4) for t in combinations('123',i)]
finite=small+['O','123O','E','123E']
alphabet='XYCRTVFNIG'
def save(path,data):
    p=D/path
    b=(json.dumps(data,sort_keys=True,indent=2)+'\n').encode()
    if p.exists():assert b==p.read_bytes()
    else:p.write_bytes(b)
def norm(blocks):return tuple(sorted((k,b) for k,b in blocks if b))
def at(blocks,i):return next(((kind,b) for kind,b in blocks if i&b),('-',0))
# Positions in sets are encoded by bits r=1,s=2,t=4.
def transition(s,e):
    truth,bits,seen,blocks=s
    if e in 'VF':
        return truth^(e=='F'),bits,False,norm([('a' if k=='+' else k,b) for k,b in blocks])
    if e=='N':return s
    if e in 'XY':
        dst=1 if e=='X' else 2
        value=truth if e=='X' else True
        new=[(k,b&~dst) for k,b in blocks]
        new.append(('b' if e=='Y' else ('+' if truth else 'a'),dst))
    else:
        dst,src={'C':(2,1),'I':(4,1),'R':(1,2),'T':(1,2),'G':(1,4)}[e]
        value=bool(bits&src)
        new=[(k,((b&~dst)|dst) if b&src else b&~dst) for k,b in blocks]
    return truth,((bits&~dst)|dst) if value else (bits&~dst),seen or e=='X',norm(new)
def obs(s,q):
    truth,bits,seen,blocks=s
    r,s1,t=[at(blocks,j) for j in (1,2,4)]
    def obj(kind):return 'a' if kind=='+' else kind
    assert not (s1[0]==t[0]=='+' and r[0]!='+')
    assert all(kind!='+' or (seen and truth) for kind,_ in blocks)
    data={'1':seen,'2':r[0]=='+','3':truth==bool(bits&1),'O':obj(r[0]),
          'E':norm([(obj(k),b) for k,b in blocks])}
    return tuple(data[k] for k in q)
def code(s,q):
    return tuple(obs(z,q) for z in (s,transition(s,'R'),transition(s,'G')))
def saturate(frontier):
    queue=deque(frontier)
    while queue:
        s=queue.popleft()
        for e in 'XYCRTNIG':
            t=transition(s,e)
            if t not in frontier:
                frontier[t]=frontier[s]+e
                queue.append(t)
    return frontier
def run():
    layers={}
    layer=saturate({(True,0,False,()):''})
    peaks={q:0 for q in finite}
    evidence={}
    relations={q:{} for q in finite}
    count=0
    summaries=[]
    while frozenset(layer) not in layers:
        version=len(layers)+1
        layers[frozenset(layer)]=version
        layer_peaks={}
        for q in finite:
            by=defaultdict(dict)
            for s,h in layer.items():
                k=code(s,q)
                by[s[:2]][k]=h
                for e in alphabet:
                    t=transition(s,e)
                    u=code(t,q)
                    assert relations[q].setdefault((s[:2],k,e),u)==u
                    count+=1
            base,group=max(by.items(),key=lambda g:len(g[1]))
            layer_peaks[q]=len(group)
            if len(group)>peaks[q]:
                peaks[q]=len(group)
                evidence[q]=dict(version=version,truth=base[0],value_mask=base[1],prefixes=sorted(group.values()))
        summaries.append(dict(version=version,states=len(layer),peaks=layer_peaks))
        nxt={}
        for s,h in layer.items():
            for e in 'VF':
                nxt.setdefault(transition(s,e),h+e)
        layer=saturate(nxt)
    summary=dict(repeats=layers[frozenset(layer)],layers=summaries,peaks=peaks,evidence=evidence,transitions=count)
    print(summaries,summary['repeats'])
    print(peaks,count)
    save('layers.json',summary)
    return summary
if __name__=='__main__':run()
