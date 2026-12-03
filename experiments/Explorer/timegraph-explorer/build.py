import json,zipfile,hashlib,sys
from pathlib import Path
archive=Path(sys.argv[1] if len(sys.argv)>1 else '/mnt/data/Query-Timegraph-TG-002-repro.zip'); d=Path(__file__).parent
z=zipfile.ZipFile(archive); assert z.testzip() is None
for line in z.read('SHA256SUMS').decode().splitlines():
 h,f=line.split(maxsplit=1); assert hashlib.sha256(z.read(f.lstrip('*').removeprefix('./'))).hexdigest()==h
rows=[json.loads(x) for x in z.read('evidence/corpus.jsonl').decode().splitlines()]; w=json.loads(z.read('evidence/wait_validated.json')); cases=[]
for r in rows:
 o=r['observations']; l=r['labels_separate']; t0=min(s['start_ns'] for s in o['phase_spans']); t1=max(s['end_ns'] for s in o['phase_spans']); phases=[dict(s,t=s['start_ns']-t0,end=s['end_ns']-t0,kind='phase',name=s['phase']) for s in o['phase_spans']]; stack=[]; calls=[]; transitions=[]; seqmap={e['seq']:e for e in o['events']}; edges=[]
 for e in o['events']:
  if e['kind']=='enter':stack.append(e)
  elif e['kind']=='exit':
   a=stack.pop();assert a['function']==e['function']; calls.append(dict(kind='call',name=a['function'],t=a['ns']-t0,end=e['ns']-t0,seq=a['seq'],raw_line=a['raw_line'],exit_raw_line=e['raw_line'],caller=a.get('resolved_caller')))
  elif e['kind']=='transition':
   q=next(q for q in l['step_oracle'] if q['event_seq']==e['seq']);transitions.append(dict(e,**q,t=e['ns']-t0,end=e['ns']-t0,name='transition'))
 assert not stack
 for edge in o['observed_edges']:
  e=seqmap[edge['event_seq']];edges.append(dict(edge,t=e['ns']-t0,raw_line=e['raw_line']))
 # Keep query IDs exact in JS (64-bit signed integer).
 for s in phases:s['query_id']=str(s['query_id'])
 cases.append(dict(id=r['trace_id'],kind='sum',sql=r['sql'],fixture=r['fixture'],pid=o['capture']['pid'],origin=str(t0),duration=t1-t0,phases=phases,calls=sorted(calls,key=lambda x:x['t']),transitions=transitions,edges=edges,labels=l,native=o['native_result'],actual=o['derived_result'],capture=o['capture'],build=r['build'],limitations=r['limitations']))
# Contended phase spans from exact Chrome Trace export, decimal microseconds to integer ns.
lock=json.loads(z.read('evidence/lock_wait.trace.json'))['traceEvents'];run=w['contended_run'];origin=run['start_ns']-round(next(e['ts'] for e in lock if e['name']=='executor_run')*1000)
phases=[]
for e in lock:
 if e['cat']=='phase':
  s=dict(kind='phase',name=e['name'],t=round(e['ts']*1000),end=round((e['ts']+e['dur'])*1000),raw_line=e['args']['raw_line'],backend_pid=e['pid']);
  if e['name']=='executor_run':s.update({k:v for k,v in run.items() if k not in ['query_id']});s['query_id']=str(run['query_id'])
  phases.append(s)
samples=[dict(s,kind='sample',name='Lock: transactionid',t=s['start_ns']-origin,end=s['end_ns']-origin) for s in w['wait_samples']]
for s,e in zip(samples,[e for e in lock if e['cat']=='sample']):assert abs(s['t']-round(e['ts']*1000))<=1 and abs(s['end']-round((e['ts']+e['dur'])*1000))<=1
cases.append(dict(id='lock_wait',kind='lock',sql='UPDATE tg_lock SET balance = balance + 10 WHERE id = 1 AND balance < 100 RETURNING balance;',pid=run['backend_pid'],origin=str(origin),duration=max(s['end'] for s in phases),phases=phases,calls=[],transitions=[],edges=[],samples=samples,wait=w,limitations=['Wait observations are sampled, not exact start/end.', 'EPQ inferred, not directly observed.', 'Only the waiting query phases are traced.']))
# Plain executor span is the only plain trace retained in validated wait object.
plain=w['plain_run'];t0=plain['start_ns'];p=dict(plain,kind='phase',name='executor_run',t=0,end=plain['end_ns']-t0,query_id=str(plain['query_id']))
cases.append(dict(id='lock_plain',kind='lock_plain',sql=cases[-1]['sql'],pid=plain['backend_pid'],origin=str(t0),duration=p['end'],phases=[p],calls=[],transitions=[],edges=[],samples=[],wait=w,limitations=['Only executor_run span retained here; no lock observations.']))
assert sum(len(c['calls'])*2+len(c['transitions']) for c in cases)==180
assert sum(len(c['transitions']) for c in cases)==36
assert len(cases)==12
payload=dict(archive_sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),validation=json.loads(z.read('evidence/validation.json')),cases=cases)
# Source line references available with original archive; not loading raw log into app.
html=(d/'template.html').read_text().replace('/*__DATA__*/',json.dumps(payload,ensure_ascii=False,separators=(',',':')).replace('</','<\\/'))
(d.parent/'Query-Timegraph-Explorer.html').write_text(html)
print('built',len(cases),'views',len(html),'characters')
