#!/usr/bin/env python3
"""Repeated balanced mode comparisons, no production data. End-to-end includes text transport and decode."""
from compare import *
def main():
    timings=[]; rng=random.Random(801); selected=[x for x in cases if x['name'] in ('point','seq_aggregate','group_sort','hash_join','numeric','big_sum')]
    with Connection() as c, Connection(os.environ['TG008_ORIGINAL_DSN']) as orig, Connection() as fc:
        for conn in (c,orig,fc):conn.execute("SET statement_timeout='5s'")
        session=frida.attach(fc.pid); script=None
        try:
            script=session.create_script((TG7/'capture.js').read_text());script.load();api=script.exports_sync;info=api.setup(hooks);assert not info['failed'];dump('bench-frida-attach.json',info)
            for x in selected:
                for conn in (c,orig,fc):settings(conn,x)
                for i in range(35):
                    modes=['original','inactive','sequence','timestamp','frida'];rng.shuffle(modes)
                    for mode in modes:
                        conn={'original':orig,'frida':fc}.get(mode,c)
                        t=time.monotonic_ns()
                        if mode in ('sequence','timestamp'):start(conn,mode=int(mode=='timestamp'))
                        elif mode=='frida':api.start(60000)
                        dt=query(conn,x)
                        nbytes=0;events=0;loss=0
                        if mode in ('sequence','timestamp'):
                            b=stop(conn); n=decode(b);nbytes=len(b);events=n['count'];loss=n['lost']+n['clock_errors']
                        elif mode=='frida':
                            f=api.stop();events=len(f['rows']);loss=f['lost']+f['clock_errors']
                            # Frida JSON size is application serialization, not measured wire bytes.
                            nbytes=len(json.dumps(f,separators=(',',':')).encode())
                        cycle=time.monotonic_ns()-t
                        assert loss==0
                        if i>=5:timings.append(dict(case=x['name'],rep=i,mode=mode,query_ns=dt,cycle_ns=cycle,events=events,payload_bytes=nbytes))
            api.cleanup()
        finally:
            if script is not None:script.unload()
            session.detach()
    with (O/'bench.csv').open('w') as f:w=csv.DictWriter(f,fieldnames=timings[0]);w.writeheader();w.writerows(timings)
    groups=collections.defaultdict(list)
    for t in timings:groups[t['case'],t['mode']].append(t)
    summary=[]
    for (name,mode),g in groups.items():
        summary.append(dict(case=name,mode=mode,query_us=statistics.median(x['query_ns'] for x in g)/1000,p95_query_us=statistics.quantiles([x['query_ns'] for x in g],n=20,method='inclusive')[-1]/1000,cycle_us=statistics.median(x['cycle_ns'] for x in g)/1000,events=statistics.median(x['events'] for x in g),payload_bytes=statistics.median(x['payload_bytes'] for x in g)))
    dump('bench-summary.json',summary)
    for name in [x['name'] for x in selected]: print(name, [(a['mode'],round(a['query_us'],1),round(a['cycle_us'],1),a['events']) for a in summary if a['case']==name],flush=True)
if __name__=='__main__':main()
