"""Independent prefix classification by symbolic assignment and residual truth tables."""
from pathlib import Path
from collections import Counter
import hashlib, itertools, json, sys
HERE=Path(__file__).resolve().parent
WORK=HERE.parents[1]/'work'
if not __debug__: raise RuntimeError('Assertions required')
def match(p):
    return all((p/x[66:]).is_file() and hashlib.sha256((p/x[66:]).read_bytes()).hexdigest()==x[:64] for x in (HERE/'core.sha256').read_text().splitlines())
SRC=next(p for p in WORK.glob('MW-003*') if match(p))
sys.path.insert(0,str(SRC))
import machine as impl
import isolation

alpha='XYCRTVFNIG'
modes=('M0','M1','M2','P','P+','M3','M4','compact')
questions=('timely','origin','allowed','correct')
suffixes=['D']+[e+'D' for e in alpha]
def dump(x):return json.dumps(x,sort_keys=True,separators=(',',':'))
def save(filename,obj):
    data=(json.dumps(obj,sort_keys=True,indent=2)+'\n').encode()
    file=HERE/filename
    if file.exists(): assert file.read_bytes()==data
    else:
        with file.open('xb') as f:f.write(data)
    print(filename,hashlib.sha256(data).hexdigest(),flush=True)
def source_bits(w):
    # A symbolic register contains the event position of its defining test.
    r=s=t=None
    for j,e in enumerate(w):
        if e=='X':r=j
        elif e=='Y':s=j
        elif e=='C':s=r
        elif e in 'RT':r=s
        elif e=='I':t=r
        elif e=='G':r=t
    def resolve(j):
        if j is None:return (False,None)
        op=w[j]
        if op=='Y':return (True,['B',1,'Y',w[:j].count('Y')+1])
        return (w[:j].count('F')%2==0,['A',1+w[:j].count('F')+w[:j].count('V'),'X',w[:j].count('X')+1])
    return dict(zip('rst',map(resolve,(r,s,t))))
def inspect(w):
    x=source_bits(w)
    av=1+w.count('F')+w.count('V')
    truth=w.count('F')%2==0
    current=w.rfind('X')>max(w.rfind('V'),w.rfind('F'))
    val,origin=x['r']
    allowed=bool(val and origin and origin[0]=='A' and origin[1]==av)
    answers=dict(timely=current,origin=origin,allowed=allowed,correct=truth==val)
    end=w.endswith('D')
    base=dict(A=truth,B=True,av=av,bv=1,out=val if end else None,**{k:v for k,(v,_) in x.items()})
    duties=dict(check='SATISFIED' if current else ('VIOLATED' if end else 'OPEN'),
                use='OPEN' if not end else ('CEASED' if not val else ('SATISFIED' if allowed else 'VIOLATED')))
    # Write numbers by counting destinations in the word, independent of the reducer.
    ops={'r':'XRTG','s':'YC','t':'I'}
    srcs={'G':'t','R':'s','T':'s','I':'r','C':'r'}
    def number(slot,word):return sum(word.count(op) for op in ops[slot])
    live={}
    for slot in 'rst':
        j=max(w.rfind(op) for op in ops[slot])
        last=w[j] if j>=0 else None
        src=srcs.get(last)
        parent=[src,number(src,w[:j])] if src else None
        live[slot]=dict(write=number(slot,w),via=last,parent=parent,root=x[slot][1])
    seen=dict(X=w.count('X'),Y=w.count('Y'))
    read=['D','A',av,'r',number('r',w)] if end else None
    P=dict(base,calls=seen,live=live,read=read)
    last=w[:w.rfind('X')] if 'X' in w else None
    plus=dict(P,lastX=None if last is None else 1+last.count('F')+last.count('V'))
    compact=dict(base,source={p:z[1] for p,z in x.items()},counts=seen,checked=current)
    return answers,{'M0':base,'M1':dict(base,k=2,tail=w[-2:]),'M2':dict(base,**duties),
                    'P':P,'P+':plus,'M3':dict(P,**duties),'M4':dict(history=w),'compact':compact}
def next_compact(old,e):
    a=old.copy()
    if e=='D':a['out']=old['r']
    elif e in 'VF':
        a['av']+=1
        a['A']^=(e=='F')
        a['checked']=False
    elif e in 'XY':
        a['source']=old['source'].copy()
        a['counts']=old['counts'].copy()
        a['counts'][e]+=1
        if e=='X':
            a['r']=a['A']
            a['checked']=True
            a['source']['r']=['A',a['av'],'X',a['counts']['X']]
        else:
            a['s']=True
            a['source']['s']=['B',1,'Y',a['counts']['Y']]
    elif e!='N':
        src,dest={'C':'rs','I':'rt','G':'tr','R':'sr','T':'sr'}[e]
        a[dest]=old[src]
        a['source']=old['source'].copy()
        a['source'][dest]=old['source'][src]
    return a
def answer_compact(a):
    orig=a['source']['r']
    return dict(timely=a['checked'],origin=orig,allowed=bool(a['r'] and orig and orig[:2]==['A',a['av']]),correct=a['A']==a['r'])
def step(m,state,e):return next_compact(state,e) if m=='compact' else impl.step(state,e)
def decode(m,state):return answer_compact(state) if m=='compact' else impl.verdict(state)

def exhaustive():
    stats={m:dict(unknown=Counter(),inexact=Counter(),collisions={},closure=None,updates=0) for m in modes}
    groups={m:{} for m in modes}
    reps={m:{} for m in modes}
    words=[''.join(t) for length in range(5) for t in itertools.product(alpha,repeat=length)]
    for h in words:
        truth,s=inspect(h)
        for m in modes:
            if not h and m!='compact':assert s[m]==impl.initial(m)
            rep=groups[m].setdefault(dump(s[m]),h)
            reps[m][h]=rep
            check=decode(m,s[m])
            assert all(check[q] in (truth[q],'UNKNOWN') for q in questions)
    for u in suffixes:
        by_h={}
        for h in words:
            _,states=inspect(h)
            truth,expected=inspect(h+u)
            by_h[h]=truth
            middle=inspect(h+u[0])[1] if len(u)>1 else expected
            for m in modes:
                stats_m=stats[m]
                rep=reps[m][h]
                if rep!=h:
                    for q in questions:
                        if truth[q]!=by_h[rep][q] and q not in stats_m['collisions']:
                            stats_m['collisions'][q]=dict(H=[rep,h],U=u,answers=[by_h[rep][q],truth[q]])
                    if not stats_m['closure']:
                        prev=inspect(rep+u[0])[1][m]
                        if middle[m]!=prev:
                            stats_m['closure']=dict(H=[rep,h],e=u[0],states=[prev,middle[m]])
                f=states[m]
                for i,e in enumerate(u):
                    f=step(m,f,e)
                    want=(middle if i==0 else expected)[m]
                    stats_m['updates']+=1
                    if f!=want:
                        assert m=='M2' and e=='D' and f['use']=='UNKNOWN' and dict(f,use=want['use'])==want
                        stats_m['inexact'][e]+=1
                forecast=decode(m,f)
                for q,v in forecast.items():
                    if v=='UNKNOWN':stats_m['unknown'][q]+=1
                    else:assert v==truth[q],(m,h,u,q,v,truth[q])
    for m in modes:
        stats[m]['classes']=len(groups[m])
        print(m,stats[m]['classes'],stats[m]['inexact'],list(stats[m]['collisions']),stats[m]['unknown'],flush=True)
    save('classes.json',dict(histories=len(words),suffixes=suffixes,stats=stats))
if __name__=='__main__':exhaustive()
