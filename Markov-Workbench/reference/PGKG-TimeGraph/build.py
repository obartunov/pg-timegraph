"""Build the offline B02/T03 reader against the pinned pg-timegraph checkout."""
import json,re,hashlib,sys,subprocess
from pathlib import Path
base=Path(__file__).resolve().parent
repo=Path(sys.argv[1]).resolve()
sha="3895b348f9230cb0e5d039df356688fced9221f4"
assert subprocess.check_output(['git','-C',repo,'rev-parse','HEAD'],text=True).strip()==sha
exp=repo/'experiments'
audit=exp/'PGKG-B02-audit'
e=audit/'runtime/evidence'
s=exp/'PGKG-B02-Semantic'
t=exp/'PGKG-T03/evidence'
tr=t/'runs/gin-contexts'
def read(p):return json.loads(p.read_bytes())
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
for row in (audit/'SHA256SUMS').read_text().splitlines():
 h,f=row.split('  ',1);assert digest(audit/f)==h
run=read(e/'run.json')
cat=read(s/'evidence/semantic/semantic-catalog.json')
control=read(s/'semantic-timegraph.json')
pg=read(s/'pgkg-hstore-extended.json')
ops=cat['operations']
db={'sha':sha,'run':run,'ops':ops,'relations':cat['relations'],'fn':cat['functions'],'obls':cat['obligations'],'change':read(s/'analysis.json')['representation_changes'],'assess':next(v for v in control['objects'] if v['id']=='assessment:pgkg-b02:index_compatibility:k2'),'nodes':[(i,f) for i,f in enumerate(pg['nodes']) if f[4] in [x['name'] for x in cat['functions']]],'code':{v:(e/(v+'.c')).read_text() for v in ['old','new']},'patch':(audit/'runtime/kimi.patch').read_text(),'stages':[],'trace':{},'sources':{},'build':read(tr/'run.json')['build'],'trhash':digest(tr/'trace.enriched.jsonl')}
db['catalog']={x['id']:x for k in ['representations','functions','operations','obligations','claims','counterexamples'] for x in cat[k]}
db['fragments']={v['id']:'\n'.join((s/'evidence'/v['evidence']).read_text().splitlines()[v['line']-1:v['end_line']]) for v in cat['functions']}
for k,st in run['stages'].items():
 a=read(e/(k+'.json')); n=len(a)
 plans=re.split('(?m)(?=^Aggregate \\(actual)',(e/(k+'.plans')).read_text().strip())[1:]
 assert n==318 and len(plans)==2*n
 if not db['stages']:db['queries']=[r['q'] for r in a];db['seq']=[r['seq'] for r in a]
 for i,row in enumerate(a):
  assert db['queries'][i]==row['q'] and db['seq'][i]==row['seq'] and set(row['gin'])<=set(row['seq'])
  assert row['candidates']==len(row['gin'])+row['rejected'] and 'Bitmap Index Scan on t_gin' in plans[i+n]
 detail=[[r['candidates'],r['rejected'],sorted(set(r['seq'])-set(r['gin'])),plans[i].strip(),plans[i+n].strip()] for i,r in enumerate(a)]
 assert sum(bool(d[2]) for d in detail)==st['changed']
 db['stages'].append(dict(key=k,reader=st['reader'],oid=st['index_oid_node_count'].strip('{}').split(','),rows=detail,hash=digest(e/(k+'.json')),hashplan=digest(e/(k+'.plans'))))
assert [s['key'] for s in db['stages']]==['old_old','old_new','mixed_new','mixed_old','fresh_new','fresh_old','restored_old']
res=read(tr/'results.json')
for line,raw in enumerate((tr/'trace.enriched.jsonl').open(),1):
 v=json.loads(raw);tag=v['tag'].removesuffix('-gin')
 if tag=='lossy-tsvector':continue
 data=v['data']
 view=db['trace'].setdefault(tag,dict(**res[tag],events=[]))
 view['events'].append(dict(**v,line=line))
 if caller:=data.get('caller'):
  loc=caller.get('source_location','').split('/tmp/tg-trgm-src/')[-1]
  path,sep,ln=loc.partition(':')
  if sep and ln.isdigit() and (t/'source'/path).is_file():
   lines=(t/'source'/path).read_text().splitlines();i=int(ln)-1
   db['sources'][loc]='\n'.join(('▶ ' if k==i else '  ')+str(k+1)+'  '+lines[k] for k in range(max(0,i-3),min(i+4,len(lines))))
assert sum(len(v['events']) for v in db['trace'].values())==133
print(len(db['nodes']),len(db['sources']),db['queries'][316:]);print(db['assess']['payload'].keys())
out=base/'PGKG-TimeGraph.html'
out.write_text((base/'ui.html').read_text().replace('___DATA___',json.dumps(db,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')))
