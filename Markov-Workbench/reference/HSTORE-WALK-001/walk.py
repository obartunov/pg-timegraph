"""Offline inspection, Python >=3.9. No SQL engine, server, or saved execution results."""
from collections import defaultdict,deque
from pathlib import Path
import csv,hashlib,itertools,json,re
root=Path(__file__).resolve().parent
def read(name):return (root/'input'/name).read_text()
def load(name):return json.loads(read(name))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def tsv(name):return list(csv.DictReader(read(name).splitlines(),delimiter='\t'))
g=load('pgkg-hstore-extended.json')
cat=load('semantic-catalog.json')
ext=g['extensions']['pgkg_b02_semantic']
assert g['source_snapshot']==cat['source']['commit'][:7]
assert g['binary_sha256']==cat['source']['tg003_binary_sha256']
assert ext['semantic_relations']==cat['relations']
files=load('source-sha256.json')
verified=[]
for path,digest in files.items():
 if Path(path).name in ['ginget.c','ginlogic.c','execScan.h','executor.h','gin.h','tableam.h']:
  assert digest==sha(root/'input'/Path(path).name),path
  verified.append(path)
assert len(verified)==6
nodes=g['nodes']; names=defaultdict(list); adj=defaultdict(list)
for i,n in enumerate(nodes): names[n[4]].append(i)
for a,b,count in g['edges']: adj[a].append(b)
def name(i):return nodes[i][4]
def idx(s):
 (i,)=names[s];return i
def bfs(start):
 prev={start:None};q=deque([start])
 while q:
  a=q.popleft()
  for b in adj[a]:
   if b not in prev:prev[b]=a;q.append(b)
 return prev
def path(prev,end):
 out=[]
 if end not in prev:return None
 while end is not None:out.append(name(end));end=prev[end]
 return out[::-1]
P=bfs(idx('exec_simple_query'))
watch='raw_parser oper create_index_paths ExecInitBitmapHeapScan ExecProcNode ExecBitmapHeapScan BitmapHeapNext index_getbitmap gingetbitmap gin_extract_hstore_query gin_consistent_hstore hstore_contains'.split()
report=dict(source=cat['source'],verified_by_TG003_source_hash=verified,nodes=len(nodes),edges=len(g['edges']),
            direct_bfs_including_start=len(P),reachable={x:idx(x) in P for x in watch},
            shortest_oper=path(P,idx('oper')),separate_structure=ext['structural_edges'])
assert 'transformSortClause' in report['shortest_oper']
# Named hypotheses for this simple SELECT. Verify every pair, do not infer order of execution.
paths={
 'parse':'exec_simple_query pg_parse_query raw_parser',
 'predicate':'exec_simple_query pg_analyze_and_rewrite_fixedparams parse_analyze_fixedparams transformTopLevelStmt transformOptionalSelectInto transformStmt transformSelectStmt transformWhereClause transformExpr transformExprRecurse transformAExprOp make_op oper',
 'paths':'exec_simple_query pg_plan_queries pg_plan_query planner standard_planner subquery_planner grouping_planner query_planner make_one_rel set_base_rel_pathlists set_rel_pathlist set_plain_rel_pathlist create_index_paths',
 'initialize':'exec_simple_query PortalStart ExecutorStart standard_ExecutorStart InitPlan ExecInitNode ExecInitBitmapHeapScan',
 'run':'exec_simple_query PortalRun PortalRunSelect ExecutorRun standard_ExecutorRun ExecutePlan ExecProcNode',
 'access':'ExecBitmapHeapScan ExecScan ExecScanExtended ExecScanFetch',
 'bitmap':'BitmapHeapNext BitmapTableScanSetup MultiExecProcNode MultiExecBitmapIndexScan index_getbitmap',
 'keys':'gingetbitmap ginNewScanKey FunctionCall7Coll',
 'prepare':'gingetbitmap ginNewScanKey ginFillScanKey ginInitConsistentFunction',
 'pending':'gingetbitmap scanPendingInsert',
 'probe':'gingetbitmap startScan startScanKey',
 'candidate':'gingetbitmap scanGetItem keyGetItem',
 'dispatch':'shimTriConsistentFn directBoolConsistentFn FunctionCall8Coll',
 'exact_bitmap':'gingetbitmap tbm_add_tuples',
 'fetch':'BitmapHeapNext table_scan_bitmap_next_tuple',
 'recheck':'BitmapHeapNext ExecQualAndReset ExecQual ExecEvalExprSwitchContext'}
pairs=set();fragments={}
for label,chain in paths.items():
 ids=list(map(idx,chain.split()))
 for a,b in zip(ids,ids[1:]):
  assert b in adj[a],(name(a),name(b));pairs.add((a,b))
 fragments[label]=[dict(id=i,fn=name(i),file=g['files'][nodes[i][0]],line=nodes[i][1]) for i in ids]
report.update(checked_fragments=fragments,unique_pairs=len(pairs))
# These are selected gaps, not a reconstruction of actual dynamic edges.
gaps={239488:'ExecProcNodeFirst',77820:'ExecBitmapHeapScan',239476:'BitmapHeapNext',14579:'gingetbitmap',
      227876:'gin_extract_hstore_query',4949:'shimTriConsistentFn',5062:'shimTriConsistentFn',
      227883:'gin_consistent_hstore',239247:'heapam_scan_bitmap_next_tuple',239493:'ExecInterpExpr'}
why={239488:'first invocation of plan node',77820:'bitmap heap plan, no instrument wrapper',
     239476:'scan access method; normal non-EPQ branch',14579:'index AM handler is GIN',
     227876:'ginNewScanKey caller, gin_hstore_ops slot 3',4949:'setup, slot 4 present and 6 absent',
     5062:'exact candidate, slot 4 present and 6 absent',227883:'directBoolConsistentFn caller, slot 4',
     239247:'heap table AM',239493:'interpreter assumed; exact evaluator not deduced'}
sites={int(r['site_id']):r for r in tsv('indirect-sites.tsv')}
report['hypotheses']=[]
for site,target in gaps.items():
 v=sites[site];a=int(v['caller_node']);b=idx(target)
 assert b not in adj[a]; report['hypotheses'].append(dict(site=v,possible_target=target,condition=why[site]))
report['heap_candidate_initializer']=[r for r in tsv('selected-initializer-refs.tsv') if 'heapam_scan_bitmap_next_tuple' in r.values()]
report['expression_gap']='The evaluated operator must resolve to hstore_contains. No specific interpreter opcode or callback site inferred.'
report['plan']='UNKNOWN. Compare logical predicate with assumed ordinary nonparallel GIN bitmap path.'
# Check the definition files independently of the SQL layout of the question.
ddl=read('hstore--1.4.sql');opclass=ddl.split('CREATE OPERATOR CLASS gin_hstore_ops')[1].split(';')[0]
slots={int(i):s for i,s in re.findall(r'FUNCTION\s+(\d+)\s+(\w+)',opclass)}
strategy=int(re.search(r'OPERATOR\s+(\d+)\s+@>',opclass)[1])
op=next(o for o in cat['operations'] if o['sql']=='@>')
assert strategy==op['strategy']==7 and op['candidate_logic']=='all' and op['recheck'] is True
assert re.search(r'HStoreContainsStrategyNumber\s+7\b',read('hstore.h'))
assert re.search(r'CREATE OPERATOR @> \([^;]*PROCEDURE = hs_contains',ddl)
assert re.search("CREATE FUNCTION hs_contains[^;]*'MODULE_PATHNAME','hstore_contains'",ddl)
assert [slots[i] for i in (2,3,4)]==['gin_extract_hstore','gin_extract_hstore_query','gin_consistent_hstore'] and 6 not in slots
for word,i in [('EXTRACTVALUE',2),('EXTRACTQUERY',3),('CONSISTENT',4),('TRICONSISTENT',6)]:
 assert re.search(r'GIN_'+word+r'_PROC\s+'+str(i)+r'\b',read('gin.h'))
report['binding']=dict(op=op,sql_function='hs_contains',c_symbol='hstore_contains',slots=slots,model='baseline, no patch')
# Manually supplied finite semantics. Parse ONLY non-empty one-letter key => digit pairs of this fixture.
sql=(root/'query.sql').read_text()
def hs(s):
 assert re.fullmatch(r'[ab]=>[12](,[ab]=>[12])*',s)
 pairs=[p.split('=>') for p in s.split(',')];d=dict(pairs);assert len(d)==len(pairs);return d
rows={int(i):hs(s) for i,s in re.findall(r"\((\d+), '([^']+)'::hstore\)",sql)}
query=hs(re.search(r"WHERE h @> '([^']+)'::hstore",sql)[1])
assert len(query)==1 and len(rows)==2
def encode(h):return [z for k,v in sorted(h.items()) for z in ('K'+k,'V'+v)]
def exact(row,q):return all(row.get(k)==v for k,v in q.items())
def shim_probe(first):
 # Specialization of ginlogic.c:148-221 for two entries and a single MAYBE.
 arr=['M','M'];arr[first]=False
 vectors=[[False,False],[False,False]];vectors[1][1-first]=True
 results=[all(x) for x in vectors];assert not any(results)
 return dict(assumed_first=first,entryRes=arr,bool_inputs=vectors,results=results,ternary=False,nrequired=1)
def scenario(rows,q):
 tokens=encode(q);postings=defaultdict(list)
 for i,r in rows.items():
  for x in encode(r):postings[x].append(i)
 flags={i:[i in postings.get(x,[]) for x in tokens] for i in rows}
 candidates=[i for i in rows if all(flags[i])]
 result=[i for i in candidates if exact(rows[i],q)]
 seq=[i for i in rows if exact(rows[i],q)]
 assert result==seq
 return dict(rows=rows,query=tokens,postings=postings,logical_check=flags,candidates=candidates,recheck=op['recheck'],result=result,seq_model=seq,skip_recheck=candidates)
A=scenario(rows,query);B=scenario(dict(zip(rows,reversed(list(rows.values())))),query)
assert A['postings']==B['postings'] and A['result']!=B['result']
report.update(assumptions='typed hstore; visible independent tuples, unique keys, no NULL; fixed snapshot; no concurrent writes, triggers or RLS; built GIN, no pending records, default strategy search, no lossy pages or fuzzy cap',world_A=A,world_B=B,setup_order_cases=[shim_probe(i) for i in (0,1)])
# Finite domain. The exact test is shared by the sequential model and heap recheck.
allrows={i+1:dict(zip('ab',v)) for i,v in enumerate(itertools.product('12',repeat=2))}
tests=[scenario(allrows,{k:v}) for k in 'ab' for v in '12']
report['finite_control']=dict(tests=tests,predicates=16,false_positives=sum(len(t['candidates'])-len(t['result']) for t in tests))
# Counterfactual reachability test on a private copy only. NOT dispatch inference.
report['callers']={x:[name(i) for i,v in adj.items() if idx(x) in v] for x in ('FunctionCall7Coll','FunctionCall8Coll','ExecProcNode')}
orig=adj
adj=defaultdict(list,{i:v.copy() for i,v in orig.items()})
for site,target in gaps.items():
 adj[int(sites[site]['caller_node'])].append(idx(target))
adj[idx('gin_extract_hstore_query')].append(idx('gin_extract_hstore'))
Z=bfs(idx('exec_simple_query'))
report['hypothetical_connectivity_only']={fn:path(Z,idx(fn)) for fn in ('gingetbitmap','gin_extract_hstore_query','gin_consistent_hstore','hstore_contains')}
assert report['hypothetical_connectivity_only']['hstore_contains'] is None
adj=orig
report['inputs']={p.name:sha(p) for p in sorted((root/'input').iterdir())}
report['inputs']['query.sql']=sha(root/'query.sql')
print(json.dumps(report,indent=2,ensure_ascii=False))
