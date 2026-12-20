"""One reproducible offline experiment. Refuses to overwrite an existing run."""
import argparse
from contextlib import redirect_stdout, redirect_stderr
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import traceback

from research import HERE, api, digest
from scenarios import controls, observe, simulate, SCENES
from test_mw import request


def write(folder,name,obj):
    data=(json.dumps(obj,ensure_ascii=False,indent=2,sort_keys=True)+'\n').encode()
    with (folder/name).open('xb') as f:
        f.write(data)
    return sha256(data).hexdigest()


def execute(argv,at=HERE,stdin=None):
    cmd=list(map(str,argv))
    print('$',*cmd,flush=True)
    r=subprocess.run(cmd,cwd=at,input=stdin,capture_output=True)
    if r.stderr:
        print(r.stderr.decode(),flush=True)
    if not stdin or r.returncode:
        print(r.stdout.decode(),flush=True)
    r.check_returncode()
    return r.stdout


def run(folder,browser):
    py=sys.executable
    print(sys.version)
    execute([py,'-I','-B','tools/verify.py'],HERE.parents[1])
    old=HERE.parent/'MW-001a'
    execute(['sha256sum','-c','SHA256SUMS'],old)
    execute([py,'-I','-B','run.py'],old)
    execute([py,'-B','test_mw.py'])
    print('Engine',api('catalog')['version'])
    series=[]
    for scene in SCENES:
        for t in range(6):
            c=controls(scene,t)
            # Do not include scene name, world truth or unobserved values in requests.
            p=observe(c)
            qs=[('complete',),('transfer',2),('recheck',2),('lost_at_transfer',),('result',)]
            if t==5:
                qs.extend([('matches',),('correct',),('sound',),('missing',)])
            series.append((c,[request(p,*q) for q in qs]))
    for scene in ('first','second'):
        for k in ['a','b']:
            c=controls(scene)
            c['reveal'][1]=k
            series.append((c,[request(observe(c),'complete')]))
    for t in [1,2,3,4,5]:
        c=controls('first',t)
        c['coverage']={k:'off' for k in c['coverage']}
        c['show_end']=False
        p=observe(c)
        series.append((c,[request(p,name,2,metric) for name in ('transfer','recheck')
                          for metric in ('state','arose','open','satisfied','violated','ceased')]))
    # Persist requests and predictions BEFORE asking for the full execution records.
    answers=[]
    for c,requests in series:
        group=[]
        for req in requests:
            r=api('project',req)
            assert r['status'] in ('VALID','UNKNOWN') and 'basis' in r
            group.append({k:v for k,v in r.items() if k not in ('basis','version')})
        answers.append(group)
    write(folder,'catalog.json',api('catalog'))
    write(folder,'requests.json',[rs for _,rs in series])
    seal=write(folder,'predictions.json',answers)
    print('Predictions sealed',seal,flush=True)
    histories=[]
    for (c,rs),group in zip(series,answers):
        sim=simulate(c['scene'],c['point'])
        histories.append(dict(settings=c,simulation=sim))
        for a in group:
            for d in a['obligations']:
                state=sim['actual'][d['kind']]
                if isinstance(state,dict):
                    state=state[str(d['object'])]
                kn=d['knowledge']
                assert state in kn.get('alternatives',[kn.get('answer')])
            assert a['projection']==digest(rs[0]['projection'])
    write(folder,'revealed.json',dict(prediction_sha256=seal,histories=histories))
    print('PASS',len(histories),'cuts,',sum(map(len,answers)),'questions, ground truth in each duty projection')
    req=request(observe(controls()),'complete')
    write(folder,'input.json',req)
    python=api('project',req)
    write(folder,'python.json',python)
    cli=json.loads(execute([py,'-B','research.py','project'],stdin=(folder/'input.json').read_bytes()))
    write(folder,'cli.json',cli)
    assert python==cli
    p=observe(controls('base',0))
    p['index'].update(visible_labels=[70,71],query={'z':'blue'},
                      postings={s:[70,71] for s in ('Kz','Kw','Vred','Vblue')})
    p['index']['scope'].update(key_domain=['z','w'],value_domain=['red','blue'])
    p['rows']=[dict(id=i,coverage='partial',h={'z':v}) for i,v in [(70,'red'),(71,'blue')]]
    write(folder,'other.json',p)
    assert api('project',request(p,'matches'))['answer']==[71]
    print('PASS Python = CLI and alternate input')
    if browser:
        from serve import server
        with server(0) as http:
            thread=threading.Thread(target=http.serve_forever,daemon=True)
            thread.start()
            try:
                execute(['node','browser_test.js',f'http://127.0.0.1:{http.server_port}',folder])
            finally:
                http.shutdown()
                thread.join()
    else:
        print('SKIP Chromium (use --browser)')
    print('MW-001 PASS')


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Use Python without -O')
    parser=argparse.ArgumentParser()
    parser.add_argument('out',type=Path)
    parser.add_argument('--browser',action='store_true')
    args=parser.parse_args()
    folder=args.out.resolve()
    folder.mkdir(parents=True,exist_ok=False)
    print(folder/'replay.log',flush=True)
    try:
        with (folder/'replay.log').open('x') as log,redirect_stdout(log),redirect_stderr(log):
            try:
                run(folder,args.browser)
            except Exception:
                traceback.print_exc()
                raise
    finally:
        files=sorted(p for p in folder.iterdir() if p.is_file())
        (folder/'SHA256SUMS').write_text(''.join(f'{sha256(p.read_bytes()).hexdigest()}  {p.name}\n' for p in files))
    print('MW-001 PASS')
