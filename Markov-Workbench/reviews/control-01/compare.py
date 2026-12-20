"""Audit captured replies. This program never imports the implementation."""
import collections
import gzip
import hashlib
from itertools import product
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
if not __debug__: raise RuntimeError('No -O')
packet=(HERE/'packet.json').read_bytes()
assert hashlib.sha256(packet).hexdigest()=='204b9a37dba538ab3baf0f086d5a0e8a5cffff73ee038eb1d3039b76f808d375'
p=json.loads(packet)
data=gzip.decompress((HERE/'actual.json.gz').read_bytes())
assert hashlib.sha256(data).hexdigest()=='1cbce72cdf513da0fcf418ba9a9721d1bb3b2ee044007726d783edf0a2458fd7'
a=json.loads(data)
assert len(p['case_order'])==len(a)==13
totals=collections.Counter()
def alternatives(rows, key):
    vals=[r[key] for r in rows]
    return vals[0] if all(v==vals[0] for v in vals) else 'UNKNOWN'
def worlds(o):
    # Both keys and both values are present at each label. These are all assignments.
    docs=[dict(ochre='lake',mint='sea'),dict(ochre='sea',mint='lake')]
    F=set(o['formed'])
    D=set(o['delivered'])
    H={c['id'] for c in o['checks']}
    E=set(o['output'])
    U={86,94}
    def logs(L,full,upper): return [L] if full else [L,upper]   # only one unobserved label
    for d86,d94 in product(docs,repeat=2):
        doc={86:d86,94:d94}
        if not all(doc[f['id']][f['key']]==f['value'] for f in o['facts']): continue
        P={i for i in U if doc[i]['ochre']=='lake'}
        assert all((c['id'] in P)==c['match'] for c in o['checks'])
        for h,e in product(logs(H,o['checks_complete'],D),logs(E,o['output_complete'],U)):
            r=dict(expected=U,formed=F,delivered=D,required=D,checked=h,matches=P,emitted=e,
                   sound=e<=P,complete=P<=e,correct=P==e,missing=P-e,extra=e-P,generation=U==F,
                   unjustified=e-(h&P),undelivered=F-D,unchecked=D-h,
                   lost_at_selection=P-F,lost_at_transfer=(P&F)-D,
                   result='SATISFIED' if P==e else 'VIOLATED',plan='UNKNOWN')
            for i in U:
                r['row_match',i]=i in P
                r['permit',i]=False
                for name,X,Y in [('transfer',F,D),('recheck',D,h)]:
                    r[name,i,'state']='NOT_TRIGGERED' if i not in X else 'SATISFIED' if i in Y else 'VIOLATED'
                    for key,v in dict(arose=i in X,satisfied=i in Y,violated=i in X-Y,ceased=False,open=False).items():
                        r[name,i,key]=v
            yield {k:sorted(v) if type(v)==set else v for k,v in r.items()}
for n,(s,c) in enumerate(zip(a,p['case_order']),1):
    f,o=c['forecast'],c['observation']
    assert len(s)==48
    if not o['finished']:
        assert n==13 and all(z['response']==dict(status='MALFORMED',reason='События будущего участка emitted') for z in s)
        print(n,'UNREPRESENTABLE: emission prefix')
        continue
    W=list(worlds(o))
    def know(k):return alternatives(W,k)
    def covers(key):
        return alternatives([dict(ok=set(r['matches'])<=set(r[key])) for r in W],'ok')
    assert all(f[src]==know(dst) for src,dst in dict(candidates='expected',truth='matches',
               formation_exact='generation',output_complete='complete',output_exact='correct',output_sound='sound').items())
    assert f['all_formeds_delivered']==(not know('undelivered'))
    assert f['formation_covers_matches']==covers('formed') and f['delivery_covers_matches']==covers('delivered')
    assert f['presented_checks_correct'] and sorted(f['compatible_truths'])==sorted([list(v) for v in {tuple(r['matches']) for r in W}])
    for i,x in f['logical_match'].items():assert know(('row_match',int(i)))==x
    for i,x in f['rechecks'].items():assert know(('recheck',int(i),'state'))==x
    seen=set()
    for z in s:
        q,r=z['question'],z['response']
        k=tuple(q[t] for t in ('name','id','metric') if t in q) if 'id' in q else q['name']
        assert k not in seen
        seen.add(k)
        assert r['question']==q and r['world_count']==len(W)
        v=know(k)
        totals[r['status']]+=1
        if v!='UNKNOWN':
            assert r['status']=='VALID' and type(v)==type(r['answer']) and r['answer']==v,(n,k,v,r.get('answer'))
        else:
            assert r['status']=='UNKNOWN' and 'answer' not in r
            if k=='plan':
                assert r['reason']=='NO_RULE'
                continue
            assert len(W)==2 and r['reason']=='INSUFFICIENT_OBSERVATION'
            assert sorted(r['alternatives'])==sorted(w[k] for w in W)
            assert sorted(x['value'] for x in r['witnesses'])==sorted(r['alternatives'])
            for entry in r['witnesses']:
                w=entry['world']
                assert w['end']=='normal'
                docs={d['id']:d['h'] for d in w['rows']}
                assert set(docs)=={86,94}
                assert all(set(d)=={'ochre','mint'} and set(d.values())=={'lake','sea'} for d in docs.values())
                P=sorted(i for i,d in docs.items() if d['ochre']=='lake')
                assert w['verdicts']=={str(i):i in P for i in w['events']['checked']}
                assert any(world[k]==entry['value'] and P==world['matches'] and
                           all(world[t]==w['events'][t] for t in ('formed','delivered','checked','emitted'))
                           for world in W)
            assert r['minimality']['cost']==1
            targets=([dict(kind='cell',key=b,id=86) for b in ('mint','ochre')] if n in (1,3)
                     else [dict(kind='checked' if n==6 else 'emitted',id=86)])
            assert sorted(map(str,[sorted(m.items()) for m in targets]))==sorted(
                str(sorted(t[0].items())) for t in r['minimality']['sets'] if len(t)==1)
            assert len(targets)==len(r['minimality']['sets']) and r['next'] in targets
    assert seen==set(W[0])
    print(n,'OK',*[str(know(k)) for k in ('generation','undelivered','complete','sound','correct',('recheck',86,'state'),'result')])
print(dict(totals))
