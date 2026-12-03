"""Matched two-session lock scenario in the dedicated synthetic lab."""
import json,time,os,pathlib
import frida
from pqlab import Connection
from capture import hooks, dump, SEED
W=pathlib.Path(__file__).parent
sql="UPDATE tg007.lockrow SET balance=balance+10 WHERE id=1 AND balance<100 RETURNING balance"
extra=['heapam_tuple_lock','LockReleaseAll','ProcWakeup','ProcLockWakeup','TransactionIdDidCommit','WaitEventSetWait','WaitLatch','ExecUpdateLockMode']
selected=SEED+json.loads((W/'results/analysis-seed/frontier.json').read_text())+extra
hs,missing=hooks(selected)
class Capture:
 def __init__(self,c,kind):
  self.c=c;self.dir=W/'results'/kind;self.session=frida.attach(c.pid);self.script=None
  try:
   self.script=self.session.create_script((W/'capture.js').read_text());self.script.load();self.api=self.script.exports_sync
   info=self.api.setup(hs)
   dump(self.dir/'hooks.json',{'requested':selected,'hooks':hs,'unresolved':missing})
   dump(self.dir/'attach.json',info)
   assert all(x in info['installed'] for x in [h['id'] for h in hs if h['name'] in ['ProcSleep','XactLockTableWait','EvalPlanQual','CommitTransaction']]),info
  except BaseException:
   self.close();raise
 def start(self):return self.api.start(60000)
 def end(self,name,statement,rows,elapsed):
  t=self.api.stop(); t.update(case=name,backend=self.c.pid,sql=statement,outcome=[list(r) for r in rows],client_wall_ns=elapsed)
  dump(self.dir/(name+'.raw.json'),t);return t
 def close(self):
  if self.script is not None:
   try:self.api.cleanup()
   except Exception:pass
   try:self.script.unload()
   except Exception:pass
  self.session.detach()
 def __enter__(self):return self
 def __exit__(self,*args):self.close()
def sample(c,pid):
 lo=time.monotonic_ns()
 activity=c.execute('SELECT wait_event_type,wait_event,pg_blocking_pids(pid)::text FROM pg_stat_activity WHERE pid=$1::int',(pid,)).rows
 locks=c.execute("SELECT pid,transactionid::text,mode,granted FROM pg_locks WHERE locktype='transactionid' ORDER BY transactionid,pid,mode").rows
 hi=time.monotonic_ns()
 return dict(start_ns=lo,end_ns=hi,activity=activity,locks=locks)
with Connection() as waiter, Connection() as owner, Connection() as admin:
 for c in [waiter,owner,admin]:c.execute("SET statement_timeout='5s'")
 assert admin.execute('SELECT balance FROM tg007.lockrow WHERE id=1').scalar()=='90'
 with Capture(waiter,'lock_waiter') as wc, Capture(owner,'lock_owner') as oc:
  # Plain execution, rollback to exactly the same SQL-visible initial state.
  waiter.execute('BEGIN');wc.start();t0=time.monotonic_ns();r=waiter.execute(sql);t1=time.monotonic_ns();plain=wc.end('plain_lock',sql,r.rows,t1-t0)
  assert r.rows==(('100',),),r.rows
  waiter.execute('ROLLBACK')
  assert admin.execute('SELECT balance FROM tg007.lockrow WHERE id=1').scalar()=='90'
  # Hold an update in another transaction, wait for an independent lock observation,
  # then commit owner. The waiter must recheck the predicate under READ COMMITTED.
  owner.execute('BEGIN');assert owner.execute('UPDATE tg007.lockrow SET balance=100 WHERE id=1 RETURNING balance').scalar()=='100'
  assert waiter.execute('SHOW transaction_isolation').scalar()=='read committed'
  wc.start();t0=time.monotonic_ns();waiter.send(sql)
  samples=[];deadline=time.monotonic()+2
  while time.monotonic()<deadline:
   s=sample(admin,waiter.pid);samples.append(s)
   if s['activity']==(('Lock','transactionid','{'+str(owner.pid)+'}'),):break
   time.sleep(.005)
  else:raise AssertionError(('not waiting',samples))
  time.sleep(.1);samples.append(sample(admin,waiter.pid))
  matching=[]
  for s in samples:
   if s['activity']==(('Lock','transactionid','{'+str(owner.pid)+'}'),):
    own=[l for l in s['locks'] if int(l[0])==owner.pid and l[3]=='t' and l[2]=='ExclusiveLock']
    w=[l for l in s['locks'] if int(l[0])==waiter.pid and l[3]=='f' and l[2]=='ShareLock']
    matching.extend([(s['start_ns'],s['end_ns'],x[1]) for x in own for y in w if x[1]==y[1]])
  assert len(matching)>=2,matching
  oc.start();commit_lo=time.monotonic_ns();owner.execute('COMMIT');commit_hi=time.monotonic_ns();ot=oc.end('owner_commit','COMMIT',(),commit_hi-commit_lo)
  r=waiter.receive();t1=time.monotonic_ns();wt=wc.end('contended_lock',sql,r.rows,t1-t0)
  assert r.rows==(),r.rows
  assert admin.execute('SELECT balance FROM tg007.lockrow WHERE id=1').scalar()=='100'
  dump(W/'results/lock-evidence.json',dict(waiter=waiter.pid,owner=owner.pid,sql=sql,isolation='read committed',samples=samples,matching=matching,commit_window_ns=[commit_lo,commit_hi],waiter_window_ns=[t0,t1],plain_outcome=plain['outcome'],waiter_outcome=wt['outcome'],final_balance='100',note='Samples independently establish specific transactionid and blocker; function spans are instrumented wall durations, not exact scheduler wait. CLOCK_MONOTONIC on same host.'))
  print('waiter',waiter.pid,'owner',owner.pid,'matching samples',len(matching),'xid',matching[0][2],flush=True)
  print('plain events',len(plain['rows']),'contended events',len(wt['rows']),'commit events',len(ot['rows']),flush=True)
 # Restore fixture and verify SQL after detach.
 assert admin.execute('UPDATE tg007.lockrow SET balance=90 WHERE id=1 RETURNING balance').scalar()=='90'
 assert waiter.execute('SELECT balance FROM tg007.lockrow WHERE id=1').scalar()=='90'
 print('lock scenario oracles PASS, SQL after detach PASS, restored fixture',flush=True)
