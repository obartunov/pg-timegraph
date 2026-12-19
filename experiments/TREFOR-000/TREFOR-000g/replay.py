"""Follow Trefor use sites and recompute errors independently of the server."""
from pathlib import Path
import hashlib,csv,json
if not __debug__: raise SystemExit('Run without -O')
base=Path(__file__).resolve().parent
e=base/'evidence'
info=json.loads((e/'summary.json').read_text())
def body_uses(tag):
    nodes=json.loads((base/tag/'generated/nodes.json').read_text())
    src=(base/tag/'generated/native.c').read_bytes()
    assert hashlib.sha256(src).hexdigest()==info['builds'][tag]['source_sha256']
    return [n['use'] for n in nodes if n['body']=='_decide_contains_test']
assert body_uses('keys')==body_uses('shared')==['_decide_contains_test','_decide_all_test']
assert body_uses('separate')==['_decide_contains_test']
for tag in ('keys','shared','separate'): print(tag,body_uses(tag))
with (e/'answers.tsv').open() as f: rows=list(csv.DictReader(f,delimiter='\t'))
def ids(s): return set(map(int,s.strip('{}').split(','))) if s!='{}' else set()
assert len(rows)==128
for tag,expected in info['cases'].items():
    a=[ids(row['seq']) for row in rows]
    b=[ids(row[tag]) for row in rows]
    assert len(a[0])==762 and a[0]==b[0] and all(len(x)==3 for x in a[1:])
    counts=dict(different=sum(x!=y for x,y in zip(a,b)),extra=sum(len(y-x) for x,y in zip(a,b)),missing=sum(len(x-y) for x,y in zip(a,b)))
    assert counts==expected
    plans=(e/(tag+'.plans')).read_text()
    assert plans.count('Bitmap Index Scan on twins_gin')==128 and 'lossy=' not in plans
    print(tag,counts)
ctrl=json.loads((e/'control.json').read_text())
assert ctrl['shared']['answer']=='{1,2,3}'
assert ctrl['seq']['answer']==ctrl['split']['answer']==ctrl['separate']['answer']=='{3}'
print('?&', {k:v['answer'] for k,v in ctrl.items()})
print('PASS')
