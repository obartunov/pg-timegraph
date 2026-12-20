"""Replay prediction, reveal requested facts, compare against saved B02 results."""
import itertools, json, re, runpy, sys
from pathlib import Path
if not __debug__:
    raise SystemExit('Run without -O')
root = Path(__file__).resolve().parent
f = runpy.run_path(str(root/'freeze.py'))
read, dump, seal, sha = (f[n] for n in ('read','dump','seal','sha'))
seal('prediction.json', f['forecast']())
frozen = read('evidence/prediction.json')
predict = runpy.run_path(str(root/'predict.py'))['predict']
x,q = read('blind/index.json'),read('blind/question.json')

def call(idx=x, **kwargs):
    r = predict(dict(index=idx,request=dict(q,**kwargs)))
    assert ('answer' in r)==(r['status']=='VALID')
    return json.loads(dump(r))

def project(rows):
    out = {}
    for row in rows:
        for t in (set('K'+k for k in row['h']) | set('V'+v for v in row['h'].values())):
            out.setdefault(t,[]).append(row['id'])
    return {t:sorted(ids) for t,ids in out.items()}

base = frozen['sql_result']
assert base==call() and base['status']=='UNKNOWN' and base['candidates']==[1,2]
assert base['alternatives']==[[],[1],[2],[1,2]]
assert base['need']['min_cost']==2 and len(base['need']['minimum_sets'])==4
assert frozen['row_1']['need']['min_cost']==1
# Different enumeration: all partial maps, then project forward.
maps = [dict((k,v) for k,v in zip('ab',p) if v) for p in itertools.product([None,'1','2'],repeat=2)]
admissible = []
for pair in itertools.product(maps,repeat=2):
    rows = [dict(id=i,h=h) for i,h in enumerate(pair,1)]
    if project(rows)==x['postings']:
        admissible.append(rows)
assert len(admissible)==4
assert all(w['rows'] in admissible and w['possible_result']==
           [r['id'] for r in w['rows'] if r['h']['a']=='2']
           for w in base['constructed_witnesses'])
assert len({dump(w['rows']) for w in base['constructed_witnesses']})==4
assert [w['possible_result'] for w in base['constructed_witnesses']]==base['alternatives']
for rows in admissible:
    for s in base['need']['minimum_sets']:
        facts = [dict(m,value=rows[m['id']-1]['h'][m['key']]) for m in s]
        for fact in facts:
            assert call(facts=[fact])['status']=='UNKNOWN'
        assert call(facts=facts)['answer']==[r['id'] for r in rows if r['h']['a']=='2']

def trace(rows):
    assert project(rows)==x['postings']
    data = {r['id']:r['h'] for r in rows}
    states, facts = [], []
    for pos in range(3):
        sql = call(facts=facts)
        local = call(question='row_match',focus=1,facts=facts)
        # Model obligation concerns the actual check, not logical inferability.
        checks = [dict(id=i,state='SATISFIED' if any(m['id']==i and m['key']=='a'
                  for m in facts) else 'OPEN') for i in sql['candidates']]
        states.append(dict(facts=list(facts), sql=sql, row_1=local, model_checks=checks))
        if sql['status']=='VALID':
            break
        m = sql['need']['next']
        facts.append(dict(m,value=data[m['id']][m['key']]))
    assert [s['sql']['status'] for s in states]==['UNKNOWN','UNKNOWN','VALID']
    assert states[1]['row_1']['status']=='VALID'
    return states

reveals = {t:trace(read('oracle/world-'+t+'.json')['rows']) for t in 'ab'}
assert reveals['a'][1]['row_1']['answer'] is False
assert reveals['a'][1]['model_checks'][0]['state']=='SATISFIED'
assert reveals['a'][1]['sql']['alternatives']==[[],[2]]
assert [reveals[t][-1]['sql']['answer'] for t in 'ab']==[[2],[1]]
seal('reveal.json',dict(prediction_sha256=sha(dump(frozen)),trajectories=reveals))

# Compare 64 already sealed membership predictions to two archived execution paths.
seed = (root/'oracle/create_old.sql').read_text(encoding='utf-8')
observed = read('oracle/old_old.json')
plans = re.split('^Aggregate ',(root/'oracle/old_old.plans').read_text(),flags=re.M)[1:]
assert len(plans)==2*len(observed)
checks = []
for control in frozen['controls']:
    h = ','.join(k+'=>'+v for k,v in control['doc'].items())
    ident, = re.findall(r"\((\d+),'"+re.escape(h)+r"'::hstore\)",seed)
    i = int(ident)
    (k,v), = control['query'].items()
    sql = "h @> '"+k+'=>'+v+"'::hstore"
    j, = [j for j,o in enumerate(observed) if o['q']==sql]
    seq, gin = plans[j],plans[len(observed)+j]
    term = '"'+k+'"=>"'+v+'"'
    assert 'Seq Scan on t ' in seq and 'Bitmap Index Scan on t_gin ' in gin
    assert term in seq and term in gin
    a,b = (i in observed[j][mode] for mode in ('seq','gin'))
    assert a==b==control['match'], (sql,i,a,b,control)
    checks.append(dict(id=i,doc=h,sql=sql,record_index=j,predicted=control['match'],seq=a,gin=b))
assert len(checks)==64 and len({(d['sql'],d['id']) for d in checks})==64
seal('control.json',dict(source='PGKG-B02-audit/runtime/evidence/old_old',
     commit='3895b348f9230cb0e5d039df356688fced9221f4',prediction_sha256=sha(dump(frozen)),
     source_sha256={p.name:sha(p.read_bytes()) for p in sorted((root/'oracle').glob('*'))},
     checks=checks))

def fact(k,v):
    return dict(id=1,key=k,value=v)
one = dict(x, visible_labels=[1],postings={t:[1] for t in x['postings']})
three = dict(one,scope=dict(x['scope'],key_domain=list('abc')),
             postings=dict(one['postings'],Kc=[1]))
before,after = (call(index,facts=[fact('b','1')]) for index in (one,three))
assert before['answer']==[1] and after['alternatives']==[[],[1]]
assert after['need']['min_cost']==1 and len(after['need']['minimum_sets'])==1
counter = [z for z in checks if z['doc'] in ('a=>1,b=>1,c=>2','a=>2,b=>1,c=>1')
           and z['sql']=="h @> 'a=>2'::hstore"]
assert len(counter)==2 and {d['seq'] for d in counter}=={True,False}
for z in counter:
    doc = dict(part.split('=>') for part in z['doc'].split(','))
    assert project([dict(id=1,h=doc)])==three['postings']
test = dict(two_keys=before,three_keys=after,controls=counter,extra_input=three,
    contradictory=call(facts=[fact('a','1'),fact('a','2')]),
    impossible=call(facts=[fact('a','1'),fact('b','1')]),
    excluded=call(dict(x,scope=dict(x['scope'],pending=True))),
    missing_version=predict(dict(rule='split-kv-finite/0',index=x,request=q)))
assert all(test[k]['status']=='MALFORMED' for k in ('contradictory','impossible'))
assert test['excluded']['reason']=='OUTSIDE_MODEL'
assert test['missing_version']['status']=='UNAVAILABLE' and 'answer' not in test['missing_version']
assert call(dict(one,postings={'Ka':[1],'V1':[1]}))['answer']==[]
assert call(dict(one,query={}))['answer']==[1]
assert call(dict(one,visible_labels=[70],postings={z:[70] for z in one['postings']}))['alternatives']==[[],[70]]
seal('boundary.json',test)
print('PASS | 4/81 worlds | cost 1,2 | 4 minimum sets | A=[2], B=[1] | 64/64 archived memberships')
print(counter)
