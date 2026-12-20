"""JSON Research API for MW-002. The projector is deliberately separate."""
import json
import sys
from copy import deepcopy
import model as m
from presentation import diagram
from evidence import (CAT, HERE, LOG, STRUCTURE, compatible, digest, knowledge, partition,
                      pgkg, study, support, verdict, worlds)

VERSION=dict(api='mw-research/3',rule='mw-relations/2',knowledge=digest([CAT,STRUCTURE]),
             engine=digest({n:(HERE/n).read_text() for n in ['research.py','model.py','evidence.py','presentation.py']}),
             log=digest(LOG))


def check(ok,why):
    if not ok:
        raise ValueError(why)


def version():
    return dict(**VERSION,graph=pgkg()['sha256'])


def catalog():
    return dict(version=version(),domains=m.DOMAIN,cases=m.CASES,available=m.AVAILABLE,
                levels=m.LEVELS,questions=m.Q,by_case=m.QUESTIONS,measures=m.MEASURES,
                knowledge={k:knowledge(k) for k in CAT},pgkg=pgkg(),defaults=m.DEFAULT)


def resolve(spec):
    check(set(spec)=={'case','knowledge','context','projection'},'Неверные поля среза')
    case,tag,c,p=[spec[key] for key in ('case','knowledge','context','projection')]
    check(case in m.CASES,'Неизвестная область')
    check(set(c)==set(m.DEFAULT) and all(type(v) is str and v for v in c.values()),
          'Требуются непустые текстовые метки и значения')
    check(all(c[x]!=c[y] for x,y in [('target','other'),('key','second'),('wanted','different')]),
          'Различимые метки, ключи и значения обязательны')
    if case=='route':
        check(c==m.DEFAULT,'У архивного входа фиксированная область')
        k=knowledge(tag)
    else:
        check(tag=='fixed','Ожидается фиксированный граф')
        k=dict(version='fixed',coverage='finite',stamp=VERSION['engine'])
    check(isinstance(p,dict) and set(p)=={'events','facts'} and isinstance(p['facts'],dict)
          and set(p['facts'])<=set(m.AVAILABLE[case]),'Неизвестное поле наблюдения')
    # Wire ordering of JSON objects is not evidence.
    p=dict(events=dict(sorted(p['events'].items())) if isinstance(p['events'],dict) else p['events'],
           facts={a:p['facts'][a] for a in m.AVAILABLE[case] if a in p['facts']})
    domain=worlds(case,k,c)
    ws=compatible(domain,p)
    check(ws,'Нет совместимой истории. Проверьте порядок, идентичность, журнал и версию знания.')
    return case,k,c,p,domain,ws


def analyze(req):
    check(set(req)=={'slice','question'},'Требуются slice и question')
    case,k,c,p,domain,ws=resolve(req['slice'])
    q=req['question']
    if q not in m.QUESTIONS[case]:
        return dict(status='UNKNOWN',reason='NO_RULE')
    result=study(case,k,c,p,q,domain,ws)
    overview={name:verdict(ws,name) for name in m.QUESTIONS[case]}
    if k['coverage']=='assumed' and not {'receipt','port'}.intersection(p['facts']):
        for name in ('transfer','queue'):
            overview[name]['conditional']=True
    duties=[]
    for name,(owner,start,due,condition) in m.DUTY.items():
        if name not in overview:
            continue
        r=overview[name]
        state=('UNKNOWN' if r['status']=='UNKNOWN' else 'SATISFIED' if r['answer'] else 'VIOLATED')
        duties.append(dict(question=name,owner=owner,trigger=start,deadline=due,condition=condition,
                           object='2@v1' if case=='route' else c['target']+'@v1',
                           scope='scan-1 / attempt-1 / S1',release='Нет досрочного завершения',
                           before_deadline='OPEN',at_deadline=state,
                           conditional=bool(name=='transfer' and k['coverage']=='assumed'
                                            and not {'receipt','port'}.intersection(p['facts']))))
    if case!='route':
        for d in duties:
            d['trigger']=d['trigger'].replace('кандидат A','кандидат '+c['target'])
            d['condition']=d['condition'].replace(' A ', ' '+c['target']+' ')
            if d['question']=='correct':
                d['object']='SELECT'
    if case=='route':
        scope='Две видимые метки. Обе сформированы и проверены ровно по одному разу. Приём Q частичный. Фаза формирования завершена до проверок.'
    else:
        scope='Один запрос. Набор типизированных событий полон. Порядок, привязки и операнды наблюдаются отдельно.'
    if k['coverage']=='assumed' and result.get('conditional_on'):
        result['without_assumption']=dict(status='UNKNOWN',reason='UNVERIFIED_COVERAGE',
                                           see='open')
    return dict(**result,version=version(),question=q,overview=overview,obligations=duties,
                basis=dict(origin='FINITE_MODEL',domain=m.DOMAIN[case],rule=m.Q[q][1],
                           coverage=scope,context=c,knowledge=k,diagram=diagram(case,p,k),observations=p,projection=digest(p),
                           worlds=len(domain),compatible=len(ws),pgkg=pgkg()))


def matrix(spec):
    case,k,c,p,domain,ws=resolve(spec)
    rows=[]
    for level,(title,cols) in m.LEVELS.items():
        selected=[a for a in cols if a in m.AVAILABLE[case]]
        rows.append(dict(level=level,columns=selected,
                         results={q:partition(domain,selected,q) for q in m.QUESTIONS[case]}))
    return dict(area=case,knowledge=k,version=version(),rows=rows,
                witnesses=[dict(events=w['events'],measure=w['measure'],history=w['history'],
                                answers=w['answers']) for w in domain])


def compare(args):
    spec=args['slice']
    old=spec['knowledge']
    new=args['to']
    check(spec['case']=='route' and CAT[old]['study']==CAT[new]['study'],
          'Нельзя смешивать смену системы с пересмотром знания')
    target=dict(spec,knowledge=new)
    a=resolve(spec)
    b=resolve(target)
    changed=[]
    for field,attr in [('channels.predecessors','paths'),('channels.coverage','coverage')]:
        if a[1][attr]!=b[1][attr]:
            changed.append(field)
    if a[1]['system']!=b[1]['system']:
        change='Повторная проверка в новой сборке. Прежний вывод для S1 сохранён.'
    else:
        change='Тот же запуск. Пересмотр предпосылки о полноте перечня каналов.'
    def compute(x,q):
        return study(*x[:4],q,*x[4:])
    reports={}
    for q in m.QUESTIONS['route']:
        prev=compute(a,q)
        hit=sorted(set(changed)&set(prev['depends']))
        # Re-evaluate the logical claim only when a premise changed. The certificate
        # of the projection itself always uses the new finite domain.
        proof_hit=changed if q in ('queue','transfer') else []
        if hit:
            chosen=compute(b,q)
        else:
            chosen=deepcopy(prev)
            chosen['determinacy']=partition(b[4],list(b[3]['facts']),q)
            if proof_hit:
                chosen['support']=support(b[4],b[3],q)
        current=compute(b,q)
        if chosen!=current:
            raise RuntimeError('Пропущена инвалидация '+q)
        reports[q]=dict(recheck=hit,proof_recheck=proof_hit,old=prev,new=chosen,agrees_with_recompute=True)
    return dict(study=CAT[old]['study'],interpretation=change,before=a[1],after=b[1],delta=changed,
                same_log=digest(a[3])==digest(b[3]),log=digest(a[3]),questions=reports)


def dispatch(op,x):
    if op=='catalog':
        return catalog()
    if op=='open':
        *_,ws=resolve(x)
        return dict(id=digest(x),compatible=len(ws),version=version(),slice=x)
    if op in ('project','why'):
        return analyze(x)
    if op=='matrix':
        return matrix(x)
    if op=='compare':
        return compare(x)
    if op=='view.save':
        history,cursor=x['history'],x['cursor']
        check(isinstance(history,list) and type(cursor) is int and 0<=cursor<len(history)<=80,'Неверный курсор')
        body=dict(version=version(),history=history,cursor=cursor,hashes=[digest(analyze(z)) for z in history])
        return dict(view=body,sha256=digest(body))
    if op=='view.open':
        view=x['view']
        check(digest(view)==x['sha256'],'Повреждение вида')
        if view['version']!=version():
            return dict(status='UNAVAILABLE',reason='VERSION_MISMATCH')
        check(dispatch('view.save',view)==x,'Изменились основания или результат')
        return dict(history=view['history'],cursor=view['cursor'],result=analyze(view['history'][view['cursor']]))
    return dict(status='UNKNOWN',reason='NO_RULE')


def api(op,args=None):
    try:
        return json.loads(json.dumps(dispatch(op,args),allow_nan=False))
    except (TypeError,KeyError,AttributeError,IndexError,ValueError) as e:
        return dict(status='MALFORMED',reason=str(e))


if __name__=='__main__':
    try:
        op=sys.argv[1]
        answer=api(op,None if op=='catalog' else json.load(sys.stdin))
    except (ValueError,IndexError) as e:
        answer=dict(status='MALFORMED',reason=str(e))
    print(json.dumps(answer,indent=2,ensure_ascii=False))
