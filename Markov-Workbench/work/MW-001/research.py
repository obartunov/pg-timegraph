"""Public JSON research interface. No imports from simulation or saved results."""
import json
from collections import Counter
import hashlib
from pathlib import Path

import model as m
from graph import excerpt

HERE = Path(__file__).resolve().parent
VERSION = 'mw-research/2'
RESULT = dict(owner='Исполнитель SELECT',trigger='Запрос открыт',deadline=5,
              success='Множество выданных меток совпало с точным предикатом')
ASSUMPTIONS = [
    'Один запрос, снимок и версия на метку. Без LIMIT, повторов и смены индексного формата.',
    'Полный корректный индекс. Частичное наблюдение его списков разрешено.',
    'Передача только после формирования. Единственный вход проверки через очередь.',
    'Проверка означает точное вычисление предиката и решение, включая отрицательное.',
    'Допустимы пропуски отбора, передачи, проверки и произвольная выдача видимых меток.',
    'Отмена или ошибка до штатного закрытия канала прекращает открытые обязанности.',
    'При открытой выдаче emitted означает текущий префикс. Прогноз окончательных свойств '
    'учитывает все его продолжения без отзыва уже выданных строк.',
    'Полнота журнала заявляется отдельно для каждого участка до выбранной точки. '
    'Доверяем привязке событий и отсутствию потерь на полном участке.']
RULES = dict(
    expected='Все K и V запроса присутствуют в списках метки. Данные не связывают K с V.',
    formed='Факт формирования независим от ожидаемого множества. Приём требует формирования.',
    delivered='Требуется приём очередью. При единственном входе проверка также доказывает приём.',
    required='Каждая принятая метка требует перепроверки. Завершённые тоже входят в набор.',
    checked='Проверена эта версия. Наличие значения без события не удостоверяет проверку.',
    matches='Пары запроса входят в документ, включая соответствие ключа значению.',
    emitted='Выдача учитывается отдельно от решения локального проверяющего.',
    transfer='Сформировано → принято до штатного закрытия канала.',
    recheck='Принято → проверено до закрытия проверок. Отрицательный исход допустим.',
    result='При штатном завершении требуется равенство множеств выдачи и точного SELECT.',
    sound='Выдача ⊆ точный SELECT.', complete='Точный SELECT ⊆ выдача.',
    correct='Одновременно полнота и отсутствие лишних строк.',
    missing='Точный SELECT минус выдача.', extra='Выдача минус точный SELECT.',
    generation='Равенство ожидаемых и сформированных кандидатов.',
    permit='Стратегия 7 требует проверки независимо от логической определимости ответа.',
    row_match='В документе выбранной метки присутствуют все пары запроса.',
    unjustified='Фактически выданы без проверки или при отрицательном исходе.',
    undelivered='Сформированы минус приняты на текущий момент. До срока это не нарушение.',
    unchecked='Приняты минус проверены на текущий момент.',
    lost_at_selection='Подходящие за вычетом сформированных на границе отбора.',
    lost_at_transfer='Подходящие среди сформированных без приёма при штатном закрытии.',
    plan='Фактический план не измеряется.')


def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,
                                     separators=(',',':'),allow_nan=False).encode()).hexdigest()


def version():
    return dict(api=VERSION,rule=m.RULE,graph=excerpt()['digests'],
                engine=digest({n:(HERE/n).read_text() for n in ('model.py','research.py','graph.py')}))


def catalog():
    return dict(questions=m.QUESTIONS,metrics=m.METRICS,points=m.POINTS,stages=m.STAGES,
                per_row=['row_match','permit',*m.CONTRACTS],lifecycle=list(m.CONTRACTS),
                rules=RULES,assumptions=ASSUMPTIONS,graph=excerpt(),version=version())


def grounds(p):
    items = [dict(kind='index', label='Индекс · '+p['index_coverage'],
                  value=p['index']['postings'])]
    for name in m.STAGES:
        log=p['logs'].get(name)
        if log is not None:
            label=m.QUESTIONS[name]+' · '+log['coverage']
            items.append(dict(kind=name,label=label,value=log['ids']))
            if log.get('absent'):
                items.append(dict(kind=name,label='Подтверждено отсутствие',value=log['absent']))
            if log.get('verdicts'):
                items.append(dict(kind=name,label='Решения',value=log['verdicts']))
    for row in p['rows']:
        items.append(dict(kind='document',label=f"Метка {row['id']} · {row['coverage']}",
                          value={k:v for k,v in row.items() if k in ('h','absent')}))
    return items


def analyze(p,question):
    m.fields(question,['name'],['id','metric'])
    name = question['name']
    if name not in m.QUESTIONS:
        raise m.Unsupported('NO_RULE')
    ids,keys,worlds = m.enumerate_worlds(p)
    key = name
    if name in (*m.CONTRACTS,'row_match','permit'):
        i = question['id']
        m.require(type(i) is int and i in ids,'Неизвестная метка')
        key = name,i
    else:
        m.require('id' not in question,'Это вопрос для всех меток')
    if name in m.CONTRACTS:
        metric = question.get('metric','state')
        m.require(metric in m.METRICS,'Неизвестное свойство обязательства')
        key += (metric,)
    else:
        m.require('metric' not in question,'Не ожидается метрика')
    records = [m.facts(w,p['point']) for w in worlds]
    def know(k):
        return m.summary([r[k] for r in records])
    duties = []
    def duty(kind,obj,contract,k):
        duties.append(dict(kind=kind,object=obj,scope=p['scope_id'],**contract,
                           release='Отмена или ошибка до закрытия канала, если ещё открыто',
                           knowledge=know(k),basis=[kind,'scope_id','logs','end','point','index','rows']))
    for kind,contract in m.CONTRACTS.items():
        for i in ids:
            duty(kind,i,contract,(kind,i,'state'))
    duty('result','SELECT',RESULT,'result')
    answer = (dict(status='UNKNOWN',reason='NO_RULE') if name=='plan' else
              m.certify(p,ids,keys,worlds,[r[key] for r in records]))
    return dict(**answer,question=question,version=version(),projection=digest(p),
                world_count=len(worlds),obligations=duties,
                overview={k:know(k) for k in m.QUESTIONS if k in records[0]},
                basis=dict(origin=p['source'],inference='EXHAUSTIVE_DERIVATION',
                           point=m.POINTS[p['point']],scope=p['scope_id'],
                           rule=RULES[name],rules=RULES,observations=p,assumptions=ASSUMPTIONS,
                           readings=grounds(p),counts=[dict(value=a,count=v) for a,v in
                           Counter(r[key] for r in records).items()] if name!='plan' else [],
                           graph=excerpt()))


def _dispatch(op,args):
    if op=='catalog':
        return catalog()
    if op=='open':
        m.enumerate_worlds(args)
        return dict(projection=args,version=version(),id=digest(args))
    if op in ('project','why'):
        m.fields(args,['projection','question'],['rule'])
        if args.get('rule',m.RULE)!=m.RULE:
            return dict(status='UNAVAILABLE',reason='RULE_VERSION')
        return analyze(args['projection'],args['question'])
    if op=='view.save':
        m.fields(args,['history','cursor'])
        history, cursor = args['history'],args['cursor']
        m.require(isinstance(history,list) and type(cursor) is int and 0<=cursor<len(history)<=100,
                  'Недопустимый курсор или длина истории')
        results = [digest(_dispatch('project',r)) for r in history]
        body = dict(version=version(),results=results,**args)
        return dict(view=body,sha256=digest(body))
    if op=='view.open':
        view = args['view']
        m.require(digest(view)==args['sha256'],'Изменён сохранённый вид')
        if view['version']!=version():
            return dict(status='UNAVAILABLE',reason='VERSION_MISMATCH')
        data = {k:view[k] for k in ('history','cursor')}
        m.require(_dispatch('view.save',data)==args,'Изменились результаты')
        return dict(**data,result=_dispatch('project',data['history'][data['cursor']]))
    raise m.Unsupported('NO_RULE')


def api(op,args=None):
    """Same wire types from Python, stdin and HTTP."""
    try:
        return json.loads(json.dumps(_dispatch(op,args),allow_nan=False))
    except m.Unsupported as exc:
        return dict(status='UNKNOWN',reason=str(exc))
    except (ValueError,TypeError,KeyError,AttributeError,IndexError) as exc:
        return dict(status='MALFORMED',reason=str(exc))


if __name__=='__main__':
    import sys
    try:
        op = sys.argv[1]
        args = None if op=='catalog' else json.load(sys.stdin)
        result = api(op,args)
    except (IndexError,ValueError) as exc:
        result = dict(status='MALFORMED',reason=str(exc))
    print(json.dumps(result,ensure_ascii=False,indent=2))
