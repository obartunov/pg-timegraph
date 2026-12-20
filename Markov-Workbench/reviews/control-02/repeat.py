"""Public replay with a prefix. Reuse the control-01 adapter and capture procedure."""
import collections
import gzip
import hashlib
import json
from pathlib import Path
import sys
if not __debug__: raise RuntimeError('No -O')
HERE=Path(__file__).parent.resolve()
PREV=HERE.parent/'control-01'
sys.path.insert(0,str(PREV))
import replay
replay.HERE=HERE
replay.SRC=replay.ROOT/'work/MW-001'
replay.FROZEN_HASH='9d5cea2640deec6ea83ca2bb0066954fcf25c8f5b3aa64212d3a070db98eacc1'
b=(PREV/'packet.json').read_bytes()
assert hashlib.sha256(b).hexdigest()==replay.PACKET_HASH
p=json.loads(b)
pp=json.loads((PREV/'projections.json').read_text())
assert pp==[replay.projection(p['index'],n,c['observation']) for n,c in enumerate(p['case_order'],1)]
pp[12]['streaming']=True
replay.save('projections.json',json.dumps(pp,ensure_ascii=False,indent=2).encode()+b'\n')
a=replay.capture(pp)
blob=replay.canonical(a)
replay.save('actual.sha256',(hashlib.sha256(blob).hexdigest()+'  actual.json\n').encode())
raw=HERE/'actual.json.gz'
if raw.exists():
    assert gzip.decompress(raw.read_bytes())==blob
else:
    replay.save('actual.json.gz',gzip.compress(blob,mtime=0))
orig=gzip.decompress((PREV/'actual.json.gz').read_bytes())
assert hashlib.sha256(orig).hexdigest()=='1cbce72cdf513da0fcf418ba9a9721d1bb3b2ee044007726d783edf0a2458fd7'
old=json.loads(orig)
def meaning(r):
    return replay.canonical({k:r[k] for k in ('question','status','reason','answer','alternatives',
        'minimality','sufficiency','next','world_count','obligations','overview') if k in r})
assert len(old)==len(a)==13 and all(len(row)==48 for row in a)
for before,after in zip(old[:12],a[:12]):
    for x,y in zip(before,after):
        assert meaning(x['response'])==meaning(y['response'])
        for w in y['response'].get('witnesses',[]): assert w['world']['continuation']==[]
        assert all(dict(w['world'],continuation=[])==v['world'] and w['value']==v['value']
                   for w,v in zip(x['response'].get('witnesses',[]),y['response'].get('witnesses',[]),strict=True))
print('1..12 unchanged: 576 answers')
# Compare the current prefix to case 11, identical except for completed output.
f=p['case_order'][12]['forecast']
assert pp[12]==dict(pp[10],streaming=True,point=4,scope_id='control/13')
assert f['output_exact']==f['output_complete']=='UNKNOWN' and f['output_sound'] is True
assert f['truth']==[86,94]
for x,y in zip(old[10],a[12]):
    assert x['question']==y['question']
    k=y['question']['name']
    r=y['response']
    ref=x['response']
    assert r['world_count']==2
    if k in ('complete','correct','missing'):
        possibilities=[[],[86]] if k=='missing' else [False,True]
        assert r['status']=='UNKNOWN' and 'answer' not in r and r['alternatives']==possibilities
        assert r['minimality']['cost']==1 and r['minimality']['sets']==[[dict(kind='at_close',id=86)]]
        assert len(r['witnesses'])==2 and sorted(w['world']['continuation'] for w in r['witnesses'])==[[],[86]]
        for w in r['witnesses']:
            assert w['world']['events']['emitted']==[94]
            v=w['world']['continuation']==[86]
            assert w['value']==(([] if v else [86]) if k=='missing' else v)
    elif k=='result':
        assert r['status']=='VALID' and r['answer']=='OPEN'
    else:
        for field in ('status','answer','reason','alternatives'):
            assert r.get(field)==ref.get(field)
    if k in ('result','sound','complete','correct','missing','emitted'):
        print(k,r['status'],r.get('answer',r.get('alternatives')))
print('13 verified: 48 answers')
print(dict(collections.Counter(z['response']['status'] for row in a for z in row)))
