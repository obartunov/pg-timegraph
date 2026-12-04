#!/usr/bin/env python3
"""Join version-local compiler events to TG-003 source anchors. No assumed physical edge for inline/unknown callers."""
from compare import *
import re, importlib.util
os.environ['TG007_PG_BIN']=str(P)
spec=importlib.util.spec_from_file_location('tg7analyze',ROOT.parent/'TG-007/analyze.py'); mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
G=ROOT.parent/'TG-003'; node_by=collections.defaultdict(list);nodes={}
for r in csv.DictReader(open(G/'functions.tsv'),delimiter='\t'):
    n=dict(id=int(r['node_id']),file=r['file'],line=int(r['line']),end=int(r['end_line']),name=r['name'],usr=r['usr']);nodes[n['id']]=n;node_by[n['file'],n['name']].append(n)
static={(int(r['caller_node']),int(r['target_node'])) for r in csv.DictReader(open(G/'resolved-edges.tsv'),delimiter='\t')}
segments=[]
for line in subprocess.check_output(['readelf','-Wl',str(P)],text=True).splitlines():
    p=line.split()
    if p and p[0]=='LOAD' and 'E' in p[6:-1]: segments.append((int(p[2],16),int(p[2],16)+int(p[4],16)))
assert segments
in_exec=lambda addr:any(a<=addr<b for a,b in segments)
byoffset=collections.defaultdict(list)
for name,defs in rows.items():
    for addr,size in defs:byoffset[addr].append(name)
traces={path.name.split('.')[0]:decode(path.read_bytes()) for path in O.glob('*.native-only.bin')}; assert len(traces)==12
pairs=collections.Counter(); counts=collections.Counter(); stack_checks={}; target_addrs=set(); rets=set()
for key,n in traces.items():
    stack=[]; mis=0
    for e in n['events']:
        f,r=e['function'],e['ret']
        if e['kind']==1:
            pairs[f,r]+=1;stack.append(f);target_addrs.add(f)
            if in_exec(r-1):rets.add(r)
        elif stack and stack[-1]==f: stack.pop()
        else: mis+=1
    stack_checks[key]=dict(open=len(stack),mismatch=mis);assert not stack and not mis,(key,stack,mis)
t=time.monotonic(); fframes=mod.frames_for({f for f in target_addrs if in_exec(f)}|{r-1 for r in rets}); instr=mod.disasm_endpoints(rets); elapsed=time.monotonic()-t
for fs in fframes.values():
    for f in fs:
        candidates=[n['id'] for n in node_by[f['file'],f['function']] if f['line'] is not None and n['line']<=f['line']<=n['end']]
        f['node']=candidates[0] if len(candidates)==1 else None
result=[];anchored=set()
for (fn,ret),count in sorted(pairs.items()):
    ff=fframes.get(fn,[]); rf=fframes.get(ret-1,[]); inst=instr.get(ret); names=byoffset.get(fn,[]); cat='outside_exec_or_unresolved'
    if inst:
        m=re.match(r'callq?\s+(?:0x)?([0-9a-f]+)\b',inst['asm'])
        if m: cat='direct_verified' if int(m[1],16)==fn else 'other_direct_target_or_inline_or_tail'
        elif re.match(r'callq?\s+\*',inst['asm']): cat='indirect_continuation_candidate'
        else: cat='noncall_continuation'
    target=next((x['node'] for x in ff if x['node'] is not None and x['function'] in names),None); caller=rf[0]['node'] if rf else None
    if target is not None: anchored.add(target)
    if caller is not None: anchored.add(caller)
    result.append(dict(fn=hex(fn),ret=hex(ret),count=count,category=cat,symbols=names,caller_frames=rf,callee_frames=ff,caller_node=caller,callee_node=target,static_pair=(caller,target) in static if caller is not None and target is not None else None,instruction=inst))
    counts[cat]+=1
summary=dict(traces=len(traces),events=sum(t['count'] for t in traces.values()),entries=sum(pairs.values()),unique_function_offsets=len(target_addrs),unique_return_function_pairs=len(result),unique_pair_categories=dict(counts),anchored_nodes=len(anchored),both_endpoints=sum(x['caller_node'] is not None and x['callee_node'] is not None for x in result),direct_verified_pairs=sum(x['category']=='direct_verified' for x in result),stack_checks=stack_checks,symbolization_and_disassembly_s=elapsed)
assert summary['events']==2*summary['entries']
dump('native-graph-edges.json',result);dump('native-graph-summary.json',summary);dump('native-graph-nodes.json',[nodes[i] for i in sorted(anchored)]);print(summary)
