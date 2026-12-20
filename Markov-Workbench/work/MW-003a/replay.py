"""Fresh client runs with no dependency on archived classes or reports."""
import argparse
from contextlib import redirect_stdout, redirect_stderr
import json
from pathlib import Path
import subprocess
import sys
import threading
from research import api, CASES, HERE
from memory import SETS
from serve import server


def replay(out,browser):
    def save(name,data):
        (out/name).write_text(json.dumps(data,ensure_ascii=False,indent=2,sort_keys=True)+"\n")

    def run(*cmd,data=None):
        p=subprocess.run(cmd,cwd=HERE,capture_output=True,text=True,input=data)
        if p.stderr:
            print(p.stderr,flush=True)
        if p.returncode:
            print(p.stdout,flush=True)
            p.check_returncode()
        return p.stdout

    py=sys.executable
    print(sys.version)
    run(py,"-B","test_minimal.py")
    requests=[dict(q=q,H=[a,b],U=u) for q in SETS for _,a,b,u in CASES]
    save("requests.json",requests)
    python=[api("project",r) for r in requests]
    save("python.json",python)
    # A CLI batch shares code and the prefix grid but no state between requests.
    cli=json.loads(run(py,"-B","research.py","batch",data=json.dumps(requests)))
    save("cli.json",cli)
    assert cli==json.loads((out/"python.json").read_text())
    for r in (requests[0],requests[-1],dict(q="123",H=["YRIX","YRIXC"],U="RD")):
        result=json.loads(run(py,"-B","research.py","project",data=json.dumps(r)))
        assert result==json.loads(json.dumps(api("project",r)))
    print("PASS Python = CLI",len(cli),flush=True)
    if browser:
        with server(0) as http:
            thread=threading.Thread(target=http.serve_forever,daemon=True)
            thread.start()
            try:
                print(run("node","browser_test.js",f"http://127.0.0.1:{http.server_port}",str(out)))
                assert json.loads((out/"web.json").read_text())==cli
            finally:
                http.shutdown()
                thread.join()
    else:
        print("SKIP browser")
    print("PASS MW-003a")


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
