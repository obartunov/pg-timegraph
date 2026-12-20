"""Public controls for constructing observations. Selectors never enter project()."""
import model as m
from evidence import LOG, CAT, project, knowledge

ROUTES={'s1':'Q','s2':'R','old':'R','new':'R','open':'R'}
FIRST={'time':'timely','identity':'timely','decision':'protected','gate':'necessary','route':'transfer'}
START={'time':'events','identity':'order','decision':'binding','gate':'code','route':'binding'}


def settings(case='time',n=0,level=None,tag=None):
    cols=m.LEVELS[level or START[case]][1]
    return dict(case=case,n=n,knowledge=(tag or 's1') if case=='route' else 'fixed',
                context=dict(m.DEFAULT),columns=[k for k in cols if k in m.AVAILABLE[case]])


def generate(s):
    case=s['case']
    if case=='route':
        tag=s['knowledge']
        path=ROUTES[tag] if s['n']==0 else 'Q'
        if path not in CAT[tag]['actual']:
            raise ValueError('Недопустимый физический маршрут')
        w=m.route_world(path,LOG)
    else:
        w=m.instance(case,m.CONFIGS[case][s['n']],s['context'])
    return w


def reveal(s):
    w=generate(s)
    return dict(snapshot=w['history'],facts=w['measure'],scope=s['case'])


def observe(s):
    w=generate(s)
    return dict(case=s['case'],knowledge=s['knowledge'],context=s['context'],
                projection=project(w,s['columns']))


def menu():
    return dict(initial={k:settings(k) for k in m.CASES},first=FIRST,
                variants={k:[f'История {i+1}' for i in range(len(rows))]
                          for k,rows in m.CONFIGS.items()} |
                         {'route':['Основной опыт','Контроль с приёмом Q']},
                revision='route',comparisons={'s1':'s2','old':'new','open':'new'})
