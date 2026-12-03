"""Join Frida observations to exact saved TG-003 static graph, conservatively."""
import argparse, csv, json, re, subprocess, pathlib, collections, statistics, hashlib, sys, os
P=pathlib.Path(__file__).parent
R=pathlib.Path(os.environ.get('TG007_PGKG_DIR','/mnt/data/pgkg-tg003/result'))
BIN=os.environ.get('TG007_PG_BIN','/tmp/tg003-lab/pg-dev-kit/install/bin/postgres')
def load(path): return json.loads(path.read_text())
def dump(path,obj): path.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n')
def tbl(path): return csv.DictReader(open(path),delimiter='\t')
def frames_for(addrs):
 if not addrs:return {}
 p=subprocess.run(['addr2line','-a','-f','-i','-e',BIN],input=''.join(f'{a:x}\n' for a in sorted(addrs)),text=True,capture_output=True,check=True)
 out={}; addr=None; name=None
 for line in p.stdout.splitlines():
  if re.fullmatch(r'0x[0-9a-f]+',line):
   assert name is None; addr=int(line,16);out[addr]=[]
  elif name is None: name=line
  else:
   m=re.match(r'(.*?):(\d+)(?:\s.*)?$',line)
   file=m[1] if m else line; ln=int(m[2]) if m else None
   if '/src/src/' in file: file='src/'+file.split('/src/src/',1)[1]
   out[addr].append({'function':name,'file':file,'line':ln});name=None
 assert set(out)==addrs and name is None
 return out

def disasm_endpoints(rets):
 out={}
 p=subprocess.Popen(['objdump','-d','-w',BIN],stdout=subprocess.PIPE,text=True,errors='replace')
 pat=re.compile(r'^\s*([0-9a-f]+):\s+((?:[0-9a-f]{2}\s+)+)(.*)$')
 for l in p.stdout:
  m=pat.match(l)
  if not m:continue
  start=int(m[1],16); end=start+len(m[2].split())
  if end in rets:
   out[end]={'start':start,'end':end,'asm':m[3].strip()}
 assert p.wait()==0
 return out

def main():
 ap=argparse.ArgumentParser();ap.add_argument('waves',nargs='+');ap.add_argument('--out',required=True);a=ap.parse_args()
 O=P/'results'/a.out;O.mkdir(exist_ok=True)
 node_by=collections.defaultdict(list); nodes={}
 for r in tbl(R/'functions.tsv'):
  n={'id':int(r['node_id']),'file':r['file'],'line':int(r['line']),'end_line':int(r['end_line']),'function':r['name'],'usr':r['usr']};nodes[n['id']]=n;node_by[(n['file'],n['function'])].append(n)
 def anchor(f):
  cand=[n for n in node_by[(f['file'],f['function'])] if f['line'] is not None and n['line']<=f['line']<=n['end_line']]
  return cand[0]['id'] if len(cand)==1 else None
 rets=set();targets=set();inputs=[]
 for wave in a.waves:
  W=P/'results'/wave; hm={h['id']:h for h in load(W/'hooks.json')['hooks']};attach=load(W/'attach.json')
  assert all(h in hm for h in attach['installed'])
  targets.update(int(h['offset'],16) for h in hm.values())
  for path in sorted(W.glob('*.raw.json')):
   t=load(path); assert t['backend']==attach['pid']
   inputs.append((wave,hm,t))
   for e in t['rows']:
    if e[2]=='enter' and e[5][0]=='postgres':rets.add(int(e[5][1],16))
 ff=frames_for({r-1 for r in rets}|targets); asm=disasm_endpoints(rets)
 for fs in ff.values():
  for f in fs:f['node']=anchor(f)
 # Static direct pairs and exact source line candidates.
 static={(int(r['caller_node']),int(r['target_node'])) for r in tbl(R/'resolved-edges.tsv')}
 locs={(f['file'],f['line']) for r in rets for f in ff[r-1]};sites=collections.defaultdict(list)
 for r in tbl(R/'calls.tsv'):
  k=(r['file'],int(r['line']))
  if k in locs:
   sites[k].append({n:r[n] for n in ('site_id','caller','callee','reference_kind','status','caller_node','target_node','col')})
 edges={};cases=[]; all_nodes=set(); hooked_all=set(); observed_targets=set(); caller_counts=collections.Counter(); frontier={}; union_k=set(); total=collections.Counter(); unknown_ret=0
 for wave,hm,t in inputs:
  hooked_all.update(h['name'] for h in hm.values())
  enters={}; stack_by=collections.defaultdict(list); kind_counts=collections.Counter(); ids=set(); callee_nodes=set(); exact_nodes=set(); violations=[]; non_lifo=0; last=-1; prevseq=0; spans=[]
  for e in t['rows']:
   n,ns,kind,hid,pair,ret,tid=e
   assert n>prevseq and ns>=last,(wave,t['case'],e,prevseq,last)
   prevseq=n;last=ns; h=hm[hid];target=int(h['offset'],16);cf=ff[target];target_node=next((f['node'] for f in cf if f['node'] is not None and f['function']==h['name']),None)
   if kind=='enter':
    assert pair is None; enters[n]=e; stack_by[tid].append(n); observed_targets.add(h['name']);
    if target_node is not None:callee_nodes.add(target_node);exact_nodes.add(target_node)
    if ret[0]!='postgres':
     unknown_ret+=1;kind_counts['outside_kernel']+=1;continue
    r=int(ret[1],16);fs=ff[r-1];cf0=fs[0] if fs else {};src=cf0.get('node'); ins=asm.get(r);cat='return_continuation_only'
    if ins:
     match=re.match(r'callq?\s+(?:0x)?([0-9a-f]+)\b',ins['asm'])
     if match:
      cat='direct_verified' if int(match[1],16)==target else 'direct_other_target_or_tail'
     elif re.match(r'callq?\s+\*',ins['asm']): cat='indirect_call_continuation'
    k=(r,h['offset']); key=f'{r:x}:{h["offset"]}'
    if k not in edges:
     cand=sites[(cf0.get('file'),cf0.get('line'))]
     edges[k]={'id':key,'return_offset':hex(r),'callee_symbol':h['name'],'callee_offset':h['offset'],'caller_frames':fs,'callee_frames':cf,'caller_node':src,'callee_node':target_node,'instruction':ins,'kind':cat,'static_pair':(src,target_node) in static if src is not None and target_node is not None else None,'ast_candidates':cand,'count':0,'traces':[]}
    edge=edges[k];edge['count']+=1
    if key not in ids:edge['traces'].append(wave+'/'+t['case']);ids.add(key)
    kind_counts[cat]+=1
    if src is not None:exact_nodes.add(src)
    if fs:
     physical=fs[-1];name=physical['function'];caller_counts[name]+=1
     if physical['node'] is not None:frontier[name]=physical['node']
   elif kind=='exit':
    assert pair in enters,(wave,t['case'],e);en=enters.pop(pair)
    assert en[3]==hid and en[6]==tid
    if stack_by[tid] and stack_by[tid][-1]==pair:stack_by[tid].pop()
    else:
     non_lifo+=1;stack_by[tid].remove(pair)
    spans.append({'entry':pair,'exit':n,'start_ns':en[1],'end_ns':ns,'hook':hid,'function':h['name'],'node':target_node,'return_offset':en[5]})
   else:raise ValueError(kind)
  # Return continuations are not claimed as immediate call edges unless machine target matches.
  assert len(t['rows'])+t['lost']+t['clock_errors']==t['seq']
  rawfile=f'../{wave}/{t["case"]}.raw.json';all_nodes.update(exact_nodes);union_k.update(ids)
  case={'wave':wave,'name':t['case'],'raw':rawfile,'origin':t['origin'],'events':len(t['rows']),'entry_count':sum(e[2]=='enter' for e in t['rows']),'closed_spans':len(spans),'unclosed_entries':len(enters),'non_lifo':non_lifo,'lost':t['lost'],'clock_errors':t['clock_errors'],'node_count':len(exact_nodes),'callee_count':len(callee_nodes),'edge_count':len(ids),'kind_counts':dict(kind_counts),'edge_ids':sorted(ids),'sql':t['sql'],'outcome':t['outcome'],'client_wall_ns':t['client_wall_ns']}
  cases.append(case);total.update(kind_counts)
  dump(O/(wave+'-'+t['case']+'.spans.json'),{'case':case,'spans':spans,'unclosed':list(enters.values())})
 e=list(edges.values()); ec=collections.Counter(x['kind'] for x in e)
 summary={'case_count':len(cases),'event_count':sum(x['events'] for x in cases),'entry_count':sum(x['entry_count'] for x in cases),'spans':sum(x['closed_spans'] for x in cases),'unclosed':sum(x['unclosed_entries'] for x in cases),'non_lifo':sum(x['non_lifo'] for x in cases),'lost':sum(x['lost'] for x in cases),'clock_errors':sum(x['clock_errors'] for x in cases),'hooked_symbols':len(hooked_all),'observed_target_symbols':len(observed_targets),'pgkg_nodes_with_exact_anchors':len(all_nodes),'distinct_return_target_pairs':len(e),'unique_pairs_by_kind':dict(ec),'occurrences_by_kind':dict(total),'source_mapped_pairs':sum(x['caller_node'] is not None and x['callee_node'] is not None for x in e),'resolved_static_pair_present':sum(x['static_pair'] is True for x in e),'resolved_static_pair_absent':sum(x['static_pair'] is False for x in e),'distinct_source_pairs':len({(x['caller_node'],x['callee_node']) for x in e if x['caller_node'] is not None and x['callee_node'] is not None}),'direct_confirmed_source_pairs':len({(x['caller_node'],x['callee_node']) for x in e if x['kind']=='direct_verified' and x['caller_node'] is not None and x['callee_node'] is not None}),'unknown_ret':unknown_ret}
 # Expand only to physical callers actually seen, with exact DWARF->source anchor and unique eligible symbol.
 sym=collections.defaultdict(list)
 for r in tbl(R/'compiled-symbols.tsv'):
  if int(r['size'])>=16:sym[r['symbol']].append(r)
 extra=[n for n,c in caller_counts.most_common() if n not in hooked_all and n in frontier and len(sym[n])==1][:24]
 summary['frontier_selected']=extra
 dump(O/'summary.json',summary);dump(O/'edges.json',e);dump(O/'cases.json',cases);dump(O/'frontier.json',extra)
 dump(O/'source-nodes.json',[nodes[n] for n in sorted(all_nodes)])
 print(json.dumps(summary,indent=2))
 print('Examples of indirect-call continuations with exact anchors absent from static direct pairs:')
 for x in [x for x in e if x['kind']=='indirect_call_continuation' and x['static_pair'] is False][:25]:
  f=x['caller_frames'][0]; print(f['function'],'->',x['callee_symbol'],f['file'],f['line'],x['count'])
if __name__=='__main__':main()
