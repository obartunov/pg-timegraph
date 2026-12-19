"""Check the rollback witness against the recorded answers and index plans."""
import json,re,hashlib,sys
from pathlib import Path
if not __debug__: raise SystemExit('Run without -O')
root=Path(__file__).resolve().parent
p=root/'runtime/evidence'
run=json.loads((p/'run.json').read_text())
q="h @> 'hot=>needle'"
cases=[
    ('old_old','old',[1001,11001],2,0), ('old_new','new',[1001,11001],1000,998),
    ('mixed_new','new',[1001,11001],1000,998), ('mixed_old','old',[1001],1,0),
    ('fresh_new','new',[1001,11001],1000,998), ('fresh_old','old',[],0,0),
    ('restored_old','old',[1001,11001],2,0)]
out=dict(predicate=q,baseline=run['source_sha256']['old'],k_only=run['source_sha256']['new'],stages=[])
for stage,reader,ids,n,r in cases:
    meta=run['stages'][stage]
    assert meta['reader']==reader
    rows=json.loads((p/(stage+'.json')).read_text())
    i,=[j for j,x in enumerate(rows) if x['q']==q]
    row=rows[i]
    assert row['seq']==[1001,11001] and row['gin']==ids and (row['candidates'],row['rejected'])==(n,r)
    plans=(p/(stage+'.plans')).read_text().split('Aggregate (actual')[1:]
    assert len(plans)==2*len(rows) and 'Seq Scan on t ' in plans[i]
    plan=plans[len(rows)+i]
    assert 'lossy=' not in plan and int(re.search(r'Bitmap Index Scan on t_gin .*?actual rows=(\d+)',plan)[1])==n
    m=re.search(r'Rows Removed by Index Recheck: (\d+)',plan)
    assert (int(m[1]) if m else 0)==r
    wrong=[x for x in rows if x['seq']!=x['gin']]
    assert all(x['q'].split()[1]=='@>' and set(x['gin'])<set(x['seq']) for x in wrong)
    lost=sum(len(x['seq'])-len(x['gin']) for x in wrong)
    assert (len(wrong),lost)=={'mixed_old':(132,643),'fresh_old':(132,1286)}.get(stage,(0,0))
    out['stages'].append(dict(stage=stage,reader=reader,query_index_zero_based=i,relation=meta['index_oid_node_count'],
                              seq=row['seq'],gin=ids,candidates=n,rejected=r,total_queries=len(rows),errors=len(wrong),missing=lost))
for a,b in [(0,1),(2,3),(4,5)]:
    assert out['stages'][a]['relation']==out['stages'][b]['relation']
result=json.dumps(out,indent=2)+'\n'
if sys.argv[1:]==['--emit']:print(result,end='')
else:
    assert (root/'rollback.json').read_text()==result
    print('PASS rollback: mixed {1001}, K-only {}, rebuilt with baseline {1001,11001}')
