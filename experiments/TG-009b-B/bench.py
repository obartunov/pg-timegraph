#!/usr/bin/env python3
"""Exploratory matched modes and actual journal-only serial verified corpus rate."""
import csv,json,os,pathlib,random,statistics,time,subprocess,collections
from decimal import Decimal
from pqlab import Connection
from read_journal import read
import analyze
G=pathlib.Path(os.environ['TG009BB_LAB']); O=G/'results'; J=G/'journal'; module=G/'journal.so'; graph=pathlib.Path(__file__).resolve().parent.parent/'TG-003'
cases=[('sum_null','SELECT sum(x) FROM (VALUES (10::int),(NULL::int),(-10::int),(NULL::int),(7::int)) v(x)','7'),('all_null','SELECT sum(x) FROM (VALUES (NULL::int),(NULL::int)) v(x)',None),('empty_sum','SELECT sum(x) FROM generate_series(1,0) x',None),('numeric','SELECT sum(x::numeric+0.125::numeric) FROM generate_series(1,64) x',str(sum(Decimal(x)+Decimal('0.125') for x in range(1,65)))),('sum256','SELECT sum(x::int) FROM generate_series(1,256) x',str(sum(range(1,257))))]

def load(c,mode):
    c.execute(f'SET tg009bb.mode={mode}'); c.execute(f"LOAD '{module}'")
def run(c,case):
    t=time.perf_counter_ns(); v=c.execute(case[1]).scalar(); ns=time.perf_counter_ns()-t
    assert v==case[2],(case,v); return ns,v

def load_frames(pid):
    p,=J.glob(f'{pid}-*.bin'); b=p.read_bytes(); return p,b,read(b)
def validate(pid,ledger,save):
    p,b,d=load_frames(pid); (O/save).write_bytes(b); ends=[f for f in d['frames'] if f['kind']==2]; terms={f['tx']:f['kind'] for f in d['frames'] if f['kind'] in (4,5,6)}
    assert len(ends)==len(ledger) and not d['open_capture'] and not d['unclosed_tx']
    for f,c in zip(ends,ledger):
        n=f['native']; assert f['flags']==0 and terms[f['tx']]==4 and not n['lost'] and not n['clock_errors'] and not n['open_spans'] and not n['mismatch'],(f['tx'],c)
    return b,ends

def mapper(ends):
    offsets={f for e in ends for k,f,r in e['native']['events']}; t=time.perf_counter_ns()
    frames=analyze.frames_for(offsets); nodes=collections.defaultdict(list)
    for r in csv.DictReader((graph/'functions.tsv').open(),delimiter='\t'): nodes[(r['file'],r['name'])].append((int(r['line']),int(r['end_line']),int(r['node_id'])))
    mapping={}
    for off,fs in frames.items():
        candidates={node for f in fs for a,b,node in nodes[(f['file'],f['function'])] if f['line'] is not None and a<=f['line']<=b}
        mapping[off]=next(iter(candidates)) if len(candidates)==1 else None
    return mapping, time.perf_counter_ns()-t

def main():
    rng=random.Random(90902); sessions={}; ledgers=collections.defaultdict(list); rows=[]
    try:
        for mode in range(3):
            for i in range(2):
                c=Connection(); load(c,mode); sessions[mode,i]=c
                for case in cases: run(c,case); ledgers[c.pid].append(case[0])
        for rep in range(10):
            tasks=[(mode,i,case) for mode,i in sessions for case in cases]; rng.shuffle(tasks)
            for mode,i,case in tasks:
                c=sessions[mode,i]; ns,v=run(c,case); ledgers[c.pid].append(case[0]); rows.append(dict(mode=mode,session=i,pid=c.pid,repeat=rep,case=case[0],query_ns=ns,result=v))
        for (mode,i),c in sessions.items():
            if mode==2: validate(c.pid,ledgers[c.pid],f'bench-{i}.bin')
            else: assert not list(J.glob(f'{c.pid}-*.bin'))
    finally:
        for c in sessions.values(): c.close()
    with (O/'bench.csv').open('w') as f:
        w=csv.DictWriter(f,fieldnames=rows[0].keys()); w.writeheader(); w.writerows(rows)
    (O/'bench-ledger.json').write_text(json.dumps(ledgers,indent=2)+'\n')
    # Calibrate symbol-to-source mapping on the separate matched-mode benchmark cohort, not the dedicated e2e cohort.
    ends=[]
    for i in range(2): ends.extend([f for f in read((O/f'bench-{i}.bin').read_bytes())['frames'] if f['kind']==2])
    mapping,cold=mapper(ends); (O/'source-map.json').write_text(json.dumps({hex(k):v for k,v in sorted(mapping.items())},indent=2)+'\n')
    # Dedicated independent journal-only serial cycle; workload, file read, CRC/structure validation and cached source join.
    c=Connection(); load(c,2); pid=c.pid; ledger=[]; e2e_rows=[]; workload=cases*20; rng.shuffle(workload)
    t=time.perf_counter_ns(); cpu=time.process_time_ns()
    for case in workload:
        ns,v=run(c,case); ledger.append(case[0]); e2e_rows.append(dict(case=case[0],query_ns=ns,result=v))
    c.close(); t1=time.perf_counter_ns(); b,fs=validate(pid,ledger,'e2e.bin'); t2=time.perf_counter_ns()
    observations=[]; unmapped=0; unknown=0
    for case,f in zip(ledger,fs):
        n=f['native']; anchors=set()
        for k,fn,ret in n['events']:
            if fn not in mapping: unknown+=1
            a=mapping.get(fn)
            if a is None: unmapped+=1
            else: anchors.add(a)
        observations.append(dict(case=case,tx=f['tx'],event_count=n['count'],anchors=sorted(anchors)))
    t3=time.perf_counter_ns(); cpu=time.process_time_ns()-cpu
    assert unknown==0 and all(o['anchors'] for o in observations), (unknown,observations)
    (O/'e2e-ledger.json').write_text(json.dumps(dict(pid=pid,rows=e2e_rows,observations=observations),indent=2)+'\n')
    summary=dict(rows=len(rows),modes={str(m):{c[0]:dict(n=len(v),median_us=statistics.median(v)/1000) for c in cases if (v:=[r['query_ns'] for r in rows if r['mode']==m and r['case']==c[0]])} for m in range(3)},e2e=dict(observations=len(observations),events=sum(x['event_count'] for x in observations),bytes=len(b),query_ns=t1-t,read_validate_save_ns=t2-t1,cached_join_ns=t3-t2,wall_ns=t3-t,client_cpu_ns=cpu,observations_per_sec=len(observations)*1e9/(t3-t),cold_map_ns=cold,unique_function_offsets=len(mapping),mapped_offsets=sum(a is not None for a in mapping.values()),unmapped_events=unmapped,unknown_offsets=unknown))
    (O/'bench-summary.json').write_text(json.dumps(summary,indent=2)+'\n'); print(json.dumps(summary,indent=2))
if __name__=='__main__': main()
