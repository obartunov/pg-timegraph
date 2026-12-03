#!/usr/bin/env python3
"""TG-009a: paired export of the same frozen TG-008 trace via libpq text/binary.
Run only on the dedicated synthetic lab; same PostgreSQL build and capture scope.
"""
import ctypes as C, csv, hashlib, json, os, pathlib, random, statistics, struct, time
from pqlab import Connection, bind, P, S, I, PQclear, PQresultStatus, PQntuples, PQnfields, PQgetisnull, PQgetvalue, PQgetlength, PQresultErrorMessage, PGError
from query_cases import CASES, case, out
execparams = bind('PQexecParams', P, P, S, I, P, P, P, P, I)
OUT = pathlib.Path(os.environ['TG009_OUT'])
OUT.mkdir(parents=True, exist_ok=True)

def export(c, binary):
    assert not c.pending
    r = execparams(c._p, b'SELECT tg008_stop()', 0, None, None, None, None, int(binary))
    if not r: raise RuntimeError('PQexecParams failed')
    try:
        if PQresultStatus(r) != 2: raise PGError(PQresultErrorMessage(r).decode())
        assert PQntuples(r)==1 and PQnfields(r)==1 and not PQgetisnull(r,0,0)
        n = PQgetlength(r,0,0)
        b = C.string_at(PQgetvalue(r,0,0),n)
    finally: PQclear(r)
    if not binary:
        assert b.startswith(b'\\x')
        b = bytes.fromhex(b[2:].decode('ascii'))
    return b,n

def verify(b, allow_loss=False):
    magic,n,lost,err,mode,base,origin=struct.unpack_from('<7Q',b)
    assert magic==0x5447303038000001 and len(b)==56+32*n and err==0
    assert allow_loss or not lost
    stack=[]; prev=origin
    for fn,ret,t,k,z in struct.iter_unpack('<QQQII',b[56:]):
        assert z==0 and k in (1,2)
        if mode: assert t>=prev; prev=t
        else: assert t==0
        if k==1: stack.append(fn)
        else: assert stack and stack.pop()==fn
    assert allow_loss or not stack
    return n,lost

def main():
    rng=random.Random(9009); data=[]; controls=[]
    cases=[x for x in CASES if x['name'] in ('point','seq_aggregate','group_sort','hash_join','native_sum_null')]
    cases += [case('numeric','SELECT sum(x::numeric+0.125::numeric) FROM generate_series(1,64) AS t(x)',out(('2088.000',))),case('big_sum','SELECT sum(x::int) FROM generate_series(1,4096) AS t(x)',out((8390656,)))]
    with Connection() as c:
        c.execute("SET statement_timeout='5s'")
        for x in cases:
            for k,v in x['settings'].items(): c.execute(f'SET {k}={v}')
            for i in range(55):
                c.execute('SELECT tg008_start(65536,1)')
                q0=time.monotonic_ns(); actual=c.execute(x['sql']); query_ns=time.monotonic_ns()-q0
                assert [list(t) for t in actual.rows]==x['expected']
                order=[False,True];rng.shuffle(order); pair=[]
                for j,binary in enumerate(order):
                    t=time.monotonic_ns(); b,wire=export(c,binary); export_ns=time.monotonic_ns()-t
                    t=time.monotonic_ns(); n,lost=verify(b); validate_ns=time.monotonic_ns()-t
                    pair.append(b)
                    if i>=5: data.append(dict(case=x['name'],rep=i,mode='binary' if binary else 'text',position=j,query_ns=query_ns,export_ns=export_ns,validate_ns=validate_ns,events=n,value_bytes=wire,payload_bytes=len(b)))
                assert pair[0]==pair[1]
                if i==5:
                    (OUT/(x['name']+'.bin')).write_bytes(pair[0]); controls.append(dict(case=x['name'],events=n,sha256=hashlib.sha256(pair[0]).hexdigest()))
        c.execute('SELECT tg008_start(5,1)'); assert c.execute(cases[-1]['sql']).scalar()=='8390656'
        a,na=export(c,False);b,nb=export(c,True);assert a==b
        n,lost=verify(b,True);assert n==5 and lost>0
        controls.append(dict(case='overflow',events=n,lost=lost,sha256=hashlib.sha256(b).hexdigest()));(OUT/'overflow.bin').write_bytes(b)
        c.execute('SELECT tg008_start(65536,1)'); assert c.execute('SELECT sum(x::int) FROM generate_series(1,3) AS t(x)').scalar()=='6'
        a,_=export(c,False);b,_=export(c,True);assert a==b;verify(b)
    with (OUT/'timings.csv').open('w') as f:
        w=csv.DictWriter(f,fieldnames=data[0]);w.writeheader();w.writerows(data)
    summary=[]
    for x in cases:
        for mode in ('text','binary'):
            g=[r for r in data if r['case']==x['name'] and r['mode']==mode]
            med=lambda k:statistics.median(r[k] for r in g)
            summary.append(dict(case=x['name'],mode=mode,n=len(g),events=med('events'),value_bytes=med('value_bytes'),payload_bytes=med('payload_bytes'),query_us=med('query_ns')/1000,export_us=med('export_ns')/1000,validate_us=med('validate_ns')/1000,p95_export_us=statistics.quantiles([r['export_ns'] for r in g],n=20,method='inclusive')[-1]/1000))
    (OUT/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    (OUT/'controls.json').write_text(json.dumps(controls,indent=2)+'\n')
    print(json.dumps(summary,indent=2))
if __name__=='__main__':main()
