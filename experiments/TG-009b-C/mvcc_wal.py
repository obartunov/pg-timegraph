"""TG-009b/C1: isolated synthetic SQL/WAL observations; no native trace claim."""
import json, os, pathlib, re, subprocess
from pqlab import Connection

P = pathlib.Path(os.environ['TG_C_BIN'])
DATA = pathlib.Path(os.environ['TG_C_DATA'])
OUT = pathlib.Path(os.environ['TG_C_OUT'])
OUT.mkdir(exist_ok=True, parents=True)

def one(c, sql, params=()):
    return c.execute(sql, params).scalar()

def read(c):
    r = c.execute('SELECT v,xmin::text,ctid::text,pg_current_snapshot()::text,pg_current_xact_id_if_assigned()::text FROM tg_c_row WHERE id=1')
    assert len(r.rows)==1
    return dict(zip(('v','xmin','ctid','snapshot','reader_xid'), r.rows[0]))

def lsn(x):
    a,b=x.split('/'); return (int(a,16)<<32)+int(b,16)

def trial(isolation, terminal):
    name=isolation.lower().replace(' ','-')+'-'+terminal.lower()
    with Connection() as a, Connection() as b, Connection() as control:
        for c in (a,b,control):
            c.execute('SET statement_timeout=5000')
            c.execute('SET synchronous_commit=on')
        control.execute('TRUNCATE tg_c_row')
        old_xmin=one(control,'INSERT INTO tg_c_row VALUES (1,10) RETURNING xmin::text')
        start=one(control,'SELECT pg_current_wal_insert_lsn()::text')
        a.execute('BEGIN')
        new=a.execute('UPDATE tg_c_row SET v=20 WHERE id=1 RETURNING xmin::text,ctid::text,pg_current_xact_id()::text').rows[0]
        assert new[0]!=old_xmin
        b.execute('BEGIN ISOLATION LEVEL '+isolation)
        before=read(b)
        a.execute(terminal)
        after=read(b)
        fresh=read(control)
        b.execute('COMMIT')
        status=one(control,'SELECT pg_xact_status($1::xid8)',(new[2],))
        terminal_insert=one(control,'SELECT pg_current_wal_insert_lsn()::text')
        terminal_flush=one(control,'SELECT pg_current_wal_flush_lsn()::text')
        # Abort need not synchronously flush WAL. Explicitly make the recorded range readable.
        control.execute('CHECKPOINT')
        end=terminal_insert
        checkpoint_flush=one(control,'SELECT pg_current_wal_flush_lsn()::text')
        assert lsn(checkpoint_flush)>=lsn(end)
        if terminal=='COMMIT': assert lsn(terminal_flush)>=lsn(end)
        expected_after='20' if isolation=='READ COMMITTED' and terminal=='COMMIT' else '10'
        assert before['v']=='10' and before['xmin']==old_xmin
        assert after['v']==expected_after and after['xmin']==(new[0] if expected_after=='20' else old_xmin)
        assert fresh['v']==('20' if terminal=='COMMIT' else '10')
        assert fresh['xmin']==(new[0] if terminal=='COMMIT' else old_xmin)
        assert status==('committed' if terminal=='COMMIT' else 'aborted')
        assert before['reader_xid'] is None and after['reader_xid'] is None
        if isolation=='REPEATABLE READ': assert before['snapshot']==after['snapshot']
        # A read-only RR transaction holds its snapshot; equal text is not a general snapshot identity.
        assert lsn(end)>lsn(start)
        p=subprocess.run([str(P/'pg_waldump'),'-p',str(DATA/'pg_wal'),'-s',start,'-e',end,'-x',new[0]],capture_output=True,text=True,check=True)
        (OUT/(name+'.wal.txt')).write_text(p.stdout)
        (OUT/(name+'.wal.stderr.txt')).write_text(p.stderr)
        assert re.search(r'rmgr:\s+Heap\s+.*desc:\s+(?:HOT_)?UPDATE\b',p.stdout)
        outcome='COMMIT' if terminal=='COMMIT' else 'ABORT'
        assert re.search(r'rmgr:\s+Transaction\s+.*desc:\s+'+outcome+r'\b',p.stdout)
        assert not re.search(r'rmgr:\s+Transaction\s+.*desc:\s+'+('ABORT' if outcome=='COMMIT' else 'COMMIT')+r'\b',p.stdout)
        return dict(case=name,isolation=isolation,terminal=terminal,writer_pid=a.pid,reader_pid=b.pid,writer_xid=new[2],old_xmin=old_xmin,new_xmin=new[0],new_ctid=new[1],before=before,after=after,fresh=fresh,status=status,wal_start=start,wal_insert_at_terminal=terminal_insert,wal_flush_at_terminal=terminal_flush,wal_flush_after_checkpoint=checkpoint_flush,sql_oracle='PASS',wal_record_oracle='PASS')

if __name__ == "__main__":
    with Connection() as c:
        c.execute('DROP TABLE IF EXISTS tg_c_row')
        c.execute('CREATE TABLE tg_c_row(id int PRIMARY KEY,v int NOT NULL)')
        settings={x:one(c,'SHOW '+x) for x in ('server_version','debug_assertions','fsync','synchronous_commit','wal_level','full_page_writes','autovacuum','max_parallel_workers_per_gather')}
        version=one(c,'SELECT version()')
    trials=[trial(i,t) for i in ('READ COMMITTED','REPEATABLE READ') for t in ('COMMIT','ROLLBACK')]
    # Deliberately coarse projection: only read command and transaction terminal kind.
    # It ignores isolation, snapshot and tuple identity/results; it is not a native trace.
    coarse=lambda r: ('UPDATE','READ',r['terminal'],'READ','READ')
    for terminal in ('COMMIT','ROLLBACK'):
        x,y=[r for r in trials if r['terminal']==terminal]
        assert coarse(x)==coarse(y)
        if terminal=='COMMIT': assert x['after']['v']!=y['after']['v']
        else: assert x['after']['v']==y['after']['v']
    result=dict(version=version,settings=settings,trials=trials,projection='UPDATE,READ,terminal,READ,READ; ignores values, isolation, snapshots and identities; not a measured native graph',commit_collision=True,rollback_negative_control=True)
    (OUT/'mvcc-wal.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))
