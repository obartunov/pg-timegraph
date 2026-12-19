"""C2: correlated synthetic SQL, raw heap page, WAL, explicit client ordering.
No native visibility decision or internal snapshot instance is claimed."""
import json, os, pathlib, subprocess, re
from pqlab import Connection
P=pathlib.Path(os.environ['TG_C_BIN']); DATA=pathlib.Path(os.environ['TG_C_DATA']); OUT=pathlib.Path(os.environ['TG_C_OUT'])
OUT.mkdir(parents=True,exist_ok=True)
def capture(iso,terminal,value):
    name=f'{iso.lower().replace(" ","-")}-{terminal.lower()}-{value}'
    events=[]
    with Connection() as w, Connection() as r, Connection() as c:
        sessions={'writer':w,'reader':r,'control':c}
        def q(role,key,sql,params=()):
            x=sessions[role].execute(sql,params)
            events.append(dict(id=key,seq=len(events)+1,session=role,pid=sessions[role].pid,sql=sql,params=params,columns=x.columns,rows=x.rows,command=x.command))
            return x.rows
        for role in sessions: q(role,'setup-'+role,'SET statement_timeout=5000')
        q('control','truncate','TRUNCATE tg_c2_row')
        old=q('control','old','INSERT INTO tg_c2_row VALUES (1,10) RETURNING xmin::text,ctid::text,v::text')[0]
        rel=q('control','relation',"SELECT (pg_control_system()).system_identifier::text, (pg_control_checkpoint()).timeline_id::text, (SELECT oid::text FROM pg_database WHERE datname=current_database()), pg_relation_filenode('tg_c2_row')::text, pg_relation_filepath('tg_c2_row'), 'tg_c2_row'::regclass::oid::text")[0]
        q('control','wal-start','SELECT pg_current_wal_insert_lsn()::text')
        q('writer','writer-begin','BEGIN')
        new=q('writer','update','UPDATE tg_c2_row SET v=$1 WHERE id=1 RETURNING xmin::text,ctid::text,v::text,pg_current_xact_id()::text',(str(value),))[0]
        q('control','page-before',"SELECT lp::text,t_xmin::text,t_xmax::text,t_ctid::text FROM heap_page_items(get_raw_page('tg_c2_row',0)) ORDER BY lp")
        q('control','page-lsn',"SELECT lsn::text FROM page_header(get_raw_page('tg_c2_row',0))")
        q('control','wal-after-update','SELECT pg_current_wal_insert_lsn()::text')
        q('control','status-before','SELECT pg_xact_status($1::xid8)',(new[3],))
        q('reader','reader-begin','BEGIN ISOLATION LEVEL '+iso)
        read='SELECT v::text,xmin::text,ctid::text,pg_current_snapshot()::text,pg_current_xact_id_if_assigned()::text FROM tg_c2_row WHERE id=1'
        q('reader','read-before',read); q('reader','read-repeat',read)
        q('writer','terminal',terminal)
        q('control','status-after','SELECT pg_xact_status($1::xid8)',(new[3],))
        q('control','wal-terminal','SELECT pg_current_wal_insert_lsn()::text,pg_current_wal_flush_lsn()::text')
        q('reader','read-after',read); q('reader','reader-end','COMMIT')
        q('control','read-fresh',read)
        q('control','page-after',"SELECT lp::text,t_xmin::text,t_xmax::text,t_ctid::text FROM heap_page_items(get_raw_page('tg_c2_row',0)) ORDER BY lp")
        q('control','checkpoint','CHECKPOINT')
        q('control','flush-checkpoint','SELECT pg_current_wal_flush_lsn()::text')
    by={e['id']:e for e in events}; start=by['wal-start']['rows'][0][0]; end=by['wal-terminal']['rows'][0][0]
    proc=subprocess.run([str(P/'pg_waldump'),'-p',str(DATA/'pg_wal'),'-s',start,'-e',end,'-x',new[0]],text=True,capture_output=True,check=True)
    (OUT/(name+'.wal.txt')).write_text(proc.stdout); (OUT/(name+'.wal.stderr.txt')).write_text(proc.stderr)
    full=subprocess.run([str(P/'pg_waldump'),'-p',str(DATA/'pg_wal'),'-s',start,'-e',end],text=True,capture_output=True,check=True)
    (OUT/(name+'.wal-full.txt')).write_text(full.stdout)
    rec=dict(wal_full=full.stdout,case=name,isolation=iso,terminal=terminal,value=value,events=events,wal=proc.stdout,ordering='synchronous single client: receive completed SQL response before submitting next command; no internal happens-before claim beyond command boundaries')
    (OUT/(name+'.json')).write_text(json.dumps(rec,indent=2)+'\n')
    return rec
if __name__=='__main__':
    with Connection() as c:
        c.execute('CREATE EXTENSION IF NOT EXISTS pageinspect'); c.execute('DROP TABLE IF EXISTS tg_c2_row'); c.execute('CREATE TABLE tg_c2_row(id int PRIMARY KEY,v int NOT NULL)')
        settings={k:c.execute('SHOW '+k).scalar() for k in ('server_version','debug_assertions','fsync','synchronous_commit','full_page_writes','autovacuum','jit','max_parallel_workers_per_gather')}
    (OUT/'settings.json').write_text(json.dumps(settings,indent=2)+'\n')
    cases=[capture(i,t,v) for i in ('READ COMMITTED','REPEATABLE READ') for t in ('COMMIT','ROLLBACK') for v in (20,10)]
    print('captured',len(cases),'cases',sum(len(r['events']) for r in cases),'SQL command completions')
