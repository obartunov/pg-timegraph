import json,os,pathlib,frida
from pqlab import Connection
from capture import hooks
P=pathlib.Path(__file__).parent
hs,missing=hooks(['standard_ExecutorStart','standard_ExecutorRun','standard_ExecutorEnd']); assert not missing
with Connection() as c:
 assert c.execute('SELECT 1').scalar()=='1'
 session=frida.attach(c.pid)
 try:
  s=session.create_script((P.parent/'TG-007'/'capture.js').read_text()); s.load(); a=s.exports_sync; info=a.setup(hs); assert not info['failed'] and len(info['installed'])==3
  a.start(100); v=c.execute('SELECT sum(i) FROM generate_series(1,4096) i').scalar(); t=a.stop(); assert v=='8390656'
  a.cleanup(); s.unload()
 finally: session.detach()
 assert c.execute('SELECT 1').scalar()=='1'
 assert [(r[2],r[3]) for r in t['rows']]==[(k,i) for i in range(3) for k in ('enter','exit')]
 assert not t['lost'] and not t['clock_errors']
 print(json.dumps(dict(uid=os.getuid(),version=frida.__version__,backend=c.pid,info=info,hooks=hs,result=v,trace=t),indent=2))
