#!/usr/bin/env python3
"""Local synthetic SQL fixtures, same-build compiler/Frida comparison."""
import collections, csv, hashlib, json, os, pathlib, random, struct, subprocess, sys, time, statistics, difflib
from pqlab import Connection, PGError
from query_cases import CASES, case, out
import frida
ROOT=pathlib.Path(__file__).resolve().parent
P=pathlib.Path(os.environ['TG008_PG_BIN']); O=pathlib.Path(os.environ['TG008_OUT']); O.mkdir(exist_ok=True,parents=True)
TG7=ROOT.parent/'TG-007'
NAMES='ExecAgg ExecInitAgg ExecEndAgg ExecIndexScan ExecInitIndexScan ExecEndIndexScan int4_sum int8_sum numeric_add numeric_in advance_aggregates agg_retrieve_direct'.split()
rows=collections.defaultdict(list)
for line in subprocess.check_output(['nm','-S','--defined-only',str(P)],text=True).splitlines():
    p=line.split()
    if len(p)==4 and p[2] in ('T','t'): rows[p[3]].append((int(p[0],16),int(p[1],16)))
hooks=[]
for n in NAMES:
    assert len(rows[n])==1,(n,rows[n]); addr,size=rows[n][0]; assert size>=16
    hooks.append(dict(id=len(hooks),name=n,offset=hex(addr),size=size))
byaddr={int(h['offset'],16):h['name'] for h in hooks}
def dump(name,obj): (O/name).write_text(json.dumps(obj,indent=2)+'\n')
def sha(b): return hashlib.sha256(b).hexdigest()
def decode(b):
    magic,n,lost,err,mode,base,origin=struct.unpack_from('<7Q',b)
    assert magic==0x5447303038000001 and len(b)==56+32*n
    events=[]
    for i,(fn,ret,t,k,z) in enumerate(struct.iter_unpack('<QQQII',b[56:])):
        assert k in (1,2) and z==0
        events.append(dict(seq=i+1,function=fn-base,ret=ret-base,tick=t-origin if t and mode else None,kind=k))
    if mode and not err: assert all(e['tick'] is not None and e['tick']>=0 for e in events) and all(a['tick']<=b['tick'] for a,b in zip(events,events[1:]))
    return dict(count=n,lost=lost,clock_errors=err,mode=mode,base=base,origin=origin,events=events)
def start(c,cap=65536,mode=1): c.execute(f'SELECT tg008_start({cap},{mode})')
def stop(c):
    v=c.execute('SELECT tg008_stop()').scalar(); assert v.startswith('\\x'); return bytes.fromhex(v[2:])
def settings(c,x):
    for k,v in x['settings'].items(): c.execute(f'SET {k}={v}')
def query(c,x):
    a=time.monotonic_ns(); r=c.execute(x['sql']); dt=time.monotonic_ns()-a
    assert [list(t) for t in r.rows]==x['expected'],(x['name'],r.rows,x['expected']); return dt
cases=CASES+[case('numeric','SELECT sum(x::numeric+0.125::numeric) FROM generate_series(1,64) AS t(x)',out(('2088.000',))),case('big_sum','SELECT sum(x::int) FROM generate_series(1,4096) AS t(x)',out((8390656,)))]
# Independent expected values: 1..64 sum=2080 plus 64*0.125=8; 1..4096 sum=8390656.
def matched(c,x,api):
    settings(c,x)
    if x['rollback']: c.execute('BEGIN')
    try:
        start(c); api.start(60000); dt=query(c,x); f=api.stop(); b=stop(c)
    finally:
        if x['rollback']: c.execute('ROLLBACK')
    n=decode(b); assert n['lost']==0 and n['clock_errors']==0 and f['lost']==0 and f['clock_errors']==0
    ne=[(e['kind'],byaddr[e['function']]) for e in n['events'] if e['function'] in byaddr]
    fe=[(1 if e[2]=='enter' else 2,hooks[e[3]]['name']) for e in f['rows']]
    a=collections.Counter(ne); z=collections.Counter(fe)
    nret=[(byaddr[e['function']],e['ret']) for e in n['events'] if e['kind']==1 and e['function'] in byaddr]
    fret=[(hooks[e[3]]['name'],int(e[5][1],16)) for e in f['rows'] if e[2]=='enter' and e[5][0]=='postgres']
    (O/(x['name']+'.bin')).write_bytes(b); dump(x['name']+'.frida.json',f)
    rec=dict(case=x['name'],native=n['count'],native_projected=len(ne),frida=len(fe),ordered_equal=ne==fe,counts_equal=a==z,only_native=[[k[0],k[1],v] for k,v in sorted((a-z).items())],only_frida=[[k[0],k[1],v] for k,v in sorted((z-a).items())],native_entries=len(nret),frida_kernel_entries=len(fret),return_pairs_equal=nret==fret,common_return_pairs=sum((collections.Counter(nret)&collections.Counter(fret)).values()),native_sha256=sha(b),client_query_ns=dt)
    if ne!=fe:
        rec['diff_opcodes']=[list(i) for i in difflib.SequenceMatcher(a=ne,b=fe,autojunk=False).get_opcodes() if i[0]!='equal'][:40]
    print(rec,flush=True);return rec

def main():
    dump('hooks.json',hooks); rng=random.Random(8); matched_results=[]; timings=[]
    with Connection() as c:
        c.execute("SET statement_timeout='5s'")
        start(c); empty=decode(stop(c)); assert empty['count']==0; dump('empty.json',empty)
        session=frida.attach(c.pid); script=None
        try:
            script=session.create_script((TG7/'capture.js').read_text()); script.load(); api=script.exports_sync
            info=api.setup(hooks); dump('attach.json',info); assert not info['failed'] and len(info['installed'])==len(hooks)
            for x in cases: matched_results.append(matched(c,x,api))
            api.cleanup()
        finally:
            if script is not None: script.unload()
            session.detach()
        dump('comparison.json',matched_results)
        for x in cases:
            settings(c,x)
            for repeat in range(31):
                order=['inactive','sequence','timestamp'];rng.shuffle(order)
                for mode in order:
                    if x['rollback']: c.execute('BEGIN')
                    try:
                        t=time.monotonic_ns(); b=None
                        if mode!='inactive': start(c,mode=int(mode=='timestamp'))
                        dt=query(c,x)
                        if mode!='inactive': b=stop(c)
                        cycle=time.monotonic_ns()-t
                        n=decode(b) if b else None
                        if n: assert n['lost']==0 and n['clock_errors']==0
                        if repeat: timings.append(dict(case=x['name'],repeat=repeat,mode=mode,query_ns=dt,cycle_ns=cycle,events=n['count'] if n else 0,bytes=len(b) if b else 0))
                    finally:
                        if x['rollback']: c.execute('ROLLBACK')
        start(c,cap=5); query(c,cases[9]); b=stop(c); n=decode(b); assert n['count']==5 and n['lost']>0; (O/'overflow.bin').write_bytes(b); dump('overflow.json',n)
        start(c)
        try: c.execute('SELECT sum(10/(x-2)) FROM generate_series(1,3) AS t(x)'); raise AssertionError('expected division by zero')
        except PGError as e: assert e.sqlstate=='22012'
        b=stop(c); (O/'error.bin').write_bytes(b); n=decode(b); dump('error.json',n)
        assert c.execute('SELECT amount FROM tg007.t WHERE id=5').scalar()=='-5'
        start(c); query(c,cases[9]); n=decode(stop(c)); assert n['lost']==0 and n['count']>5
        assert c.execute('SELECT count(*) FROM tg007.t').scalar()=='64'
    with (O/'timings.csv').open('w') as f:
        w=csv.DictWriter(f,fieldnames=timings[0]);w.writeheader();w.writerows(timings)
    groups=collections.defaultdict(list)
    for t in timings:groups[t['case'],t['mode']].append(t)
    summary=[]
    for (name,mode),g in groups.items():
        summary.append(dict(case=name,mode=mode,query_us=statistics.median(x['query_ns'] for x in g)/1000,p95_us=statistics.quantiles([x['query_ns'] for x in g],n=20,method='inclusive')[-1]/1000,cycle_us=statistics.median(x['cycle_ns'] for x in g)/1000,events=statistics.median(x['events'] for x in g),bytes=statistics.median(x['bytes'] for x in g)))
    dump('timing-summary.json',summary); print('timing summary',summary,flush=True)
if __name__=='__main__':main()
