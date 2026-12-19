"""Recompute errors from saved scans. No database or Trefor required."""
import csv,json,hashlib
from pathlib import Path
assertions=__debug__
if not assertions: raise SystemExit("Run without -O")
base=Path(__file__).resolve().parent
e=base/'evidence'
report=json.loads((e/'summary.json').read_text())
assert hashlib.sha256((base/'reader/generated/native.c').read_bytes()).hexdigest()==report['builds']['keys']['source_sha256']
with (e/'answers.tsv').open() as f:
    rows=list(csv.DictReader(f,delimiter='\t'))
assert len(rows)==128
def ids(s):
    return set(map(int,s.strip('{}').split(','))) if s!='{}' else set()
for tag,expected in report['cases'].items():
    oracle='seq3' if tag=='keys3' else 'seq'
    a=[ids(row[oracle]) for row in rows]
    b=[ids(row[tag]) for row in rows]
    assert len(a[0])==(762 if tag=='keys3' else 508) and a[0]==b[0]
    assert all(len(x)==(3 if tag=='keys3' else 2) for x in a[1:])
    counts=dict(different=sum(x!=y for x,y in zip(a,b)),extra=sum(len(y-x) for x,y in zip(a,b)),missing=sum(len(x-y) for x,y in zip(a,b)))
    assert counts==expected
    plans=(e/(tag+'.plans')).read_text()
    assert plans.count('Bitmap Index Scan on twins_gin')==128 and 'lossy=' not in plans
    print(tag,counts)
print('PASS')
