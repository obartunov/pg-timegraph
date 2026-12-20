"""Run from work/MW-003 with python3 -B < /path/to/verify_views.py."""
from audit import words
from oracle import inspect, project
from research import api
from pathlib import Path
import json,sys
d=Path(sys.argv[1])
for name,h1,h2,u,q in [
        ("window","XCXN","YNXN","RD","allowed"),
        ("erased","CN","YCN","YRD","origin")]:
    req=dict(H=[h1,h2],U=u,k=2,question=q,mode="M1")
    view=api("view.save",dict(request=req,cursor=0))
    data=json.dumps(view,indent=2,sort_keys=True)
    (d/(name+".json")).write_text(data)
    result=api("view.open",json.loads(data))
    assert result["witness"]
    s=project(h1,"M1")
    group=[h for h in words(4) if project(h,"M1")==s]
    def values(t):
        return sorted(set(json.dumps(inspect(h+t)["answers"][q]) for h in group))
    assert len(values("D"))==1 and len(values(u))>1
    print(name,q,len(group),"equivalent prefixes",s)
    print("D",values("D"),u,values(u))
    print("witness",h1,h2,result["shortest"])
