"""Finite audit by independent truth tables and observation collisions."""
from pathlib import Path
import collections,hashlib,itertools,json,sys
D=Path(__file__).parent.resolve()
manifest=D/(sys.argv[1] if len(sys.argv)>1 else 'model.sha256')
assert __debug__
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def matches(p):
    return p.is_dir() and all(sha(p/line[66:])==line[:64] for line in manifest.read_text().splitlines())
src=next(p for p in (D.parents[1]/'work').glob('MW-002*') if matches(p))
sys.path.insert(0,str(src))
from research import api
from scenarios import settings,observe

def canonical(x):return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'))
def digest(x):return hashlib.sha256(canonical(x).encode()).hexdigest()
C=dict(target='A',other='B',key='a',second='b',wanted='2',different='1')
early=['X','D']
late=['D','X']
own=dict(object='A@v1',site='check.slot')
old=dict(object='A@v0',site='diagnostic.slot')
def answers(t=True,r=False,n=False,s=True):
    return dict(timely=t,read=r,necessary=n,protected=t and r and n,correct=True,flip_result=not n,swap_result=s)
tables={
('time','fixed'):[(dict(pair=early),answers()),(dict(pair=late),answers(False))],
('identity','fixed'):[(dict(pair=early,owner=obj,reads=[]),answers(obj==own)) for obj in [own,old]],
('decision','fixed'):[
    (dict(pair=early,owner=own,reads=['X.ret'],opcode='x',flip=False,swap=False),answers(True,True,True,False)),
    (dict(pair=early,owner=own,reads=[],opcode='1',flip=True,swap=True),answers()),
    (dict(pair=early,owner=own,reads=['row.value'],opcode='test(doc[A])',flip=True,swap=False),answers(s=False))],
('gate','fixed'):[
    (dict(pair=early,owner=own,reads=['X.ret','Y.ret','register'],opcode='x | (b & y)',bit=b,
          flip=bool(b),both=False,swap=bool(b)),answers(True,True,b==0,bool(b))) for b in [0,1]]}
for k in ('s1','s2','old','new','open'):
    tables['route',k]=[]
    for q in ([True] if k in ('s1','old') else [True,False]):
        for match in [True,False]:
            obj=dict(object='1@v1' if match else '2@v1',site='check.slot')
            facts=dict(pair=['S','X'],owner=obj,port='Q' if q else 'R',receipt=q)
            table=dict(input=True,queue=q,transfer=q,completed=True,match=match)
            tables['route',k].append((facts,table))

def sample(case,tag,f):
    events={e:dict(kind=k,value=True) for e,k in [('D','decide'),('E','emit'),('R','receive'),('X','check')]}
    if case in ('gate','identity'):events['Y']=dict(kind='check',value=True)
    if case=='gate':
        for e,k in zip('FGSUV',['decide','emit','receive','load','load']):events[e]=dict(kind=k,value=True)
    if case=='route':
        events=dict(R=dict(kind='form'),S=dict(kind='form'),U=dict(kind='receive.Q'),
                    X=dict(kind='check',value=False),Y=dict(kind='check',value=True))
    return dict(case=case,knowledge=tag,context=C,projection=dict(events=events,facts=f))
def subsets(fields):
    for n in range(len(fields)+1):
        for v in itertools.combinations(fields,n):yield frozenset(v)
def view(f,cols):return {k:f[k] for k in f if k in cols}
def groups(rows,cols,q):
    part=collections.defaultdict(set)
    for f,a in rows:part[canonical(view(f,cols))].add(a[q])
    return len(part),sum(len(bucket)>1 for bucket in part.values())
def check_partition(r,rows,cols,q):
    count,bad=groups(rows,cols,q)
    assert (r['classes'],r['mixed'],r['determines'])==(count,bad,bad==0)
def sets(xs):return {frozenset(s) for s in xs}
def minimal_conflict_sets(universe,conflicts,minimum):
    solutions=set()
    for s in subsets(universe):
        if minimum and solutions and len(s)>len(next(iter(solutions))):break
        if all(s & c for c in conflicts) and not any(t<=s for t in solutions):solutions.add(s)
    return solutions
def ask(p,q):return api('project',dict(slice=p,question=q))
def paths(a,b):return {k for k in a if a[k]!=b[k]}
counts=collections.Counter()
record=hashlib.sha256()
for (case,tag),rows in tables.items():
    columns=rows[0][0].keys()
    questions=rows[0][1].keys()
    m=api('matrix',sample(case,tag,{}))
    assert len(m['rows'])==6
    levels=[[],['pair'],['owner'],['reads','port'],['opcode'],['bit']]
    visible=set()
    for row,extra in zip(m['rows'],levels):
        visible.update(set(extra)&columns)
        assert set(row['columns'])==visible
        for q in questions:
            check_partition(row['results'][q],rows,visible,q)
            counts['matrix']+=1
    for fields in subsets(columns):
        seen=set()
        for f0,_ in rows:
            f=view(f0,fields)
            key=canonical(f)
            if key in seen:continue
            seen.add(key)
            spec=sample(case,tag,f)
            counts['projections']+=1
            ws=[(u,a) for u,a in rows if view(u,fields)==f]
            for q in questions:
                r=ask(spec,q)
                counts[r['status']]+=1
                record.update(digest(r).encode())
                values={a[q] for _,a in ws}
                assert r['basis']['compatible']==len(ws)
                check_partition(r['determinacy'],rows,fields,q)
                support=set()
                if len(values)==1:
                    v=next(iter(values))
                    assert r['status']=='VALID' and r['answer'] is v
                    opposite=[paths(f,view(u,fields)) for u,a in rows if a[q]!=v]
                    support=minimal_conflict_sets(fields,opposite,False)
                else:
                    assert r['status']=='UNKNOWN' and 'answer' not in r and r['alternatives']==[False,True]
                    assert {w['value'] for w in r['witnesses']}==values
                    assert all(w['same_projection']==digest(spec['projection']) for w in r['witnesses'])
                assert sets(r['support'])==support
                conflicts=[paths(u,v) for (u,a),(v,b) in itertools.combinations(ws,2) if a[q]!=b[q]]
                minima=minimal_conflict_sets(columns-fields,conflicts,True)
                assert sets(r['refinement']['minimum_sets'])==minima
                assert r['refinement']['cost']==len(next(iter(minima)))
                if q in ('queue','transfer'):
                    assert ('conditional_on' in r)==(tag=='old' and not ({'port','receipt'} & fields))
            if tag in ('s1','old','open'):
                to='s2' if tag=='s1' else 'new'
                report=api('compare',dict(slice=spec,to=to))
                assert report['same_log'] and (report['before']['run']==report['after']['run'])==(tag!='s1')
                for q in questions:
                    z=report['questions'][q]
                    for name,target in [('old',spec),('new',dict(spec,knowledge=to))]:
                        ref=ask(target,q)
                        assert all(ref[t]==v for t,v in z[name].items())
                    assert bool(z['recheck'])==(q in ('queue','transfer') and not ({'port','receipt'}&fields))
                    counts['compared']+=1
print('Audit',counts)
out=dict(manifest=sha(manifest),counts=dict(counts),reply_digest=record.hexdigest(),gate=[],route=[])
for b,atom in itertools.product([0,1],['both','flip','swap','bit']):
    s=settings('gate',b,'code')
    s['columns'].append(atom)
    spec=observe(s)
    r=ask(spec,'necessary')
    expected='UNKNOWN' if atom=='both' else 'VALID'
    assert r['status']==expected and r.get('answer')==(None if atom=='both' else b==0)
    out['gate'].append(dict(n=b,atom=atom,slice=spec,result={k:r[k] for k in ['status','answer','refinement','witnesses'] if k in r}))
for k in ('s1','s2','old','open','new'):
    spec=observe(settings('route',0,'binding',k))
    r=ask(spec,'queue')
    out['route'].append(dict(tag=k,slice=spec,result={x:r[x] for x in ('status','answer','conditional_on','witnesses','refinement','depends') if x in r},rule=r['basis']['rule']))
s=settings('gate',0,'code')
s['columns']+=['swap','flip','bit']
req=dict(slice=observe(s),question='necessary')
v=api('view.save',dict(history=[req],cursor=0))
r=api('view.open',json.loads(canonical(v)))
out['sorting']=dict(request=req,before=ask(req['slice'],'necessary')['support'],after=ask(json.loads(canonical(req))['slice'],'necessary')['support'],
                    opened='result' in r,reason=r.get('reason'))
print('Sorted keys view opened',out['sorting']['opened'])
print('Rule queue',out['route'][0]['rule'])
dest=D/(manifest.stem+'-report.json')
data=json.dumps(out,ensure_ascii=False,indent=2,sort_keys=True)+'\n'
if dest.exists():assert data==dest.read_text()
else:dest.write_text(data)
