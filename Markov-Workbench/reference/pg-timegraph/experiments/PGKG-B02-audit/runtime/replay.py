"""Offline cross-check of frozen PGKG-B02-control observations."""
import json,re,hashlib
from pathlib import Path
if not __debug__: raise SystemExit('Run without -O')
base=Path(__file__).resolve().parent
e=base/'evidence'
info=json.loads((e/'run.json').read_text())
provenance=json.loads((base/'provenance.json').read_text())
assert info['source_sha256']['old']==provenance['hstore_gin_sha256']
for name in ['old','new']:
    assert hashlib.sha256((e/(name+'.c')).read_bytes()).hexdigest()==info['source_sha256'][name]
assert info['library_sha256']['old']!=info['library_sha256']['new']
loaded={m['stage']: m for m in info['loaded']}
for m in info['loaded']:
    assert m['executable_mapping'] and m['so_sha256']==info['library_sha256'][m['library']]
    assert m['postgres_sha256']==provenance['kit_executables_verified']['postgres']
for n,r in [('create_old','old'),('prepare_mixed','old'),('append_mixed','new'),('reindex_new','new'),('reindex_old','old')]:
    assert loaded[n]['library']==r
matrix={}
for stage,desc in info['stages'].items():
    assert desc['reader']==loaded[stage]['library']
    data=json.loads((e/(stage+'.json')).read_text())
    matrix[stage]=data
    plans=(e/(stage+'.plans')).read_text().split('Aggregate (actual')[1:]
    assert len(plans)==636 and len(data)==318 and all('Seq Scan on t ' in x for x in plans[:318])
    counts={'@>':0,'?':0,'?&':0,'?|':0}
    missing=0
    for row,plan in zip(data,plans[318:]):
        assert 'lossy=' not in plan
        count=int(re.search(r'Bitmap Index Scan on t_gin .*?actual rows=(\d+)',plan)[1])
        removed=re.search(r'Rows Removed by Index Recheck: (\d+)',plan)
        assert count==row['candidates']==len(row['gin'])+row['rejected']
        assert row['rejected']==(int(removed[1]) if removed else 0)
        assert set(row['gin'])<=set(row['seq'])
        if row['seq']!=row['gin']:
            counts[row['q'].split()[1]]+=1
            missing+=len(set(row['seq'])-set(row['gin']))
    assert counts==desc['errors_by_operator']
    assert counts['@>']==sum(counts.values())==(132 if stage in ['mixed_old','fresh_old'] else 0)
    assert missing=={'mixed_old':643,'fresh_old':1286}.get(stage,0)
    assert data[-2]==desc['hot']
    print(stage,'errors',sum(counts.values()),'missing',missing,'hot candidates',data[-2]['candidates'])
assert matrix['mixed_new']==matrix['fresh_new']==matrix['old_new']
assert matrix['old_old']==matrix['restored_old']
for group in zip(*matrix.values()):
    assert len({(r['q'],tuple(r['seq'])) for r in group})==1
for i,r in enumerate(matrix['old_old']):
    if r['q'].split()[1]!='@>':
        assert all(m[i]==r for m in matrix.values())
    else:
        assert r['candidates']<=matrix['old_new'][i]['candidates']
assert matrix['mixed_old'][-2]['gin']==[1001] and not matrix['fresh_old'][-2]['gin']
assert matrix['old_old'][-2]['candidates']==2 and matrix['old_new'][-2]['candidates']==1000
idx={s:tuple(map(int,d['index_oid_node_count'].strip('{}').split(','))) for s,d in info['stages'].items()}
assert idx['old_old']==idx['old_new'] and idx['mixed_old']==idx['mixed_new'] and idx['fresh_old']==idx['fresh_new']
assert len({idx[x][1] for x in ('mixed_new','fresh_new','restored_old')})==3
print('PASS independent K-only control')
