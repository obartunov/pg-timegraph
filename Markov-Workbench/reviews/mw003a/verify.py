"""Audit class membership, responses and shortest tests using backward slicing."""
from pathlib import Path
from itertools import product,combinations
from collections import defaultdict,Counter
import json,sys,hashlib
HERE=Path(__file__).parent.resolve()
assert __debug__
fixed='--fixed' in sys.argv
manifest='fixed.sha256' if fixed else 'core.sha256'
sys.path.insert(0,str(HERE))
import layers
def matches(p):
    return p.is_dir() and all((p/x[66:]).is_file() and hashlib.sha256((p/x[66:]).read_bytes()).hexdigest()==x[:64] for x in (HERE/manifest).read_text().splitlines())
SRC=next(p for p in (HERE.parents[1]/'work').glob('MW-003a*') if matches(p))
sys.path.insert(0,str(SRC))
import memory as m, partitions as impl, original
alpha='XYCRTVFNIG'
basic=[''.join(s) for n in range(6) for s in combinations('12345',n)]
extras=['O','123O','123E','L','1234L']
probes=['D','RD','GD','XD','YRD']
allshort=['D']+[e+'D' for e in alpha]
def inspect(h):
    # Reconstruct a root from the scan of reaching writes in reverse.
    def source(slot):
        for j in range(len(h)-1,-1,-1):
            e=h[j]
            if e=='X' and slot=='r':
                p=h[:j]
                return p.count('F')%2==0,('A',p.count('V')+p.count('F')+1,'X',p.count('X')+1),j
            if e=='Y' and slot=='s':return True,('B',1,'Y',h[:j].count('Y')+1),j
            slot={('I','t'):'r',('G','r'):'t',('C','s'):'r',('R','r'):'s',('T','r'):'s'}.get((e,slot),slot)
        return False,None,None
    rows=[source(i) for i in 'rst']
    a=h.count('F')%2==0
    v=h.count('F')+h.count('V')+1
    base=(v,a,*(r[0] for r in rows))
    seen=h.rfind('X')>max(h.rfind('F'),h.rfind('V'))
    val,root,_=rows[0]
    permit=bool(val and root and root[:2]==('A',v))
    ids=[]
    for _,obj,i in rows:
        if obj and i not in ids: ids.append(i)
    E=tuple((obj[0],ids.index(i)) if obj else None for _,obj,i in rows)
    L=tuple((*obj[:2],ids.index(i)) if obj else None for _,obj,i in rows)
    return base,dict(zip('12345OEL',[seen,permit,val==a,root and root[:2],root,root and root[0],E,L]))
def projection(q,r):return {j:r[j] for j in q}
def restricted(q,obs):return tuple(tuple(row[j] for j in q) for row in obs)
def shortest(q,h,k):
    for u in allshort:
        if projection(q,inspect(h+u[:-1])[1])!=projection(q,inspect(k+u[:-1])[1]):return len(u)
    return 3
def expected_bits(q,maxima):return None if any(i in q for i in '45L') else (maxima[q]-1).bit_length()
def run():
    assert set(m.SETS)==set(basic) and set(extras)<=set(m.EXTRAS)
    bounds=layers.run()
    words=[''.join(x) for size in range(5) for x in product(alpha,repeat=size)]
    refs={}
    for h in words:
        base,result=inspect(h)
        refs[h]=base,[inspect(h+u[:-1])[1] for u in probes]
        assert original.read(h)==(base,tuple(result[j] for j in '12345'))
    groups={}
    npairs=0
    for q in basic+extras:
        expected=defaultdict(lambda:defaultdict(set))
        for h,(base,answers) in refs.items():
            state=m.run(q,h)
            if fixed:
                restored=json.loads(json.dumps(state))
                assert m.run(q,'',restored)==state
                assert m.decide(q,restored)==projection(q,answers[0])
            expected[base][restricted(q,answers)].add(h)
            assert base==state[0]
            assert m.profile(q,state)==[projection(q,row) for row in answers],(q,h,state)
        n=sum(len(v) for v in expected.values())
        peak=max(map(len,expected.values()))
        row=impl.stats(q)
        width=expected_bits(q,bounds['peaks'])
        assert row['classes']==n and row['peak']==peak and row['bases']==len(expected)
        assert len(expected[row['worst']])==peak and row['bits']==(peak-1).bit_length()
        assert row['globalBits']==width
        certs=impl.certificates(q)
        assert len(certs)==len(expected) and set(z['M0'] for z in certs)==set(expected)
        lengths=Counter()
        for z in certs:
            base=z['M0']
            classes=z['classes']
            assert len(classes)==len(expected[base])
            for c in classes:
                h=c['H']
                assert m.run(q,h)==(base,c['memory'])
                assert h in c['members'] and set(c['members'])==expected[base][restricted(q,refs[h][1])]
                assert len(c['members'])==len(set(c['members']))
                assert c['answers']==[projection(q,t) for t in refs[h][1]]
            assert [(i,j) for i,j,u in z['pairs']]==list(combinations(range(len(classes)),2))
            for i,j,u in z['pairs']:
                h,k=classes[i]['H'],classes[j]['H']
                truth=[projection(q,inspect(w+u[:-1])[1]) for w in (h,k)]
                assert truth[0]!=truth[1] and u.endswith('D')
                if len(u)>1:assert shortest(q,h,k)==len(u)
                assert m.separator(q,(base,classes[i]['memory']),(base,classes[j]['memory']))==dict(U=u,answers=truth)
                lengths[len(u)]+=1
                npairs+=1
        groups[q]=dict(classes=n,peak=peak,bits=row['bits'],globalBits=width,shortest=dict(lengths))
        print(q,groups[q],flush=True)
    for q in layers.finite:
        if q=='E':continue
        samples=bounds['evidence'][q]['prefixes']
        states=[m.run(q,h) for h in samples]
        assert len({b for b,_ in states})==1 and len(set(states))==bounds['peaks'][q]
        assert len({restricted(q,[inspect(h+u[:-1])[1] for u in probes]) for h in samples})==len(samples)
        assert impl.structural_bound(q)==len(samples)
    for n in (1,2,7,32,129):
        for q in ('4','5','L','1234L'):
            hs=['X'*(j+1) if q=='5' else 'V'*j+'X'+'V'*(n-1-j) for j in range(n)]
            states=[m.run(q,h) for h in hs]
            assert len({b for b,_ in states})==1
            assert len({tuple(m.decide(q,s).values()) for s in states})==n
    print('shortest certificates',npairs)
    layers.save('grid-fixed.json' if fixed else 'grid.json',dict(prefixes=len(refs),probes=probes,groups=groups,pairs=npairs))
if __name__=='__main__':run()
