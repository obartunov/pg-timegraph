"""Secondary controls for the corrected model only."""
from pathlib import Path
import json,sys,hashlib
D=Path(__file__).parent.resolve()
ROOT=D.parents[1]
src=ROOT/'work/MW-002'
assert __debug__
assert all(hashlib.sha256((src/line[66:]).read_bytes()).hexdigest()==line[:64] for line in (D/'fixed.sha256').read_text().splitlines())
sys.path.insert(0,str(src))
from research import api
from scenarios import observe, settings
def req(p,q):
    return api('project',dict(slice=p,question=q))
def receipt(k):
    return observe(settings('route',0,'binding',k))
p=receipt('old')
a=req(p,'transfer')
assert a['answer'] is True and a['conditional_on']
assert a['without_assumption']['status']=='UNKNOWN'
assert req(receipt('open'),'transfer')['status']=='UNKNOWN'
for tag in ('s1','old','new','s2','open'):
    p=receipt(tag)
    p['projection']['facts']['receipt']=False
    v=req(p,'transfer')
    assert (v['status']=='MALFORMED' if tag in ('s1','old') else v['answer'] is False)
    print(tag,'negative receipt:',v['status'],v.get('answer'))
assert api('compare',dict(slice=receipt('s1'),to='new'))['status']=='MALFORMED'
p=observe(settings('time',0,'order'))
p['projection']['facts']['pair']=['X','X']
assert req(p,'timely')['status']=='MALFORMED'
p=observe(settings('gate',0,'code'))
p['projection']['facts']['protected']=True
assert req(p,'protected')['status']=='MALFORMED'
p=observe(settings('gate',0,'code'))
p['projection']['facts']['bit']=True
assert req(p,'necessary')['status']=='MALFORMED'
print('Negative controls passed')
g=json.loads((ROOT/'reference/HSTORE-WALK-001/input/pgkg-hstore-extended.json').read_bytes())
source=(ROOT/'reference/HSTORE-WALK-001/input/executor.h').read_text().splitlines()
names=['BitmapHeapNext','ExecQualAndReset','ExecQual','ExecEvalExprSwitchContext','hstore_contains']
g_nodes={i:n[4] for i,n in enumerate(g['nodes']) if n[4] in names}
edges={(g_nodes[i],g_nodes[j]) for i,j,*_ in g['edges'] if i in g_nodes and j in g_nodes}
assert len(g_nodes)==5
for e in api('catalog')['pgkg']['edges']:
    assert ((e['src'],e['dst']) in edges)==(e['type']=='DIRECT')
    print(e['src'],e['dst'],e['type'])
assert all((a,b) in edges for a,b in zip(names[:3],names[1:4])) and tuple(names[3:]) not in edges
for n,s in enumerate(source,1):
    if 527<=n<=561 and any(w in s for w in ['return','state ==','ret =']):
        print(n,s.strip())
