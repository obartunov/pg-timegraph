import json, os, subprocess, time, select
from pathlib import Path
LAB=Path('/mnt/data/timegraph-002'); BIN=Path('/tmp/pg-dev-kit/install/bin')
base_env=dict(os.environ,PGHOST='/tmp/timegraph-002-run/socket',PGPORT='55483',PGUSER='oai',PGDATABASE='postgres')
argv=[str(BIN/'psql'),'-XqAt','-P','null=NULL','-v','ON_ERROR_STOP=1']
def run(sql,app='tg_controller'):
    return subprocess.check_output(argv+['-c',sql],env=dict(base_env,PGAPPNAME=app),text=True,stderr=subprocess.PIPE).strip()
def ns():return time.monotonic_ns()
def read_line(p,timeout=8):
    if not select.select([p.stdout],[],[],timeout)[0]: raise TimeoutError('psql stdout')
    return p.stdout.readline().strip()
run('CREATE TABLE tg_lock(id int PRIMARY KEY,balance int); INSERT INTO tg_lock VALUES(1,90);')
query='UPDATE tg_lock SET balance=balance+10 WHERE id=1 AND balance<100 RETURNING balance;'
# identical SQL in both scenarios, with explicit holder transaction only in the second.
start=ns(); plain=run("LOAD '%s/pgtracekg.so'; %s"%(LAB,query),'tg_lock_plain');end=ns()
assert plain=='100',plain
assert run('SELECT balance FROM tg_lock')=='100'
run('UPDATE tg_lock SET balance=90 WHERE id=1')
holder=subprocess.Popen(argv,env=dict(base_env,PGAPPNAME='tg_lock_holder'),stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,bufsize=1)
writer=None
try:
    holder.stdin.write("BEGIN; UPDATE tg_lock SET balance=100 WHERE id=1; SELECT pg_backend_pid();\n");holder.stdin.flush()
    holder_pid=int(read_line(holder)); holder_ready=ns()
    writer_start=ns(); writer=subprocess.Popen(argv+['-c',"LOAD '%s/pgtracekg.so'; %s"%(LAB,query)],env=dict(base_env,PGAPPNAME='tg_lock_waiter'),stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    samples=[]; expected=None
    sample_sql="""SELECT json_build_object('pid',a.pid,'state',a.state,'wait_type',a.wait_event_type,'wait_event',a.wait_event,'blockers',pg_blocking_pids(a.pid),'locks',(SELECT json_agg(json_build_object('type',l.locktype,'xid',l.transactionid::text,'relation',l.relation::text,'mode',l.mode,'granted',l.granted)) FROM pg_locks l WHERE l.pid IN (a.pid,%d) AND l.locktype IN ('transactionid','tuple'))) FROM pg_stat_activity a WHERE a.application_name='tg_lock_waiter'"""%holder_pid
    for _ in range(100):
        t0=ns(); out=run(sample_sql); t1=ns()
        if out:
            obs=json.loads(out); samples.append(dict(start_ns=t0,end_ns=t1,observation=obs))
            if holder_pid in obs['blockers'] and obs['wait_type']=='Lock':
                expected=obs; break
        if writer.poll() is not None:raise RuntimeError('writer finished before wait observed')
        time.sleep(.01)
    assert expected is not None,'no blocking witness'
    # Collect three more independent observations, then release.
    for _ in range(3):
        time.sleep(.025); t0=ns(); out=run(sample_sql); t1=ns()
        if out:samples.append(dict(start_ns=t0,end_ns=t1,observation=json.loads(out)))
    release_request=ns(); holder.stdin.write("COMMIT; SELECT 'COMMIT_ACK';\n");holder.stdin.flush()
    assert read_line(holder)=='COMMIT_ACK'; commit_ack=ns()
    out,err=writer.communicate(timeout=8);writer_done=ns();assert writer.returncode==0,err
    assert out.strip()=='',out
    final=run('SELECT balance FROM tg_lock');assert final=='100',final
    result=dict(query=query,uncontended=dict(start_ns=start,end_ns=end,result=plain),contended=dict(holder_pid=holder_pid,holder_ready_ns=holder_ready,writer_start_ns=writer_start,samples=samples,release_request_ns=release_request,commit_ack_ns=commit_ack,writer_done_ns=writer_done,result=out.strip(),final_balance=final),scope='sampled wait, not exact lock wait begin/end; recheck inferred from RC result, no direct EPQ probe')
    (LAB/'evidence/wait.json').write_text(json.dumps(result,indent=2)); print(json.dumps(result,indent=2))
finally:
    if writer is not None and writer.poll() is None: writer.terminate(); writer.communicate(timeout=3)
    if holder.poll() is None:
        holder.stdin.write('ROLLBACK;\n\\q\n'); holder.stdin.flush(); holder.communicate(timeout=3)
