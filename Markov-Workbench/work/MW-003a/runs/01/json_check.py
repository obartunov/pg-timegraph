import json
import memory as m
for q in ("24","25","123E","1234L"):
    s=m.run(q,"X")
    restored=json.loads(json.dumps(s))
    print(q,m.decide(q,s),m.decide(q,restored))
    try:
        print("C",m.step(q,restored,"C")==m.run(q,"XC"))
    except TypeError as e:
        print(e)
