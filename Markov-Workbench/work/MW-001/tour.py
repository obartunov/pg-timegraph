"""Generate a navigable investigation from public inputs, without copying answers."""
from pathlib import Path
import json
import sys
from research import api, HERE
from scenarios import controls, observe


def tour():
    history, selectors = [], []
    def add(scene, point, name, i=None, metric=None, value=None, custom=None):
        c = controls(scene,point) if custom is None else None
        if value:
            c['reveal'][1]=value
        selectors.append(c)
        q = dict(name=name)
        if i is not None:
            q.update(id=i,metric=metric or 'state')
        history.append(dict(projection=observe(c) if c else custom,question=q))
    add('first',0,'expected')
    add('first',0,'matches')
    add('first',1,'formed')
    add('first',2,'transfer',2)
    add('first',3,'transfer',2)
    add('first',3,'lost_at_transfer')
    add('first',4,'recheck',1)
    add('first',5,'emitted')
    add('first',5,'complete')
    add('first',5,'complete',value='a')
    add('second',5,'complete')
    add('second',5,'complete',value='a')
    add('shadow',3,'transfer',2)
    add('shadow',4,'transfer',2)
    add('abort',3,'transfer',2,'ceased')
    add('base',4,'recheck',1)
    add('stream',4,'complete')
    add('stream',5,'complete')
    public=json.loads((HERE.parents[1]/'reviews/control-01/projections.json').read_text())
    for i in [9,11]:
        add(None,None,'complete',custom=public[i-1])
    saved = api('view.save',dict(history=history,cursor=0))
    assert api('view.open',saved)['history']==history
    return dict(view=saved,selectors=selectors)


if __name__=='__main__':
    with Path(sys.argv[1]).open('x') as out:
        json.dump(tour(),out,ensure_ascii=False,indent=2)
