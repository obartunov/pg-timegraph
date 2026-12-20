"""One event and one restored state in a fresh CLI process."""
from pathlib import Path
import json,sys,tempfile,subprocess
sys.path.insert(0,str(Path(__file__).parent.resolve()))
from verify import fixed,SRC,m,layers,inspect,projection,basic,extras
if not __debug__:raise RuntimeError('No -O')
def wire(x):return json.loads(json.dumps(x))
def cli(q,state,e,tmp):
    raw=json.dumps([q,state,e]).encode()
    return json.loads(subprocess.check_output([sys.executable,'-I','-B','-S',str(SRC/'memory.py')],input=raw,env={},cwd=tmp))
cases=[]
for q in ('123','24','25','123E','1234L'):
    state=m.run(q,'X')
    raw=wire(state)
    before=wire(m.decide(q,state))
    try: after=wire(m.decide(q,raw))
    except (ValueError,TypeError) as err: after=str(err)
    try: copied=wire(m.step(q,raw,'C'))
    except (ValueError,TypeError) as err:copied=str(err)
    if fixed:
        assert before==after and copied==wire(m.run(q,'XC'))
    cases.append(dict(q=q,native=before,raw_json_decoded=after,raw_copy=copied))
test='XYICYRVFXTNGD'
steps=0
with tempfile.TemporaryDirectory() as tmp:
    for q in basic+extras:
        state=wire(m.start(q))
        for n,e in enumerate(test):
            state=cli(q,state,e,tmp)
            if fixed:
                restored=wire(m.run(q,test[:n]))
                if e=='D':assert state==wire(m.decide(q,restored))
                else: assert state==wire(m.step(q,restored,e))
            steps+=1
            if e=='D':
                assert state==wire(projection(q,inspect(test[:n])[1]))
            else:assert state==wire(m.run(q,test[:n+1]))
    for q in ('24','25','123E','1234L'):
        assert cli(q,wire(m.run(q,'X')),'D',tmp)==wire(projection(q,inspect('X')[1]))
        assert cli(q,wire(m.run(q,'X')),'C',tmp)==wire(m.run(q,'XC'))
        steps+=2
print(steps,'CLI checks passed')
print(cases)
layers.save('wire-fixed.json' if fixed else 'wire.json',dict(word=test,steps=steps,cases=cases))
