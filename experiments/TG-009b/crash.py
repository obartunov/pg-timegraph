import os, subprocess, pathlib,json,time
from pqlab import Connection
from validate import read
lab=pathlib.Path(os.environ['TG009B_LAB']); pg=lab/'pg-dev-kit/install/bin/pg_ctl'; data=lab/'data'; module=lab/'journal.so'; out=lab/'bench'
with Connection() as c:
 c.execute('CREATE TABLE tg009b_crash(x int)'); c.execute(f"LOAD '{module}'"); pid=c.pid
 c.execute('INSERT INTO tg009b_crash VALUES(11)'); c.execute('BEGIN'); c.execute('INSERT INTO tg009b_crash VALUES(22)')
 p=next((lab/'journal').glob(f'{pid}-*.bin')); before=p.read_bytes(); ident,frames=read(before); assert len(frames)==2 and frames[-1]['terminal']==1 and frames[-1]['count']==6
 r=subprocess.run([str(pg),'-D',str(data),'-m','immediate','-w','stop'],capture_output=True,text=True,check=True)
 after=p.read_bytes(); assert before==after
 (out/'crash-journal.bin').write_bytes(after)
 r2=subprocess.run([str(pg),'-D',str(data),'-l',str(lab/'results/server.log'),'-o',f"-k {lab}/socket -p 55909 -c listen_addresses='' -c autovacuum=off -c jit=off -c max_parallel_workers_per_gather=0",'-w','start'],capture_output=True,text=True,check=True)
with Connection() as c:
 assert c.execute('SELECT sum(x) FROM tg009b_crash').scalar()=='11'
print(json.dumps(dict(pid=pid,frames=frames,bytes_before=len(before),bytes_after=len(after),same_bytes=True,open_transaction_expected_missing=True,recovered_sum=11,stop=r.stdout,start=r2.stdout,contract='process/cluster immediate shutdown, OS cache retained; no power-loss or fsync guarantee'),indent=2))
