import json,pathlib
p=pathlib.Path(__file__).resolve().parent
expected=json.loads((p/'expected.json').read_text()); got=dict(json.loads(l) for l in (p/'query-results.jsonl').read_text().splitlines() if l.strip().startswith('['))
assert got.keys()==expected.keys(),(got.keys(),expected.keys())
for k,v in expected.items():
 assert got[k]==v,(k,got[k],v)
 print(k,'PASS',len(v),'rows')
print('all',len(expected),'scoped reference checks PASS')
