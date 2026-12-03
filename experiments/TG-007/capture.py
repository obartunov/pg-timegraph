import argparse,csv,json,os,time,pathlib,statistics,collections
import frida
from pqlab import Connection
from query_cases import CASES
P=pathlib.Path(__file__).parent
R=pathlib.Path(os.environ.get('TG007_PGKG_DIR','/mnt/data/pgkg-tg003/result'))
SEED='''pg_parse_query pg_plan_query standard_planner PortalRun standard_ExecutorStart standard_ExecutorRun standard_ExecutorFinish standard_ExecutorEnd ExecInitNode ExecProcNodeFirst ExecSeqScan ExecSeqScanWithQual ExecSeqScanWithProject ExecSeqScanWithQualProject ExecSeqScanEPQ ExecIndexScan ExecIndexOnlyScan ExecBitmapHeapScan ExecSort ExecAgg ExecHashJoin ExecNestLoop ExecMergeJoin ExecLimit ExecModifyTable ExecUpdate ExecUpdateAct ExecInterpExpr ExecEvalFuncExprFusage ExecEvalFuncExprStrictFusage heap_beginscan heap_getnextslot heapam_index_plain_tuple_getnext_slot heapam_index_only_tuple_getnext_slot heapam_index_only_heap_fetch heap_hot_search_buffer HeapTupleSatisfiesMVCC HeapTupleSatisfiesUpdate heapam_tuple_update heap_update heap_insert heap_toast_insert_or_update RelationGetBufferForTuple ReadBufferExtended btbeginscan btgettuple _bt_first _bt_search _bt_next ginbeginscan gingetbitmap btgetbitmap jsonb_object_field_text jsonb_set int4_sum int4pl pg_detoast_datum pg_detoast_datum_packed detoast_attr toast_fetch_datum XLogInsert XLogFlush EvalPlanQual XactLockTableWait WaitOnLock ProcSleep CommitTransaction LockAcquireExtended'''.split()
def hooks(names):
 rows=list(csv.DictReader(open(R/'compiled-symbols.tsv'),delimiter='\t'))
 by=collections.defaultdict(list)
 for r in rows: by[r['symbol']].append(r)
 picked=[]; missing=[]
 for name in dict.fromkeys(names):
  candidates=[r for r in by[name] if int(r['size'])>=16]
  if len(candidates)!=1:
   missing.append({'name':name,'eligible':len(candidates)}); continue
  r=candidates[0]
  picked.append(dict(id=len(picked),name=name,offset='0x'+r['address_hex'],size=int(r['size'])))
 return picked,missing

def dump(path,obj): path.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n')
def plan_nodes(plan):
 yield plan['Node Type']
 for child in plan.get('Plans',[]): yield from plan_nodes(child)

def run(c,case):
 for k,v in case['settings'].items(): c.execute(f'SET {k} = {v}')
 if case['rollback']: c.execute('BEGIN')
 try:
  t=time.monotonic_ns(); r=c.execute(case['sql']); dt=time.monotonic_ns()-t
  values=[list(row) for row in r.rows]
  if values!=case['expected']: raise AssertionError((case['name'],values,case['expected']))
  return dt,values
 finally:
  if case['rollback']: c.execute('ROLLBACK')

def setup_settings(c,case):
 for k,v in case['settings'].items(): c.execute(f'SET {k} = {v}')

def query_only(c,case):
 t=time.monotonic_ns(); r=c.execute(case['sql']); dt=time.monotonic_ns()-t
 values=[list(row) for row in r.rows]
 assert values==case['expected'],(case['name'],values,case['expected'])
 return dt,values

def main():
 ap=argparse.ArgumentParser(); ap.add_argument('--wave',default='seed');ap.add_argument('--extra');ap.add_argument('--only',nargs='*');a=ap.parse_args()
 O=P/'results'/a.wave;O.mkdir(exist_ok=True)
 names=SEED+ (json.loads(pathlib.Path(a.extra).read_text()) if a.extra else [])
 hs,missing=hooks(names);dump(O/'hooks.json',{'requested':names,'hooks':hs,'unresolved':missing})
 print('hooks',len(hs),'unresolved',missing,flush=True)
 cases=[x for x in CASES if not a.only or x['name'] in a.only]
 with Connection() as c:
  c.execute("SET statement_timeout='5s'")
  print('backend',c.pid,'uid',os.getuid(),'Frida',frida.__version__,flush=True)
  manifest=[]
  for case in cases:
   setup_settings(c,case)
   pl=json.loads(c.execute('EXPLAIN (FORMAT JSON) '+case['sql']).scalar())[0]
   ns=list(plan_nodes(pl['Plan']))
   assert case['expected_plan'] in ns,(case['name'],ns)
   if case['name']=='group_sort':
    assert pl['Plan'].get('Strategy')=='Sorted' and 'Sort' in ns,(case['name'],pl)
   dump(O/(case['name']+'.plan.json'),pl)
   times=[run(c,case)[0] for _ in range(5)]
   manifest.append(dict(case=case,plan_nodes=ns,baseline_ns=times))
  session=frida.attach(c.pid); script=None
  try:
   script=session.create_script((P/'capture.js').read_text()); script.load()
   api=script.exports_sync; info=api.setup(hs);dump(O/'attach.json',info)
   print('installed',len(info['installed']),'failed',info['failed'],flush=True)
   if not info['installed']: raise RuntimeError('no probes installed')
   for rec in manifest:
    case=rec['case']; setup_settings(c,case)
    # Compare attached/inactive vs enabled, in the same backend.
    rec['attached_inactive_ns']=[run(c,case)[0] for _ in range(3)]
    if case['rollback']: c.execute('BEGIN')
    try:
     api.start(60000); dt,values=query_only(c,case); trace=api.stop()
    finally:
     if case['rollback']: c.execute('ROLLBACK')
    trace.update(case=case['name'],backend=c.pid,client_wall_ns=dt,sql=case['sql'],outcome=values)
    dump(O/(case['name']+'.raw.json'),trace)
    rec.update(enabled_ns=dt,outcome=values,events=len(trace['rows']),lost=trace['lost'],clock_errors=trace['clock_errors'])
    print(case['name'],ns if False else rec['plan_nodes'],len(trace['rows']),'loss',trace['lost'],'baseline_us',round(statistics.median(rec['baseline_ns'])/1000,1),'enabled_us',round(dt/1000,1),flush=True)
   api.cleanup();script.unload();script=None
  finally:
   if script is not None:
    try: script.unload()
    except Exception: pass
   session.detach()
  assert c.execute('SELECT amount FROM tg007.t WHERE id=5').scalar()=='-5'
  assert c.execute('SELECT count(*) FROM tg007.t').scalar()=='64'
  dump(O/'runs.json',manifest)
  print('all query oracles PASS; rollback and SQL after detach PASS',flush=True)
if __name__=='__main__':main()
