import csv,json,pathlib,struct,statistics,time,sys
P=pathlib.Path(__file__).parent; O=pathlib.Path(sys.argv[1]) if len(sys.argv)>1 else P/'results'; magic=0x5447303039620001

def read(data):
 off=0; tx=1; seq=1; last=0; ident=None; frames=[]
 while off<len(data):
  if len(data)-off<80: raise ValueError('torn header')
  m,start,t,first,n,lost,err,terminal,pid,typ=struct.unpack_from('<10Q',data,off); off+=80
  assert m==magic and t==tx and first==seq and n<=16 and err==0 and terminal in (1,2,3)
  if len(data)-off<n*24: raise ValueError('torn body')
  if ident is None: ident=(pid,start,typ)
  assert ident==(pid,start,typ)
  kinds=[]
  for i in range(n):
   s,ns,k,res=struct.unpack_from('<QQII',data,off); off+=24
   assert s==first+i and ns>=last and k in range(1,7) and res==0
   last=ns; kinds.append(k)
  frames.append(dict(tx=t,first=first,count=n,lost=lost,terminal=terminal,kinds=kinds)); tx+=1; seq+=n+lost
 return ident,frames

def main():
 t0=time.perf_counter_ns(); files={int(p.name.split('-')[0]):p for p in O.glob('*.bin') if p.name[0].isdigit()}; pids=json.loads((O/'bench-pids.json').read_text()); modes={p['pid']:p for p in pids}; controls=[p for pid,p in files.items() if pid not in modes and not p.name.startswith('crash-')]; assert len(controls)==1
 ident,frames=read(controls[0].read_bytes()); assert [(f['terminal'],f['count'],f['lost']) for f in frames]==[(1,0,0),(1,6,0),(2,6,0),(2,9,0),(1,6,0),(1,16,8),(1,6,0),(1,0,0)]
 full=list(range(1,7)); assert frames[3]['kinds']==full+[1,2,3] and frames[5]['kinds']==(full*4)[:16]; assert frames[6]['kinds']==full
 sql=(O/'sql.log').read_text(); assert 'error_state 22012' in sql and sql.splitlines().count('1')==3
 for cut in (1,8,79):
  try: read(controls[0].read_bytes()[:-cut]); raise AssertionError('torn frame accepted')
  except ValueError: pass
 rows=list(csv.DictReader((O/'bench.csv').open())); assert len(rows)==900 and all(r['sum']=='8390656' for r in rows)
 ns={m:[int(r['wall_ns']) for r in rows if int(r['mode'])==m] for m in range(3)}; assert all(len(x)==300 for x in ns.values()); useful=0; total=0
 for p in pids:
  if p['mode']!=2: assert p['pid'] not in files; continue
  blob=files[p['pid']].read_bytes(); _,f=read(blob); assert len(f)==p['count']+1 and f[0]['count']==0 and all(x['kinds']==full and x['terminal']==1 and x['lost']==0 for x in f[1:]); useful+=len(f)-1-10; total+=len(blob)
 f=json.loads((O/'frida.json').read_text()); assert f['result']=='8390656' and [(r[2],r[3]) for r in f['trace']['rows']]==[(k,i) for i in range(3) for k in ('enter','exit')]; assert not f['trace']['lost'] and not f['trace']['clock_errors']
 validate_ns=time.perf_counter_ns()-t0
 cr=json.loads((O/'crash.json').read_text()); _,cf=read((O/'crash-journal.bin').read_bytes()); assert cf==cr['frames'] and cr['recovered_sum']==11 and cr['same_bytes'] and cr['open_transaction_expected_missing']
 t0=time.perf_counter_ns(); nodes={r['name']:int(r['node_id']) for r in csv.DictReader((P.parent/'TG-003'/'functions.tsv').open(),delimiter='\t') if r['file']=='src/backend/executor/execMain.c'}; anchors={str(i):nodes[n] for i,n in enumerate(['standard_ExecutorStart','standard_ExecutorStart','standard_ExecutorRun','standard_ExecutorRun','standard_ExecutorEnd','standard_ExecutorEnd'],1)}; assert list(anchors.values())==[4641,4641,4643,4643,4647,4647]; joined=[anchors[str(k)] for _ in range(useful) for k in full]; join_ns=time.perf_counter_ns()-t0
 s=dict(control_frames=frames,benchmark={str(m):dict(n=len(v),median_us=statistics.median(v)/1000,sum_ns=sum(v)) for m,v in ns.items()},validated_benchmark_observations=useful,validated_hook_events=len(joined),journal_bytes_including_warmups=total,validation_ns=validate_ns,join_ns=join_ns,anchors=anchors,observations_per_sec_query_only=useful*1e9/sum(ns[2]),observations_per_sec_conservative_serial=useful*1e9/(sum(ns[2])+validate_ns+join_ns),reference='3 hook pairs, separate run',torn_tail_controls='3 rejected')
 print(json.dumps(s,indent=2))
if __name__=='__main__': main()
