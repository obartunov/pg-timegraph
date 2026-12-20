#!/usr/bin/env python3
"""Consolidate exact-snapshot libclang AST records; retain unresolved calls.
Graph is a selected-config structural graph, not a proof of runtime execution.
"""
import collections as C, csv, hashlib, json, pathlib as P, posixpath, sys, re, subprocess
scan,kit,out=map(P.Path,sys.argv[1:]);s=kit/'src';out.mkdir(exist_ok=True,parents=True)
F={};calls={};M=set();B=set(); manifests=[]
def pn(p):return posixpath.normpath(p) if p else ''
def writej(name,obj): (out/name).write_text(json.dumps(obj,ensure_ascii=False,separators=(',',':'))+'\n')
def tsv(name,cols,rows):
 with (out/name).open('w',newline='') as f:
  w=csv.writer(f,delimiter='\t',lineterminator='\n');w.writerow(cols);w.writerows(rows)
for f in sorted(scan.glob('[0-9]*.json')):
 m=json.loads(f.read_text());manifests.append(m)
 if m['status']!='ok':continue
 for line in f.with_suffix('.tsv').open():
  a=line.rstrip('\n').split('\t');k=a[0];assert len(a)=={'F':8,'C':16,'B':8,'M':5}[k],a
  a[1]=pn(a[1]);
  if k=='F':
   _,path,l,col,end,name,usr,typ=a;F.setdefault((path,int(l),int(col),name,usr),set()).add((int(end),typ))
  elif k=='C':
   _,path,l,col,caller,cu,kind,callee,tu,owner,decl,dl,typ,spell,sl,sc=a
   if kind=='FunctionDecl':owner=''
   key=(path,int(l),int(col),caller,cu,kind,callee,tu,owner);calls.setdefault(key,set()).add((pn(decl),int(dl),typ,pn(spell),int(sl),int(sc)))
  elif k=='M': M.add(tuple(a[1:]))
  else:B.add(tuple(a[1:]))
inv=json.loads((scan/'inventory.json').read_text());assert len(manifests)==inv['selected'];assert {m['path'] for m in manifests}=={r['path'] for r in inv['inputs']}
assert all(m['status']=='ok' for m in manifests if m['log_matched'])
writej('parse-manifest.json',manifests);writej('inventory.json',inv)
files=sorted({x[0] for x in F}|{x[0] for x in calls});fids={p:i for i,p in enumerate(files)}
byusr=C.defaultdict(list);byname=C.defaultdict(list);nodes=[]
for i,(k,v) in enumerate(sorted(F.items())):
 path,line,col,name,usr=k;end=max(e for e,t in v);nodes.append((path,line,col,end,name,usr,sorted(v)));byusr[usr].append(i);byname[name].append(i)
# Keep ambiguous contexts separate, use same-file disambiguation only when unique.
def resolve(usr,path):
 if not usr:return None
 ids=byusr.get(usr,[]);same=[i for i in ids if nodes[i][0]==path]
 if len(same)==1:return same[0]
 return ids[0] if len(ids)==1 else None
E=C.Counter();unresolved=C.Counter();site_rows=[];dispatch=[];by_caller=C.defaultdict(list);selected_sites=[]
for si,(k,v) in enumerate(sorted(calls.items())):
 path,l,col,caller,cu,kind,callee,tu,owner=k;src=resolve(cu,path);target=None
 if kind=='FunctionDecl' and tu:
  matches={i for decl,*_ in v if decl for i in byusr.get(tu,[]) if nodes[i][0]==decl};target=next(iter(matches)) if len(matches)==1 else (byusr[tu][0] if not matches and len(byusr[tu])==1 else None)
 status='resolved' if src is not None and target is not None else ('caller-unresolved' if src is None else 'target-unresolved' if kind=='FunctionDecl' else 'indirect-or-unclassified')
 if status=='resolved':E[(src,target)]+=1
 else:unresolved[status]+=1
 if src is not None:by_caller[src].append((si,path,l,col,kind,callee,owner,target,status))
 if kind!='FunctionDecl':dispatch.append((si,path,l,col,caller,kind,callee,owner,src))
 site_rows.append((si,path,l,col,caller,cu,kind,callee,tu,owner,src,target,status,json.dumps(sorted(v),separators=(',',':'))))
 if path=='src/backend/executor/execExprInterp.c' and l==5975 and caller=='ExecAggPlainTransByVal':selected_sites.append(si)
assert len(selected_sites)==1
siteid=selected_sites[0];q=site_rows[siteid];assert q[12]=='indirect-or-unclassified' and q[10] is not None
assert any(x[3]=='src/include/fmgr.h' and x[4]==172 for x in json.loads(q[13]))
# Record native source function identities for phase wrappers (semantic associations only).
def find(name,path):
 ids=[i for i in byname[name] if nodes[i][0]==path];assert len(ids)==1,(name,path,ids);return ids[0]
phase={k:find(n,p) for k,n,p in [('planner','planner','src/backend/optimizer/plan/planner.c'),('executor_start','ExecutorStart','src/backend/executor/execMain.c'),('executor_run','ExecutorRun','src/backend/executor/execMain.c'),('executor_finish','ExecutorFinish','src/backend/executor/execMain.c'),('executor_end','ExecutorEnd','src/backend/executor/execMain.c')]}
anchors={'int4_sum':find('int4_sum','src/backend/utils/adt/numeric.c'),'fmgr_caller':q[10],'fmgr_site':siteid,'phase_api':phase,'xid_wait_candidate':find('XactLockTableWait','src/backend/storage/lmgr/lmgr.c'),'epq_candidate':find('EvalPlanQual','src/backend/executor/execMain.c')}
# Verify source texts and record their hashes. Runtime anchor requires exact binary hash too.
assert 'FunctionCallInvoke(fcinfo)' in (s/q[1]).read_text().splitlines()[q[2]-1]
assert 'fn_addr' in (s/'src/include/fmgr.h').read_text().splitlines()[171]
assert 'PG_RETURN_ARG(0)' in (s/'src/backend/utils/adt/numeric.c').read_text().splitlines()[6392]
# Hash all source paths that appear in the graph, including generated files.
filehash={p:hashlib.sha256((s/p).read_bytes()).hexdigest() for p in files if (s/p).is_file()}
assert len(filehash)==len(files),(len(files),len(filehash))
tsv('functions.tsv',['node_id','file','line','col','end_line','name','usr','variants'],((i,*n[:-1],json.dumps(n[-1],separators=(',',':'))) for i,n in enumerate(nodes)))
tsv('calls.tsv',['site_id','file','line','col','caller','caller_usr','reference_kind','callee','callee_usr','field_owner','caller_node','target_node','status','declaration_and_spelling_alternatives'],site_rows)
tsv('resolved-edges.tsv',['caller_node','target_node','static_site_count'],((a,b,n) for (a,b),n in sorted(E.items())))
tsv('indirect-sites.tsv',['site_id','file','line','col','caller','reference_kind','callee','field_owner','caller_node'],dispatch)
tsv('selected-macros.tsv',['file','line','column','name'],sorted(M));tsv('selected-initializer-refs.tsv',['file','line','column','table','table_type','function','function_usr'],sorted(B));writej('source-sha256.json',filehash)
# Use a compact graph representation for the explorer. No fabricated edges.
groups=sorted({('/'.join(p.split('/')[:3]) if p.startswith('src/backend/') else '/'.join(p.split('/')[:2])) for p in files});gi={g:i for i,g in enumerate(groups)}
def group(p):return gi['/'.join(p.split('/')[:3]) if p.startswith('src/backend/') else '/'.join(p.split('/')[:2])]
compact={'source_snapshot':'f03a0f8','binary_sha256':hashlib.sha256((kit/'install/bin/postgres').read_bytes()).hexdigest(),'groups':groups,'files':files,'nodes':[[fids[p],l,col,end,n,group(p)] for p,l,col,end,n,u,v in nodes],'edges':[[a,b,n] for (a,b),n in sorted(E.items())],'anchors':anchors}
summary={'selected_c_files':len(manifests),'parsed':sum(m['status']=='ok' for m in manifests),'log_matched':sum(m['log_matched'] for m in manifests),'log_matched_parsed':sum(m['log_matched'] and m['status']=='ok' for m in manifests),'additional_parsed':sum(not m['log_matched'] and m['status']=='ok' for m in manifests),'not_parsed':sum(m['status']!='ok' for m in manifests),'nodes':len(nodes),'files':len(files),'callsites':len(calls),'resolved_edges':len(E),'resolved_sites':sum(E.values()),'unresolved':dict(unresolved),'indirect_sites':len(dispatch),'selected_macros':len(M),'selected_initializer_refs':len(B),'duplicate_usr_count':sum(len(v)>1 for v in byusr.values()),'anchors':anchors}
assert len(calls)==sum(E.values())+sum(unresolved.values());assert all(a>=0 and b>=0 and a<len(nodes) and b<len(nodes) for a,b in E)
compact['summary']=summary;writej('pgkg.json',compact);writej('summary.json',summary);print(json.dumps(summary,indent=2))
