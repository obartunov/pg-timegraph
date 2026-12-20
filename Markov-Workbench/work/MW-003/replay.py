"""Reproduce the named cases and compare independent clients."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import threading
from contextlib import redirect_stdout, redirect_stderr

from research import api, CASES, MODES, HERE
from serve import server


def replay(out, browser):
    def save(name,data):
        (out/name).write_text(json.dumps(data,ensure_ascii=False,indent=2,sort_keys=True)+"\n")

    def run(*cmd, raw=None):
        p=subprocess.run(cmd,cwd=HERE,capture_output=True,text=True,input=raw)
        if p.stderr:
            print(p.stderr)
        if p.returncode:
            print(p.stdout)
            p.check_returncode()
        return p.stdout

    py=sys.executable
    print(sys.version)
    print(run(py,"-B","test_mw3.py"))
    requests=[]
    for i,(_,a,b,u,q) in enumerate(CASES):
        for mode in (["M2","M3","M0","M1","P","P+","M4"] if i==0 else MODES):
            requests.append(dict(H=[a,b],U=u,mode=mode,k=2,question=q))
    save("requests.json",requests)
    python=[api("project",r) for r in requests]
    save("python.json",python)
    cli=[json.loads(run(py,"-B","research.py","project",raw=json.dumps(r))) for r in requests]
    save("cli.json",cli)
    assert cli==python
    print("PASS Python = CLI",len(cli))
    for reply in python:
        for f in reply["frames"]:
            for w,j in zip(f["worker"],f["judge"]):
                for field,value in w["answers"].items():
                    assert value=="UNKNOWN" or value==j["answers"][field]
    print("PASS all definite answers")
    if browser:
        with server(0) as http:
            thread=threading.Thread(target=http.serve_forever,daemon=True)
            thread.start()
            try:
                print(run("node","browser_test.js",f"http://127.0.0.1:{http.server_port}",str(out)))
                assert json.loads((out/"web.json").read_text())==python
            finally:
                http.shutdown()
                thread.join()
    else:
        print("SKIP browser")
    print("PASS MW-003")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("out",type=Path)
    parser.add_argument("--browser",action="store_true")
    args=parser.parse_args()
    out=args.out.resolve()
    out.mkdir(exist_ok=False)
    print(out/"replay.log",flush=True)
    with (out/"replay.log").open("w") as log, redirect_stdout(log), redirect_stderr(log):
        replay(out,args.browser)
