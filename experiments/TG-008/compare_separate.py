#!/usr/bin/env python3
"""Independent native-only vs same-build Frida-only runs; code offsets, not pointer identity."""
from compare import *
# read raw simultaneous-capture results; native-only reproduces against independently traced Frida-only

def native_projection(n):
    ordered=[(e['kind'],byaddr[e['function']]) for e in n['events'] if e['function'] in byaddr]
    ret=[(byaddr[e['function']],e['ret']) for e in n['events'] if e['kind']==1 and e['function'] in byaddr]
    return ordered,ret

def frida_projection(f):
    ordered=[(1 if e[2]=='enter' else 2,hooks[e[3]]['name']) for e in f['rows']]
    ret=[(hooks[e[3]]['name'],int(e[5][1],16)) for e in f['rows'] if e[2]=='enter' and e[5][0]=='postgres']
    return ordered,ret

def main():
    natives={}; fridas={}; results=[]
    with Connection() as c:
        c.execute("SET statement_timeout='5s'")
        for x in cases:
            settings(c,x)
            if x['rollback']: c.execute('BEGIN')
            try:
                start(c); dt=query(c,x); b=stop(c)
            finally:
                if x['rollback']: c.execute('ROLLBACK')
            n=decode(b); assert not n['lost'] and not n['clock_errors']; natives[x['name']]=n
            (O/(x['name']+'.native-only.bin')).write_bytes(b)
    with Connection() as c:
        c.execute("SET statement_timeout='5s'")
        session=frida.attach(c.pid); script=None
        try:
            script=session.create_script((TG7/'capture.js').read_text());script.load();api=script.exports_sync
            info=api.setup(hooks);dump('attach-separate.json',info);assert not info['failed']
            for x in cases:
                settings(c,x)
                if x['rollback']:c.execute('BEGIN')
                try:
                    api.start(60000);dt=query(c,x);f=api.stop()
                finally:
                    if x['rollback']:c.execute('ROLLBACK')
                assert not f['lost'] and not f['clock_errors'];fridas[x['name']]=f;dump(x['name']+'.frida-only.json',f)
            api.cleanup()
        finally:
            if script is not None:script.unload()
            session.detach()
    for x in cases:
        k=x['name'];n=natives[k];f=fridas[k];a,b=native_projection(n);p,q=frida_projection(f)
        same=a==p; pairs=b==q; common=sum((collections.Counter(b)&collections.Counter(q)).values())
        rec=dict(case=k,native_events=n['count'],selected_events=len(a),frida_events=len(p),ordered_equal=same,return_pairs_equal=pairs,native_entries=len(b),frida_kernel_entries=len(q),common_return_pairs=common)
        if not pairs:
            rec['native_only']=[[fn,hex(ret),v] for (fn,ret),v in (collections.Counter(b)-collections.Counter(q)).items()]
            rec['frida_only']=[[fn,hex(ret),v] for (fn,ret),v in (collections.Counter(q)-collections.Counter(b)).items()]
        results.append(rec);print(rec,flush=True)
    dump('comparison-separate.json',results)
if __name__=='__main__':main()
