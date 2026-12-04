import csv, json, os, random, time, pathlib
from pqlab import Connection
out=pathlib.Path(os.environ['TG009B_OUT']); module=os.environ['TG009B_MODULE']; rng=random.Random(909)
cs={}; rows=[]; counts={}
try:
 for m in range(3):
  for j in range(2):
   c=Connection(); c.execute(f'SET tg009b.mode={m}'); c.execute(f"LOAD '{module}'"); cs[m,j]=c; counts[c.pid]=0
   for _ in range(10):
    assert c.execute('SELECT sum(i) FROM generate_series(1,4096) i').scalar()=='8390656'; counts[c.pid]+=1
 for i in range(150):
  modes=list(cs); rng.shuffle(modes)
  for m,j in modes:
   c=cs[m,j]; t=time.perf_counter_ns(); v=c.execute('SELECT sum(i) FROM generate_series(1,4096) i').scalar(); dt=time.perf_counter_ns()-t
   assert v=='8390656'; counts[c.pid]+=1; rows.append((i,m,j,c.pid,dt,v))
finally:
 for c in cs.values(): c.close()
with (out/'bench.csv').open('w') as f:
 w=csv.writer(f); w.writerow(['round','mode','session','pid','wall_ns','sum']); w.writerows(rows)
(out/'bench-pids.json').write_text(json.dumps([dict(mode=m,session=j,pid=c_pid,count=counts[c_pid]) for (m,j),c_pid in zip(cs,[next(r[3] for r in rows if r[1:3]==(m,j)) for m,j in cs])],indent=2)+'\n')
