"""A saved, inspectable sequence of public queries. No prefilled answers."""
from scenarios import settings,observe,FIRST
from research import api


def build():
    steps=[]
    def add(case,level,n=0,q=None,extra=(),tag=None):
        s=settings(case,n,level,tag)
        s['columns']+=list(extra)
        steps.append((s,dict(slice=observe(s),question=q or FIRST[case])))
    add('time','events')
    add('time','order')
    add('time','order',1)
    add('identity','order')
    add('identity','binding',1)
    add('decision','binding')
    add('decision','flow')
    add('decision','flow',1)
    add('decision','binding',extra=['swap'])
    add('decision','binding',extra=['flip'])
    add('gate','code')
    add('gate','code',extra=['both'])
    add('gate','code',extra=['flip'])
    add('gate','code',1,extra=['flip'])
    add('gate','context',1)
    add('route','binding',tag='s1')
    add('route','binding',tag='s2')
    add('route','flow',tag='s2')
    add('route','binding',tag='old')
    add('route','binding',tag='open')
    add('route','binding',tag='new')
    add('route','binding',extra=['receipt'],tag='new')
    history=[req for _,req in steps]
    saved=api('view.save',dict(history=history,cursor=0))
    assert api('view.open',saved)['history']==history
    return dict(saved=saved,selectors=[s for s,_ in steps])


if __name__=='__main__':
    import json
    print(json.dumps(build(),ensure_ascii=False,indent=2))
