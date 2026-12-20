"""Reproduce the Teodor packet against the frozen MW-001 API in a minimal tree."""
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
SRC = ROOT / 'work/MW-001-v1'
PACKET_HASH = '204b9a37dba538ab3baf0f086d5a0e8a5cffff73ee038eb1d3039b76f808d375'
FROZEN_HASH = '22982ca48800953a57a2b00bc6f818cbb4cf3da5007fc2ab898258148c6cf014'

def canonical(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(',',':')).encode()

def save(name, data):
    dest = HERE / name
    if dest.exists():
        if dest.read_bytes()!=data:
            raise RuntimeError(f'Changed result: {name}')
    else:
        with dest.open('xb') as f:
            f.write(data)
    print(name, hashlib.sha256(data).hexdigest(), flush=True)

def projection(index, n, o):
    def log(ids, full=True):
        return dict(ids=ids, coverage='full' if full else 'partial')
    checks = o['checks']
    assert all(c['decision']==('accept' if c['match'] else 'reject') for c in checks)
    checked = dict(log([c['id'] for c in checks],o['checks_complete']),
                   verdicts={str(c['id']):c['match'] for c in checks})
    logs = dict(formed=log(o['formed']), delivered=log(o['delivered']), checked=checked,
                emitted=log(o['output'],o['output_complete']))
    rows = [dict(id=f['id'],h={f['key']:f['value']},coverage='partial') for f in o['facts']]
    # A true prefix of emission has no exact API point. Try it without erasing any fact.
    return dict(index=index, index_coverage='full', scope_id=f'control/{n:02d}',
                source='simulation', end='normal', point=5 if o['finished'] else 4,
                logs=logs, rows=rows)

DRIVER = """
import json, sys
sys.path.insert(0,'.')
from research import api
catalog=api('catalog')
assert 'questions' in catalog
def ask(p):
    for name in catalog['questions']:
        for i in p['index']['visible_labels'] if name in catalog['per_row'] else [None]:
            for m in catalog['metrics'] if name in catalog['lifecycle'] else [None]:
                q={'name':name}
                if i is not None: q['id']=i
                if m is not None: q['metric']=m
                yield dict(question=q,response=api('project',dict(projection=p,question=q)))
print(json.dumps([list(ask(p)) for p in json.load(sys.stdin)]))
"""

def capture(projections):
    assert hashlib.sha256((HERE/'frozen.sha256').read_bytes()).hexdigest()==FROZEN_HASH
    subprocess.run(['sha256sum','-c',HERE/'frozen.sha256'],cwd=SRC,check=True)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        wd = root / 'work/MW-001-v1'
        wd.mkdir(parents=True)
        for name in ('graph.py','model.py','research.py'):
            shutil.copyfile(SRC/name, wd/name)
        where = Path('reference/HSTORE-WALK-001/input')
        (root/where).mkdir(parents=True)
        for name in ('pgkg-hstore-extended.json','indirect-sites.tsv','semantic-catalog.json','hstore_gin.c'):
            shutil.copyfile(ROOT/where/name,root/where/name)
        shutil.copyfile(ROOT/'SHA256SUMS',root/'SHA256SUMS')
        res = subprocess.run([sys.executable,'-I','-B','-c',DRIVER],cwd=wd,
                             input=canonical(projections),stdout=subprocess.PIPE,check=True)
        return json.loads(res.stdout)

if __name__=='__main__':
    if not __debug__: raise RuntimeError('No -O')
    packet = Path(sys.argv[1] if len(sys.argv)>1 else HERE/'packet.json').read_bytes()
    assert hashlib.sha256(packet).hexdigest()==PACKET_HASH
    sealed = json.loads(packet)
    pp = [projection(sealed['index'],n,c['observation']) for n,c in enumerate(sealed['case_order'],1)]
    save('projections.json',json.dumps(pp,ensure_ascii=False,indent=2).encode()+b'\n')
    answers = capture(pp)
    blob = canonical(answers)
    save('actual.sha256',(hashlib.sha256(blob).hexdigest()+'  actual.json\n').encode())
    raw = HERE/'actual.json.gz'
    if raw.exists():
        assert gzip.decompress(raw.read_bytes())==blob
    else:
        save('actual.json.gz',gzip.compress(blob,mtime=0))
    print(len(answers), sum(map(len,answers)))
