"""Offline baseline and fixture checks. No database or agent implementation required."""
import hashlib, itertools, json, subprocess, sys
from pathlib import Path
if sys.version_info < (3,11) or not __debug__:
    raise SystemExit('Use Python 3.11+ without -O')
root=Path(__file__).resolve().parents[1]
ref=root/'reference'
repo=ref/'pg-timegraph'
exp=repo/'experiments'
walk=ref/'HSTORE-WALK-001'
fixtures=root/'work/fixtures'
def read(p):
    return json.loads(p.read_bytes())
def digest(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()
def hashes(file='SHA256SUMS'):
    entries=(root/file).read_text(encoding='utf-8').splitlines()
    for line in entries:
        h,n=line.split('  ',1)
        p=(root/n).resolve()
        if root not in p.parents or not p.is_file() or digest(p)!=h:
            raise SystemExit('Invalid or missing baseline file: '+n)
    print('OK baseline files',len(entries),flush=True)
def run(d,*args):
    r=subprocess.run([sys.executable,'-I','-B',*args],cwd=d,capture_output=True)
    if r.returncode:
        sys.stderr.buffer.write(r.stdout[-2000:]+r.stderr[-2000:])
        raise SystemExit(r.returncode)
    return r
if sys.argv[1:]==['--delivery']:hashes('DELIVERY.sha256')
elif sys.argv[1:]:raise SystemExit('Expected no options or --delivery')
hashes()
got=run(walk,'walk.py').stdout
assert got.replace(b'\r\n',b'\n')==(walk/'results.json').read_bytes().replace(b'\r\n',b'\n')
v=json.loads(got)
assert v['unique_pairs']==61 and len(v['hypotheses'])==10
assert v['world_A']['postings']==v['world_B']['postings']
assert digest(walk/'input/pgkg-hstore-extended.json')==digest(exp/'PGKG-B02-Semantic/pgkg-hstore-extended.json')
print('OK HSTORE-WALK-001, 61 direct pairs, 10 proposed bindings')
x=read(fixtures/'index.json')
ids=x['visible_labels']
def postings(rows):
    out={}
    for i,doc in rows.items():
        for k in doc:out.setdefault('K'+k,set()).add(i)
        for val in doc.values():out.setdefault('V'+val,set()).add(i)
    return {entry:sorted(v) for entry,v in out.items()}
def answer(rows):
    return tuple(i for i,d in rows.items() if x['query'].items() <= d.items())
for tag in 'ab':
    world=read(fixtures/f'world-{tag}.json')['rows']
    rows={r['id']:r['h'] for r in world}
    assert ids==list(rows) and len(rows)==len(world)
    assert postings(rows)==x['postings']
    assert list(answer(rows))==v['world_'+tag.upper()]['result']
# Exhaustive control over all partial maps in the declared finite domain. No world files as constraints.
keys=x['scope']['key_domain']
values=[None]+x['scope']['value_domain']
docs=[{k:v for k,v in zip(keys,t) if v is not None} for t in itertools.product(values,repeat=len(keys))]
valid=[]
for ds in itertools.product(docs,repeat=len(ids)):
    rows=dict(zip(ids,ds))
    if postings(rows)==x['postings']:valid.append(answer(rows))
assert len(valid)==4 and set(valid)=={(),(1,),(2,),(1,2)}
print('OK MW-001 finite domain: 81 databases checked, 4 compatible, results {}, {1}, {2}, {1,2}')
tr=exp/'PGKG-T03/evidence/runs/gin-contexts'
assert read(tr/'run.json')['build']['source_commit'][:7]=='58aecdd'
with (tr/'trace.enriched.jsonl').open(encoding='utf-8') as f:
    first=[json.loads(next(f)) for _ in range(15)]
for i,site,caller,phase,tid in [(10,569,'startScanKey','scan_organization',None),(14,1249,'keyGetItem','candidate_exact_or_page','(0,1)')]:
    e=first[i];d=e['data']
    assert e['sequence']==i and e['tag']=='pending-direct-gin' and e['phase']=='enter'
    assert e['name']=='gin_trgm_triconsistent' and d['phase']==phase
    assert (d['tid'] or {}).get('ctid')==tid and d['caller']['resolved_function']==caller
    assert d['caller']['source_location'].endswith('ginget.c:'+str(site))
print('OK T03: two saved pg_trgm events, #10 and #14')
for script in ('recheck.py','rollback.py'):
    result=run(exp/'PGKG-B02-audit',script)
    print(result.stdout.decode().strip().splitlines()[-1])
test=run(repo,'-c',"import sys,unittest;sys.path.insert(0,'.');unittest.main(module=None,argv=['unittest','discover','-s','tests'])")
out=test.stderr.decode()
assert 'Ran 26 tests' in out and 'OK' in out
print('OK TimeGraph: 26 selected tests')
hashes()
print('BASELINE PASS')
