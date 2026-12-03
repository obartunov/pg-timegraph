import json,csv,pathlib,statistics,collections,sys
from query_cases import CASES
P=pathlib.Path(__file__).parent;R=P/'results';A=R/'analysis-all';O=R/'perfetto';O.mkdir(exist_ok=True)
def read(p):return json.loads(p.read_text())
def write(p,x):p.write_text(json.dumps(x,ensure_ascii=False,separators=(',',':'))+'\n')
expected={c['name']:c['expected'] for c in CASES};expected.update(plain_lock=[['100']],contended_lock=[],owner_commit=[])
cases=read(A/'cases.json');edges=read(A/'edges.json');summary=read(A/'summary.json');nodes=read(A/'source-nodes.json');ns={n['id'] for n in nodes}
assert len(cases)==23 and len(edges)==summary['distinct_return_target_pairs']
assert len(ns)==summary['pgkg_nodes_with_exact_anchors']
if '--fresh' not in sys.argv:
 assert len(edges)==180 and len(ns)==144
ids={e['id'] for e in edges};assert len(ids)==len(edges)
assert all(e['caller_node'] is None or e['caller_node'] in ns for e in edges)
assert all(e['callee_node'] is None or e['callee_node'] in ns for e in edges)
all_counts=collections.Counter();lock_events=[];rows=[]
for c in cases:
 wave,name=c['wave'],c['name'];raw=read(R/wave/(name+'.raw.json'));trace=read(A/(wave+'-'+name+'.spans.json'))
 assert c['outcome']==raw['outcome']==expected[name],(wave,name,c['outcome'])
 assert raw['lost']==raw['clock_errors']==0 and len(raw['rows'])==raw['seq']==c['events']
 es={e[0]:e for e in raw['rows']};assert len(es)==len(raw['rows'])
 assert list(es)==list(range(1,raw['seq']+1))
 hs={h['id']:h for h in read(R/wave/'hooks.json')['hooks']}
 used=set();trace_events=[]
 for x in trace['spans']:
  en,ex=es[x['entry']],es[x['exit']];assert en[2]=='enter' and ex[2]=='exit' and en[0]==ex[4] and en[3]==ex[3] and en[6]==ex[6];assert en[1]==x['start_ns'] and ex[1]==x['end_ns']
  assert not ({en[0],ex[0]}&used);used.update([en[0],ex[0]])
  ev=dict(name=x['function'],cat='observed_function',ph='X',ts=x['start_ns']/1000,dur=(x['end_ns']-x['start_ns'])/1000,pid=raw['backend'],tid=en[6],args={'entry_seq':en[0],'exit_seq':ex[0],'pgkg_node':x['node'],'return_continuation':x['return_offset']})
  trace_events.append(ev)
 for e in trace['unclosed']:
  assert es[e[0]]==e and e[2]=='enter' and e[0] not in used
  used.add(e[0]);trace_events.append(dict(name=hs[e[3]]['name']+' (open at capture end)',cat='open_interval',ph='i',s='t',ts=e[1]/1000,pid=raw['backend'],tid=e[6],args={'entry_seq':e[0]}))
 assert used==set(es)
 for e in raw['rows']:
  if e[2]=='enter' and e[5][0]=='postgres':
   key=f"{int(e[5][1],16):x}:{hs[e[3]]['offset']}";assert key in ids;all_counts[key]+=1
 assert c['edge_count']==len(c['edge_ids']) and set(c['edge_ids'])<=ids
 write(O/(wave+'-'+name+'.trace.json'),{'traceEvents':trace_events,'displayTimeUnit':'ms','metadata':{'capture_origin_monotonic_ns':raw['origin'][0]*10**9+raw['origin'][1],'case':name,'scope':'selected functions only; instrumented wall durations; open intervals are instant marks'}})
 if name in ['contended_lock','owner_commit']:
  origin=raw['origin'][0]*10**9+raw['origin'][1]
  lock_events.extend((origin+round(ev['ts']*1000),ev) for ev in trace_events)
 rows.append({'wave':wave,'case':name,'events':c['events'],'spans':c['closed_spans'],'open_at_end':c['unclosed_entries'],'edge_pairs':c['edge_count'],'mapped_nodes':c['node_count'],'client_wall_ns':c['client_wall_ns']})
assert all_counts==collections.Counter({e['id']:e['count'] for e in edges})
lock=read(R/'lock-evidence.json');assert lock['final_balance']=='100' and lock['plain_outcome']==[['100']] and lock['waiter_outcome']==[] and len(lock['matching'])>=2
base=min([x[0] for x in lock_events]+[lock['matching'][0][0]])
combined=[]
for stamp,ev in lock_events:combined.append(dict(ev,ts=(stamp-base)/1000))
for lo,hi,xid in lock['matching']:
 combined.append(dict(name='lock observation: xid '+xid,ph='X',cat='sql_sample_window',ts=(lo-base)/1000,dur=(hi-lo)/1000,pid=0,tid=1,args={'waiter':lock['waiter'],'owner':lock['owner'],'meaning':'sampling window; not continuous wait proof'}))
write(O/'lock-combined.trace.json',{'traceEvents':sorted(combined,key=lambda x:x['ts']),'displayTimeUnit':'ms','metadata':{'capture_origin_monotonic_ns':base,'note':'same-host monotonic clock; observer samples identify blocker independently; no inferred causal edge from timestamp alone'}})
with (R/'trace-profile.csv').open('w') as f:
 w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
perf=[]
for wave in ['seed','expanded']:
 for r in read(R/wave/'runs.json'):
  base=statistics.median(r['baseline_ns']);attached=statistics.median(r['attached_inactive_ns']);
  perf.append(dict(wave=wave,case=r['case']['name'],baseline_median_ns=base,attached_inactive_median_ns=attached,enabled_single_ns=r['enabled_ns'],ratio=r['enabled_ns']/base,events=r['events']))
with (R/'overhead.csv').open('w') as f:
 w=csv.DictWriter(f,fieldnames=list(perf[0]));w.writeheader();w.writerows(perf)
print(f'PASS: {len(cases)} streams, independent SQL expected results, {len(edges)} pair occurrence counts, {len(ns)} anchors, every raw event accounted for, {len(cases)+1} Perfetto exports')
