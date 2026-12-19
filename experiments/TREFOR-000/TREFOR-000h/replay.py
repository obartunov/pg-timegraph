"""Recompute query errors and verify Trefor bindings offline."""
from pathlib import Path
import csv,json,subprocess as sp,sys
if not __debug__: raise SystemExit('Run without -O')
base=Path(__file__).resolve().parent
sp.run([sys.executable, base/'experiment.py'],check=True,stdout=sp.DEVNULL)
e=base/'evidence'
identity=json.loads((base/'identity.json').read_text())
s=json.loads((e/'summary.json').read_text())
for tag,record in identity.items():
    assert s['builds'][tag]['source_sha256']==record['c']
print('C before edit: identical,', identity['keys']['bytes'],'bytes')
ctrl=json.loads((e/'control.json').read_text())
for tag,row in ctrl.items():
    assert row['answer']==('{1,2,3}' if tag=='shared' else '{3}')
print('Homogeneous ?&:', {tag:row['answer'] for tag,row in ctrl.items()})
def ids(v): return set(map(int,v[1:-1].split(','))) if v!='{}' else set()
for filename,group,prefix,num in [('answers.tsv','cases','',128),('all_mixed.tsv','all_mixed','all_',90)]:
    with (e/filename).open() as f: rows=list(csv.DictReader(f,delimiter='\t'))
    assert len(rows)==num
    for tag,stats in s[group].items():
        pairs=[(ids(r['seq']),ids(r[tag])) for r in rows]
        result=dict(different=sum(a!=b for a,b in pairs),extra=sum(len(b-a) for a,b in pairs),missing=sum(len(a-b) for a,b in pairs))
        assert stats==result
        plans=(e/(prefix+tag+'.plans')).read_text()
        assert plans.count('Bitmap Index Scan on twins_gin')==num and 'lossy=' not in plans
        print(group,tag,result)
    assert s[group]['normalized']['different']==0
print('PASS')
