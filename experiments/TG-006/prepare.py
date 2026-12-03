#!/usr/bin/env python3
import csv, json, zipfile, pathlib, sys, collections, statistics
root=pathlib.Path(__file__).resolve().parent
z=zipfile.ZipFile(sys.argv[1]); rows=[json.loads(l) for l in z.read('evidence/corpus.jsonl').decode().splitlines()]
p=pathlib.Path(sys.argv[2])/'input'
with (root/'cases.tsv').open('w') as f:
 w=csv.writer(f,delimiter='\t',lineterminator='\n'); w.writerows([['TG002:'+r['trace_id'],r['labels_separate']['variant'],r['sql_sha256'],json.dumps(r['fixture']),json.dumps(r['observations']['derived_result']),json.dumps(r['observations']['events']),r['labels_separate']['mutation_site_executed'],r['labels_separate']['sql_oracle_ok']] for r in rows])
# Independent semantic oracle derived from recorded inputs and outputs, not the existing labels.
def add(s,x): return s if x is None else x if s is None else s+x
checks={}; results={}; ordered=[]; callers=[]; dispatches=[]
for r in rows:
 tid='TG002:'+r['trace_id']; events=r['observations']['events']; tr=[e for e in events if e['kind']=='transition']; good=None; fails=[]
 for i,e in enumerate(tr,1):
  s=None if e['state_null'] else e['state']; x=None if e['input_null'] else e['input']; out=None if e['result_null'] else e['result']; good=add(good,x)
  if out!=add(s,x): fails.append(e['seq'])
 checks[tid]={'first':fails[0] if fails else None,'fail_count':len(fails),'final_ok':r['observations']['derived_result']==good,'derived':r['observations']['derived_result'],'expected':good,'site':r['labels_separate']['mutation_site_executed'],'case':r['sql_sha256']}
 assert r['labels_separate']['sql_oracle_ok']==checks[tid]['final_ok']
 if any(e.get('resolved_caller',{}).get('function')=='ExecAggPlainTransByVal' for e in events if e['kind']=='enter'): callers.append(tid)
 if any(e.get('resolved_caller',{}).get('function')=='ExecAggPlainTransByVal' and e.get('function')=='tg_step' for e in events if e['kind']=='enter'): dispatches.append(tid)
 if any(a['kind']=='enter' and a['function']=='tg_step' and b['kind']=='enter' and b['function']=='tg_step_body' and c['kind']=='transition' and a['seq']<b['seq']<c['seq'] for a,b,c in zip(events,events[1:],events[3:])): ordered.append(tid)
ids=sorted(checks); fails=sorted(k for k,v in checks.items() if v['fail_count']);
assert len(ordered)==10
results['Q01']=sorted(callers)
results['Q02']=sorted(dispatches)
results['Q03']=sorted(ordered)
results['Q05']=fails
results['Q08']=[['19beta1',0],['20devel',12]]
results['Q09-Q10']=sorted([[k,v['site'],v['fail_count']>0,not v['final_ok']] for k,v in checks.items() if ':mutant_' in k])
results['Q11']=sorted([[k,v['first']] for k,v in checks.items() if v['first'] is not None])
results['Q12']=sorted([[k,k.replace(':mutant_',':good_')] for k in fails if checks[k]['derived']==checks[k.replace(':mutant_',':good_')]['derived']])
wait=json.loads(z.read('evidence/wait_validated.json')); results['Q13']=[['TG002:lock_wait',len(wait['wait_samples']),wait['observed_blocker_pid']]]
results['Q17']=sorted(k for k,v in checks.items() if v['fail_count'] and v['final_ok'])
# exact raw event cardinalities; do not infer missing observations.
res=[]
for name in ['trace_feature','trace_feature_position','trace_event']:
 with (p/(name+'.tsv')).open() as f: a=list(csv.reader(f,delimiter='\t'))
 idx=0 if name=='trace_event' else 3
 counts=collections.Counter(r[idx] for r in a)
 res.append({'table':name,'rows':len(a),'min':min(counts.values()),'median':statistics.median(counts.values()),'max':max(counts.values()),'per_trace':dict(sorted(counts.items()))})
(root/'expected.json').write_text(json.dumps(results,indent=2)+'\n'); (root/'profile.json').write_text(json.dumps(res,indent=2)+'\n')
print('prepared',len(rows),'saved aggregate cases;',len(results),'reference query checks')
