#!/usr/bin/env python3
"""Join saved TG-002 evidence to exact source and executable. No fresh SQL run.
Observed runtime edges, source provenance and phase associations are separate."""
import csv, json, hashlib, subprocess, pathlib as P, sys, collections, re
out,kit,tg=map(P.Path,sys.argv[1:]);s=kit/'src';binary=kit/'install/bin/postgres';g=json.loads((out/'pgkg.json').read_text());a=g['anchors'];nodes=g['nodes'];files=g['files'];sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
assert sha(binary)==g['binary_sha256']=='64e22618c431aaf2ca0fb5248e0b409b2e16c20adb653de2d0c5d3f04c642acd'
raw=subprocess.check_output(['readelf','-Ws',str(binary)],text=True);symbols=set()
for l in raw.splitlines():
 p=l.split(None,7)
 if len(p)==8 and p[0].endswith(':') and p[3]=='FUNC' and p[6]!='UND' and re.fullmatch('[0-9a-fA-F]+',p[1]):symbols.add((int(p[1],16),int(p[2]),p[4],p[5],p[6],p[7]))
with (out/'compiled-symbols.tsv').open('w') as f:
 w=csv.writer(f,delimiter='\t',lineterminator='\n');w.writerow(['address_hex','size','binding','visibility','section','symbol']);w.writerows((f'{addr:x}',sz,bind,vis,sec,name) for addr,sz,bind,vis,sec,name in sorted(symbols))
# DWARF resolve every distinct saved caller address, using return-address - 1.
# Module-specific offsets use the exact archived .so, not the native kernel.
lookup={};joins=[];ct=collections.Counter();phasehooks={'planner':'trace_planner','executor_start':'trace_start','executor_run':'trace_run','executor_finish':'trace_finish','executor_end':'trace_end'}
for r in map(json.loads,(tg/'evidence/corpus.jsonl').read_text().splitlines()):
 b=r['build'];o=r['observations'];l=r['labels_separate'];tid=r['trace_id'];variant=l['variant'];assert b['postgres_sha256']==sha(binary) and b['numeric_c_sha256']==sha(s/'src/backend/utils/adt/numeric.c');assert b['module_sha256']==sha(tg/(variant+'.so'));assert b['source_file_sha256']==sha(tg/'src'/(variant+'.c'))
 # The copied body is verified against the exact kernel source by normalization.
 native=(s/'src/backend/utils/adt/numeric.c').read_text().splitlines()[6383:6412]; excerpt='\n'.join(native).strip();copied=(tg/'src/int4_sum.original.c').read_text().strip();assert excerpt==copied,(excerpt,copied)
 origin=min(x['start_ns'] for x in o['phase_spans']);events=[]
 for ph in o['phase_spans']:
  events.append({'type':'phase-association','time_ns':ph['start_ns']-origin,'end_ns':ph['end_ns']-origin,'node':a['phase_api'][ph['phase']],'observed_hook':phasehooks[ph['phase']],'phase':ph['phase'],'raw_line':ph['raw_line'],'note':'Recorded hook span; kernel API association, not measured kernel function entry/exit.'});ct['phase_associations']+=1
 for e in o['events']:
  if e['kind']=='enter':
   off=e['caller_return_offset'];iscore=e['function']=='tg_step';exe=binary if iscore else tg/(variant+'.so');key=(sha(exe),off)
   if key not in lookup:lookup[key]=subprocess.check_output(['addr2line','-f','-i','-e',str(exe),hex(off-1)],text=True).splitlines()
   frames=lookup[key];assert frames[0]==e['resolved_caller']['function'],(frames,e)
   if iscore:
    assert frames[1].endswith('/src/backend/executor/execExprInterp.c:5975'),frames
    events.append({'type':'runtime-edge','time_ns':e['ns']-origin,'node':a['fmgr_caller'],'site':a['fmgr_site'],'target':'module:'+variant+':tg_step','module_sha256':b['module_sha256'],'event_seq':e['seq'],'raw_line':e['raw_line'],'return_offset':off,'dwarf':frames,'note':'Observed realized indirect call, not static direct edge.'});ct['kernel_dynamic_edges']+=1
   else:
    assert frames[1].endswith('/src/'+variant+'.c:40'),frames
    events.append({'type':'module-edge','time_ns':e['ns']-origin,'source':'module:'+variant+':tg_step','target':'module:'+variant+':tg_step_body','module_sha256':b['module_sha256'],'event_seq':e['seq'],'raw_line':e['raw_line'],'dwarf':frames});ct['module_dynamic_edges']+=1
  if e['kind']=='transition':
   q=next(x for x in l['step_oracle'] if x['event_seq']==e['seq']);events.append({'type':'obligation-evidence','time_ns':e['ns']-origin,'node':a['int4_sum'],'relation':'derived-from, not observed native call','module':'module:'+variant+':tg_step_body','obligation':'SUM-I1','local_ok':q['local_ok'],'raw_line':e['raw_line'],'event_seq':e['seq'],'oracle':q});ct['transition_evidence']+=1
 joins.append({'trace_id':tid,'build':b,'events':sorted(events,key=lambda x:x['time_ns']),'obligations':[{'id':'SUM-I1','scope':'copied module body; native final result independently checked, native internal state unobserved','anchor':a['int4_sum'],'local_violations':l['local_violations'],'sql_oracle_ok':l['sql_oracle_ok']} ]})
# Lock observations: actual resource and PIDs, no fictitious function call or continuous wait.
w=json.loads((tg/'evidence/wait_validated.json').read_text());tr=json.loads((tg/'evidence/lock_wait.trace.json').read_text())['traceEvents'];run=w['contended_run'];origin=run['start_ns']-round(next(e['ts'] for e in tr if e['name']=='executor_run')*1000);events=[]
for e in tr:
 if e['cat']=='phase':events.append({'type':'phase-association','time_ns':round(e['ts']*1000),'end_ns':round((e['ts']+e['dur'])*1000),'node':a['phase_api'][e['name']],'observed_hook':phasehooks[e['name']],'phase':e['name'],'raw_line':e['args']['raw_line']});ct['phase_associations']+=1
for samp in w['wait_samples']:
 ob=samp['observation'];assert ob['wait_event']=='transactionid';assert ob['blockers']==[w['observed_blocker_pid']];events.append({'type':'wait-sample','time_ns':samp['start_ns']-origin,'end_ns':samp['end_ns']-origin,'waiter':ob['pid'],'blockers':ob['blockers'],'resource':ob['wait_event'],'locks':ob['locks'],'candidate_node':a['xid_wait_candidate'],'note':'Sample window; function candidate only, not observed.'});ct['wait_samples']+=1
joins.append({'trace_id':'lock_wait','events':sorted(events,key=lambda x:x['time_ns']),'obligations':[{'id':'LOCK-I1','scope':'sampled wait and outcome only','candidate_anchor':a['xid_wait_candidate']},{'id':'EPQ','scope':'inferred from outcome; no direct function observation','candidate_anchor':a['epq_candidate']} ]})
ph=w['plain_run'];joins.append({'trace_id':'lock_plain','events':[{'type':'phase-association','time_ns':0,'end_ns':ph['end_ns']-ph['start_ns'],'node':a['phase_api']['executor_run'],'phase':'executor_run','raw_line':ph['raw_line']}],'obligations':[]});ct['phase_associations']+=1
assert len(joins)==12;assert ct['kernel_dynamic_edges']==ct['module_dynamic_edges']==ct['transition_evidence']==36;assert ct['wait_samples']==4
result={'source_snapshot':'f03a0f8','binary_sha256':g['binary_sha256'],'traces':joins,'summary':dict(ct),'compiled_function_symbols':len(symbols),'dwarf_mappings':len(lookup),'limitations':['All runtime evidence from saved TG-002; no new query executed.','Symbols are a compiled inventory, not complete source-to-binary mapping.','Phase associations are not observed core function calls.','Module body is not native int4_sum.','Wait samples are not exact intervals or observed lock/EPQ function calls.']}
(out/'trace-join.json').write_text(json.dumps(result,ensure_ascii=False,separators=(',',':'))+'\n');print(json.dumps({k:v for k,v in result.items() if k!='traces'},indent=2))
