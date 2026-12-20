"""Generate the evidence outside the immutable run. Python 3.11+."""
from pathlib import Path
import argparse
import hashlib
import itertools
import json
import subprocess
import sys
import threading
import traceback
from contextlib import redirect_stdout,redirect_stderr
from evidence import HERE, CAT, digest
import model as m
from research import api
from scenarios import settings,observe,menu,reveal
from tour import build


def save(name,data):
    b=(json.dumps(data,ensure_ascii=False,indent=2)+'\n').encode()
    with (out/name).open('xb') as f:
        f.write(b)
    return hashlib.sha256(b).hexdigest()


def run(args,stdin=None):
    r=subprocess.run(args,cwd=HERE,input=stdin,capture_output=True)
    if r.returncode or not stdin:
        print((r.stdout+r.stderr).decode(),flush=True)
    r.check_returncode()
    return r.stdout


def verify_sets(matrices):
    # Independent reference for static measurements: hit every conflicting pair.
    count=0
    for report in matrices.values():
        ws=report['witnesses']
        keys=m.AVAILABLE[report['area']]
        for q in m.QUESTIONS[report['area']]:
            for n in range(len(keys)+1):
                for observed in itertools.combinations(keys,n):
                    for i,w in enumerate(ws):
                        facts={key:w['measure'][key] for key in observed}
                        p=dict(case=report['area'],context=m.DEFAULT,knowledge=report['tag'],
                               projection=dict(events=w['events'],facts=facts))
                        r=api('project',dict(slice=p,question=q))
                        same=[v for v in ws if w['events']==v['events'] and
                              all(v['measure'][k]==a for k,a in facts.items())]
                        differing=[{k for k in keys if a['measure'][k]!=b['measure'][k]}
                                   for a,b in itertools.combinations(same,2) if a['answers'][q]!=b['answers'][q]]
                        for size in range(len(keys)+1):
                            found=[list(s) for s in itertools.combinations(keys,size)
                                   if all(set(s)&pair for pair in differing)]
                            if found:
                                break
                        assert r['refinement']['minimum_sets']==found,(p,q)
                        if differing:
                            assert r['status']=='UNKNOWN' and 'answer' not in r
                            assert all(s['same_projection']==digest(p['projection']) for s in r['witnesses'])
                        else:
                            assert r['status']=='VALID' and r['answer']==w['answers'][q]
                        count+=1
    print('PASS static sets and outcomes',count,'checks including repeated projections')
    return count


def main(browser):
    print(sys.version)
    run(['sha256sum','-c','runs/03/model.sha256'])
    run([sys.executable,'-B','test_mw2.py'])
    tour=build()
    assert tour==json.loads((HERE/'tour.json').read_text())
    save('tour.json',tour)
    save('catalog.json',api('catalog'))
    reqs=tour['saved']['view']['history']
    responses=[api('project',x) for x in reqs]
    seal=save('python.json',responses)
    print('Sealed responses',seal,flush=True)
    cli=[json.loads(run([sys.executable,'-B','research.py','project'],json.dumps(x).encode())) for x in reqs]
    assert cli==responses
    save('cli.json',cli)
    for i,(r,s) in enumerate(zip(responses,tour['selectors']),1):
        print(i,s['case'],s['knowledge'],r['question'],r.get('answer',r.get('alternatives')),
              r['refinement']['minimum_sets'])
    matrices={}
    for case in m.CASES:
        for tag in (CAT if case=='route' else ['fixed']):
            s=settings(case,level='events',tag=tag)
            r=api('matrix',observe(s))
            matrices[case+'-'+tag]=dict(r,tag=tag)
    save('matrix.json',matrices)
    count=verify_sets(matrices)
    # Replication on actual Python branches only after the finite predictions were sealed.
    from interventions import experiments
    trials=experiments()
    save('interventions.json',trials)
    for idx,group in enumerate(trials):
        case='decision' if idx<3 else 'gate'
        w=matrices[case+'-fixed']['witnesses'][idx if idx<3 else idx-3]
        for field,action in [('flip','zero_x'),('both','zero_xy'),('swap','change_A')]:
            if field in w['measure']:
                assert group[action]['accept_A']==w['measure'][field]
        assert group['observe']['accept_A'] and group['observe']['computed']['A']
    print('PASS 20 branch controls (including a common B reference for one-row decisions)')
    save('histories.json',dict(prediction_sha256=seal,histories=[reveal(s) for s in tour['selectors']]))
    # Full observation across two epochs, with and without independent evidence.
    changes=[]
    for tag,to in menu()['comparisons'].items():
        for variant,level in [(0,'binding'),(1,'flow')]:
            s=settings('route',variant,level,tag)
            change=api('compare',dict(slice=observe(s),to=to))
            assert change['same_log']
            assert all(item['agrees_with_recompute'] for item in change['questions'].values())
            changes.append(change)
    save('changes.json',changes)
    print('PASS comparisons',len(changes))
    if browser:
        from serve import server
        with server(0) as http:
            thread=threading.Thread(target=http.serve_forever,daemon=True)
            thread.start()
            try:
                run(['node','browser_test.js',f'http://127.0.0.1:{http.server_port}',str(out)])
                assert responses==json.loads((out/'web.json').read_text())
            finally:
                http.shutdown()
                thread.join()
    else:
        print('SKIP browser, use --browser')
    print('PASS MW-002',len(reqs),'steps,',len(matrices),'matrices,',count,'projection checks')


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Do not use -O')
    parser=argparse.ArgumentParser()
    parser.add_argument('out',type=Path)
    parser.add_argument('--browser',action='store_true')
    args=parser.parse_args()
    out=args.out.resolve()
    out.mkdir(parents=True,exist_ok=False)
    print(out/'replay.log',flush=True)
    try:
        with (out/'replay.log').open('x') as log,redirect_stdout(log),redirect_stderr(log):
            try:
                main(args.browser)
            except Exception:
                traceback.print_exc()
                raise
    finally:
        files=sorted(out.iterdir())
        (out/'SHA256SUMS').write_text(''.join(f'{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n' for p in files))
    print('MW-002 PASS')
