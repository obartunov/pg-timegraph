#!/usr/bin/env python3
"""Import two existing graph extraction snapshots. Candidate identity is not proven lineage."""
import argparse,csv,hashlib,json,struct,time,collections, pathlib, sys
P=pathlib.Path
ap=argparse.ArgumentParser();ap.add_argument('inputs',type=P,help='TG003 working tree: old-index/, result/, tg002/');ap.add_argument('out',type=P);a=ap.parse_args();root=a.inputs; out=a.out;out.mkdir(parents=True,exist_ok=True)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p):
 with p.open(newline='') as f: yield from csv.DictReader(f,delimiter='\t')
def put(name,rows):
 with (out/(name+'.tsv')).open('w',newline='') as f:
  w=csv.writer(f,delimiter='\t',lineterminator='\n');w.writerows(tuple('\\N' if x is None else x for x in r) for r in rows)
def jd(x):return json.dumps(x,ensure_ascii=False,separators=(',',':'),sort_keys=True)
t0=time.perf_counter();old=root/'old-index';new=root/'result';
# Preserve both independently anchored definitions and every signature variant.
oldgroups=collections.defaultdict(set)
for r in read(old/'functions.tsv'):
 k=(r['file'],int(r['line']),int(r['column']),r['name'],r['usr']);oldgroups[k].add((int(r['end_line']),r['type']))
nodes={1:{i:(*k,sorted(v)) for i,(k,v) in enumerate(sorted(oldgroups.items()))},2:{int(r['node_id']):(r['file'],int(r['line']),int(r['col']),r['name'],r['usr'],json.loads(r['variants'])) for r in read(new/'functions.tsv')}}
def key(v):return (v[0],v[4],v[3])
bykey={g:collections.defaultdict(list) for g in nodes}
for g,ns in nodes.items():
 for n,v in ns.items():bykey[g][key(v)].append(n)
shared={k for k in bykey[1].keys() & bykey[2].keys() if len(bykey[1][k])==len(bykey[2][k])==1}
# All ambiguous or unmatched nodes are isolated to the extraction version.
entity={};mapping={};nextid=0
for k in sorted(shared):
 nextid+=1;entity[nextid]=(*k,'candidate-path-usr-name')
 for g in (1,2):mapping[g,bykey[g][k][0]]=nextid
for g,ns in nodes.items():
 for n,v in sorted(ns.items()):
  if (g,n) not in mapping:
   nextid+=1;mapping[g,n]=nextid;entity[nextid]=(*key(v),'version-local')
assert len(mapping)==sum(map(len,nodes.values()))
for g,ns in nodes.items(): assert len({mapping[g,n] for n in ns})==len(ns)
# Coverage is a property of the extraction, not a semantic proof of absence.
coverage={g:{r['path']:r for r in json.load(open(p/'parse-manifest.json'))} for g,p in [(1,old),(2,new)]}
common={p for p in coverage[1].keys()&coverage[2].keys() if coverage[1][p]['status']==coverage[2][p]['status']=='ok'}
common_config={p for p in common if coverage[1][p]['configured'] and coverage[2][p]['log_matched']}
old_edge_raw=[];old_amb=[];edges={1:{},2:{}};old_key_rows=0
for i,r in enumerate(read(old/'resolved-direct-edges.tsv')):
 old_key_rows+=1;sk=(r['source_file'],r['source_usr'],r['source_name']);tk=(r['target_file'],r['target_usr'],r['target_name']);s=bykey[1].get(sk,[]);t=bykey[1].get(tk,[])
 if len(s)!=1 or len(t)!=1:
  old_amb.append((i,*sk,*tk,len(s),len(t)));continue
 assert (s[0],t[0]) not in edges[1];edges[1][s[0],t[0]]=None
for r in read(new/'resolved-edges.tsv'):
 s,t=int(r['caller_node']),int(r['target_node']);assert s in nodes[2] and t in nodes[2] and (s,t) not in edges[2];edges[2][s,t]=int(r['static_site_count'])
assert len(edges[1])+len(old_amb)==old_key_rows
# Global dictionary of candidate-normalized edge identities, membership remains per graph.
normalized={g:{(mapping[g,s],mapping[g,t]):(s,t,n) for (s,t),n in es.items()} for g,es in edges.items()}
for g in edges: assert len(normalized[g])==len(edges[g])
pairs=sorted(normalized[1].keys()|normalized[2].keys());edge_ids={p:i+1 for i,p in enumerate(pairs)}
both=normalized[1].keys()&normalized[2].keys();only1=normalized[1].keys()-normalized[2].keys();only2=normalized[2].keys()-normalized[1].keys()
mask_counts=collections.Counter();edge_rows=[];member_rows=[]
for p in pairs:
 mask=int(p in normalized[1])+2*int(p in normalized[2]);mask_counts[mask]+=1
 comparable=(entity[p[0]][3]==entity[p[1]][3]=='candidate-path-usr-name' and entity[p[0]][0] in common_config and entity[p[1]][0] in common_config)
 edge_rows.append((edge_ids[p],*p,'static-direct',mask,comparable))
 for g in (1,2):
  if p in normalized[g]:member_rows.append((g,edge_ids[p],*normalized[g][p]))
# Record exact input identities. 20devel is a snapshot, not a released tag.
graph_rows=[(1,19,'19beta1','beta','git:89eafad297a9b01ad77cfc1ab93a433e0af894b0',sha(old/'parse-manifest.json')),(2,20,'20devel','development','kit:f03a0f8:4b784e158eaced17683a6f4c294505b0d2d6cc6fafc7b93ccb3ed59d4e6705b9',sha(new/'parse-manifest.json'))]
put('graph_revision',graph_rows);put('entity',((e,*v) for e,v in entity.items()));put('node_version',((g,n,mapping[g,n],v[0],v[1],v[2],v[3],v[4],jd(v[5])) for g,ns in nodes.items() for n,v in sorted(ns.items())));put('coverage',((g,p,r['status'],r.get('configured',r.get('log_matched',False)),jd(r['flags'])) for g,rs in coverage.items() for p,r in sorted(rs.items())));put('edge_catalog',edge_rows);put('edge_membership',member_rows);put('ambiguous_old_edge',old_amb)
# Reconstruct independently extracted local edges from dictionary + membership, verify exactly.
for g in (1,2):
 reconstructed={(s,t):n for gg,e,s,t,n in member_rows if gg==g};assert reconstructed==edges[g]
 reconstructed_keys={(entity[s][0],entity[s][1],entity[s][2],entity[t][0],entity[t][1],entity[t][2]) for s,t in pairs if (1 if g==1 else 2)&(int((s,t) in normalized[1])+2*int((s,t) in normalized[2]))}
 # Key-level projection may collapse ambiguous anchors; exact local equality above is authoritative.
# Compact membership experiment: normalized uint32 pairs + 1-byte mask (not full source graph).
for g in (1,2):
 with (out/f'edges-g{g}.bin').open('wb') as f:
  for s,t in sorted(normalized[g]):f.write(struct.pack('<II',s,t))
with (out/'edge-membership.bin').open('wb') as f:
 for _,s,t,_,mask,_ in edge_rows:f.write(struct.pack('<IIB',s,t,mask))
for g in (1,2):
 recovered={(s,t) for s,t,mask in struct.iter_unpack('<IIB',(out/'edge-membership.bin').read_bytes()) if mask & (1<<(g-1))}
 assert recovered==set(normalized[g])
# Import immutable observed evidence (only g=2), not synthetic evidence for old versions.
join=json.load(open(new/'trace-join.json'));assert join['source_snapshot']=='f03a0f8'
trace_rows=[];event_rows=[];features=[];position_rows=[]
for t in join['traces']:
 tid='TG002:'+t['trace_id'];build=t.get('build') or {};assert build.get('source_snapshot','f03a0f8')=='f03a0f8';assert build.get('postgres_sha256',join['binary_sha256'])==join['binary_sha256'];variant=('mutant-module' if t['trace_id'].startswith('mutant_') else 'original-module' if t['trace_id'].startswith('good_') else 'no-sum-module')
 trace_rows.append((tid,2,join['binary_sha256'],build.get('module_sha256'),variant,jd({k:v for k,v in t.items() if k!='events'})))
 fs=collections.defaultdict(list)
 for pos,e in enumerate(t['events']):
  typ=e['type'];n=e.get('node');candidate=e.get('candidate_node');assert n is None or n in nodes[2];assert candidate is None or candidate in nodes[2]
  event_rows.append((tid,pos,2,typ,e['time_ns'],e.get('end_ns'),n,candidate,jd(e)))
  f=[]
  if typ=='phase-association':f.append(('phase-associated-entity',str(mapping[2,n])))
  if typ=='runtime-edge':f.extend([('observed-caller-entity',str(mapping[2,n])),('runtime-dispatch-target',e['module_sha256']+':'+e['target'])])
  if typ=='module-edge':f.append(('observed-module-edge',e['module_sha256']+':'+e['source']+'->'+e['target']))
  if typ=='obligation-evidence':f.extend([('provenance-entity',str(mapping[2,n])),('obligation-pass' if e['local_ok'] else 'obligation-fail',e['obligation'])])
  if typ=='wait-sample':f.extend([('wait-sample-resource',e['resource']),('candidate-only-entity',str(mapping[2,candidate]))])
  for kind,val in f:fs[kind,val].append((pos,e['time_ns']));position_rows.append((2,kind,val,tid,pos))
 for (kind,val),p in fs.items():features.append((2,kind,val,tid,len(p),p[0][0],p[-1][0]))
put('trace',trace_rows);put('trace_event',event_rows);put('trace_feature',features);put('trace_feature_position',position_rows)
# Verify event-to-feature counts and source membership; no old graph evidence manufactured.
assert all(r[1]==2 for r in trace_rows) and all(r[0]==2 for r in features)
assert len({(r[0],r[1],r[2],r[3]) for r in features})==len(features)
# Exact case oracle from saved TG002: three failing traces, including masked SQL result.
fails=sorted(r[3] for r in features if r[1]=='obligation-fail' and r[2]=='SUM-I1');assert fails==['TG002:mutant_all_null','TG002:mutant_masked','TG002:mutant_mixed'],fails
waits=[r for r in features if r[1]=='wait-sample-resource'];assert len(waits)==1 and waits[0][4]==4
obs=[r for r in features if r[1]=='observed-caller-entity'];assert sum(r[4] for r in obs)==36
# Anchor differences are not implementation changes. Only report candidate identity and recorded memberships.
comparable_counts=collections.Counter(r[4] for r in edge_rows if r[5]);
summary={'graphs':[{'id':g,'label':graph_rows[g-1][2],'nodes':len(nodes[g]),'resolved_local_edges':len(edges[g]),'clean_c_units':sum(r['status']=='ok' for r in coverage[g].values())} for g in (1,2)],'old_definition_records':sum(len(v) for v in oldgroups.values()),'old_original_edge_records':old_key_rows,'old_ambiguous_edges_retained':len(old_amb),'matched_candidate_entities':len(shared),'global_candidate_entities':len(entity),'version_local_nodes':{str(g):len(nodes[g])-len(shared) for g in (1,2)},'common_clean_units':len(common),'common_configured_clean_units':len(common_config),'edge_masks':dict(mask_counts),'comparable_candidate_edge_masks':dict(comparable_counts),'independent_edge_bytes':sum((out/f'edges-g{g}.bin').stat().st_size for g in (1,2)),'shared_edge_mask_bytes':(out/'edge-membership.bin').stat().st_size,'real_traces':len(trace_rows),'real_events':len(event_rows),'real_distinct_postings':len(features),'real_positional_postings':len(position_rows),'failing_traces':fails,'input_sha256':{str(p.relative_to(root)):sha(p) for p in [old/'functions.tsv',old/'resolved-direct-edges.tsv',old/'parse-manifest.json',new/'functions.tsv',new/'resolved-edges.tsv',new/'parse-manifest.json',new/'trace-join.json']},'prepare_seconds':round(time.perf_counter()-t0,3),'note':'Membership of extracted graph, not proven source change or semantic lineage. Old ambiguous records preserved, compact pair representation excludes them.'}
(out/'summary.json').write_text(json.dumps(summary,indent=2)+'\n');print(json.dumps(summary,indent=2))
