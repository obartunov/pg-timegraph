"""Nested/subtransaction negative scope controls, overlapping backend identity, torn/in-flight crash."""
import json,os,pathlib,subprocess,time
from pqlab import Connection
from read_journal import read
G=pathlib.Path(os.environ['TG009BB_LAB']); O=G/'results'; J=G/'journal'; module=G/'journal.so'
def load(c): c.execute(f"LOAD '{module}'")
def path(pid):
    p,=J.glob(f'{pid}-*.bin'); return p
def wait_open(pid):
    t=time.monotonic()+3
    while time.monotonic()<t:
        try:
            d=read(path(pid).read_bytes())
            if d['open_capture']: return d
        except (ValueError,FileNotFoundError): pass
        time.sleep(.01)
    raise AssertionError('no open marker')
def save(pid,name):
    b=path(pid).read_bytes(); (O/name).write_bytes(b); return read(b)
def frames(d): return [{k:f[k] for k in ('seq','tx','stmt','kind','flags')} for f in d['frames']]
def main():
    with Connection() as c:
        c.execute("CREATE FUNCTION tg007.nested_sum() RETURNS bigint LANGUAGE plpgsql VOLATILE AS $$ DECLARE s bigint; BEGIN SELECT sum(i) INTO s FROM generate_series(1,10) i; RETURN s; END $$")
        load(c); pid=c.pid; assert c.execute('SELECT tg007.nested_sum()').scalar()=='55'; c.execute('BEGIN'); c.execute('SAVEPOINT test'); assert c.execute('SELECT sum(i) FROM generate_series(1,10) i').scalar()=='55'; c.execute('ROLLBACK TO test'); c.execute('COMMIT'); assert c.execute('SELECT sum(i) FROM generate_series(1,10) i').scalar()=='55'
    d=save(pid,'scope-negative.bin'); end=[f for f in d['frames'] if f['kind']==2]; assert len(end)==3 and [f['flags'] for f in end]==[1,2,0]
    with Connection() as a, Connection() as b:
        load(a); load(b); ap,bp=a.pid,b.pid
        sql='SELECT sum(i) FROM generate_series(1,10) i, LATERAL (SELECT pg_sleep(0.25)) t'
        a.send(sql); b.send(sql); da=wait_open(ap); db=wait_open(bp); assert da['ident']!=db['ident'] and da['open_capture'] and db['open_capture']
        assert a.receive().scalar()==b.receive().scalar()=='55'
    da=save(ap,'overlap-a.bin'); db=save(bp,'overlap-b.bin'); assert all(not d['open_capture'] and not d['unclosed_tx'] and sum(f['kind']==2 for f in d['frames'])==1 for d in (da,db))
    with Connection() as c:
        c.execute('CREATE TABLE tg007.crash_b(x int)'); load(c); pid=c.pid; c.execute('INSERT INTO tg007.crash_b VALUES(11)'); c.execute('BEGIN'); c.execute('INSERT INTO tg007.crash_b VALUES(22)'); c.send('SELECT sum(i) FROM generate_series(1,10) i, LATERAL (SELECT pg_sleep(10)) t'); d=wait_open(pid); p=path(pid); before=p.read_bytes()
        ctl=G/'install/bin/pg_ctl'; stop=subprocess.run([str(ctl),'-D',str(G/'data'),'-m','immediate','-w','stop'],check=True,capture_output=True,text=True)
        after=p.read_bytes(); assert before==after; (O/'crash-open.bin').write_bytes(after); crash=read(after); assert crash['open_capture'] and crash['unclosed_tx']
        start=subprocess.run([str(ctl),'-D',str(G/'data'),'-l',str(O/'server.log'),'-o',f"-k {G}/socket -p 55910 -c listen_addresses='' -c autovacuum=off -c jit=off -c max_parallel_workers_per_gather=0 -c shared_buffers=64MB",'-w','start'],check=True,capture_output=True,text=True)
    with Connection() as c: assert c.execute('SELECT sum(x) FROM tg007.crash_b').scalar()=='11'
    result=dict(scope_flags=[f['flags'] for f in end],overlap_processes=[list(d['ident']) for d in (da,db)],overlap_both_open=True,overlap_sql_result=55,crash=dict(bytes=len(after),same_bytes=True,open_capture=crash['open_capture'],unclosed_tx=crash['unclosed_tx'],frames=frames(crash),recovered_sum=11,stop=stop.stdout,start=start.stdout,contract='immediate local cluster stop, OS cache retained, no fsync/power-loss guarantee'))
    (O/'scope-controls.json').write_text(json.dumps(result,indent=2)+'\n'); print(json.dumps(result,indent=2))
if __name__=='__main__': main()
