"""Finite model. Only the projection in the request can constrain the worlds."""
from dataclasses import dataclass
from itertools import product, combinations

RULE = 'mw-finite/2'
FIXED = dict(nulls=False, unique_keys=True, complete_index=True,
             one_version_per_label=True, exact_bitmap=True, pending=False,
             concurrency=False, fuzzy_limit=0)
STAGES = {'formed': 1, 'delivered': 2, 'checked': 4, 'emitted': 5}
POINTS = ['До отбора', 'Сформированы', 'Передача', 'Канал закрыт',
          'Проверки завершены', 'Выдача завершена']
QUESTIONS = {
    'expected': 'Ожидаемые кандидаты', 'formed': 'Сформированы',
    'delivered': 'Доставлены', 'required': 'Назначена перепроверка',
    'checked': 'Перепроверены', 'matches': 'Истинный SELECT',
    'row_match': 'Строка подходит?', 'permit': 'Можно выдать без проверки?',
    'emitted': 'Фактическая выдача', 'sound': 'Все выданные подходят?',
    'complete': 'Все подходящие выданы?', 'correct': 'Ответ точен и полон?',
    'missing': 'Потерянные подходящие строки', 'extra': 'Лишние строки',
    'generation': 'Отбор соответствует индексу?',
    'unjustified': 'Выданы без успешной проверки', 'undelivered': 'Сформированы без доставки',
    'unchecked': 'Доставлены без проверки', 'lost_at_selection': 'Подходят, но не отобраны',
    'lost_at_transfer': 'Подходят и пропущены при передаче',
    'result': 'Обязанность точного ответа', 'transfer': 'Обязанность передачи',
    'recheck': 'Обязанность проверки', 'plan': 'Фактический план PostgreSQL'}
METRICS = dict(state='Состояние', arose='Возникло?', satisfied='Исполнено?',
               violated='Нарушено?', ceased='Прекратилось?', open='Открыто?')
CONTRACTS = {
    'transfer': dict(owner='Производитель кандидатов', trigger='Метка сформирована',
                     success='Метка принята очередью перепроверки', deadline=3),
    'recheck': dict(owner='Потребитель', trigger='Метка доставлена, стратегия 7',
                    success='Точный предикат вычислен и решение принято, включая false', deadline=4)}
LIMIT = 1500


class Unsupported(Exception):
    pass


def require(ok, message):
    if not ok:
        raise ValueError(message)


def unique(items, kind):
    if kind is int and type(items) is list:
        require(all(type(i) is int and abs(i)<=2**53-1 for i in items),
                'Метки должны быть целыми в диапазоне ±(2^53−1)')
    require(type(items) is list and all(type(i) is kind for i in items)
            and len(set(items)) == len(items), f'Некорректный список {items!r}')


def fields(obj, required, optional=()):
    require(type(obj) is dict and set(required) <= obj.keys() <= set(required) | set(optional),
            f'Ожидаются поля {required}, дополнительные {optional}')


def validate(p):
    fields(p, ['scope_id', 'source', 'point', 'index', 'index_coverage', 'rows', 'logs', 'end'],['streaming'])
    require(isinstance(p['scope_id'], str) and p['scope_id'].strip(), 'Нет идентификатора среза')
    require(p['source'] in ('simulation', 'hypothesis', 'observation'), 'Неизвестное происхождение')
    t = p['point']
    require(type(t) is int and 0 <= t <= 5, 'Неизвестная точка')
    end = p['end']
    require(type(p.get('streaming',False)) is bool and
            (not p.get('streaming') or (t==4 and end=='normal')),
            'Префикс выдачи возможен после проверок при штатном закрытии канала')
    require(end in (['pending'] if t < 3 else ['normal', 'cancel', 'error', 'unknown']),
            'Несовместимый момент завершения')
    idx = p['index']
    fields(idx, ['operator','opclass','representation','scope','query','postings','visible_labels'])
    scope = idx['scope']
    fields(scope, list(FIXED)+['key_domain','value_domain'])
    if (idx['operator'], idx['opclass'], idx['representation']) != (
            'hstore @> hstore','gin_hstore_ops','split-KV') or any(
            type(scope[k]) != type(v) or scope[k] != v for k,v in FIXED.items()):
        raise Unsupported('OUTSIDE_MODEL')
    ids, keys, values = idx['visible_labels'], scope['key_domain'], scope['value_domain']
    unique(ids, int)
    unique(keys, str)
    unique(values, str)
    if len(ids)>2 or len(keys)>3 or len(values)>2:
        raise Unsupported('ENUMERATION_LIMIT')
    require(ids and keys and values, 'Пустая область')
    def document(h):
        require(type(h) is dict and set(h)<=set(keys) and all(v in values for v in h.values()),
                f'Вне домена {h!r}')
    document(idx['query'])
    require(p['index_coverage'] in ('full','partial'), 'Нужна область полноты индекса')
    tokens = {'K'+k for k in keys} | {'V'+v for v in values}
    require(type(idx['postings']) is dict and idx['postings'].keys()<=tokens, 'Неизвестный признак')
    for tok, labels in idx['postings'].items():
        unique(labels,int)
        require(labels and set(labels)<=set(ids), f'Недопустимый список {tok}')
    require(isinstance(p['rows'],list), 'Ожидается список наблюдений')
    for row in p['rows']:
        fields(row,['id','coverage','h'],['absent'])
        unique(row.get('absent',[]),str)
        require(set(row.get('absent',[]))<=set(keys),'Ключ вне домена')
        require(type(row['id']) is int and row['id'] in ids and row['coverage'] in ('full','partial'),
                'Ожидаются метка и полнота документа')
        document(row['h'])
    fields(p['logs'],[],STAGES)
    for name,log in p['logs'].items():
        require(STAGES[name]<=t or (name=='emitted' and p.get('streaming')), f'События будущего участка {name}')
        fields(log,['coverage','ids'],['absent','verdicts'] if name=='checked' else ['absent'])
        unique(log['ids'],int)
        unique(log.get('absent',[]),int)
        require(set(log.get('absent',[]))<=set(ids)-set(log['ids']), f'Противоречие для {name}')
        require(log['coverage'] in ('full','partial') and set(log['ids'])<=set(ids),
                f'Ошибка покрытия {name}')
        outcomes = log.get('verdicts',{})
        require(type(outcomes) is dict and set(outcomes)<=set(map(str,log['ids']))
                and all(type(v) is bool for v in outcomes.values()), 'Нет проверки для исхода')
    return sorted(ids), sorted(keys), values


def tokens(h):
    return {'K'+k for k in h} | {'V'+v for v in h.values()}


def fate(trigger, done, end, t, deadline):
    if not trigger:
        return 'NOT_TRIGGERED'
    if done:
        return 'SATISFIED'
    if end in ('cancel','error'):
        return 'CEASED'
    return 'VIOLATED' if t>=deadline else 'OPEN'


@dataclass(frozen=True)
class Local:
    doc: dict
    expected: bool
    match: bool
    formed: bool
    delivered: bool
    checked: bool
    emitted: bool
    at_close: bool
    streaming: bool


def variants(p, i, keys, values, end):
    idx, t = p['index'], p['point']
    seen = {k for k, labels in idx['postings'].items() if i in labels}
    rows = [r for r in p['rows'] if r['id']==i]
    options = []
    for assignment in product([None]+values,repeat=len(keys)):
        h = {k:v for k,v in zip(keys,assignment) if v is not None}
        if any(set(r.get('absent',[])) & h.keys() or not r['h'].items() <= h.items() or
               (r['coverage']=='full' and r['h']!=h) for r in rows):
            continue
        if seen <= tokens(h) and (p['index_coverage']=='partial' or seen==tokens(h)):
            options.append(h)
    require(options, f'Метка {i}, списки {sorted(seen)}, покрытие {p["index_coverage"]}, '
            f'документы {rows} не имеют общего продолжения')
    outcomes = p['logs'].get('checked',{}).get('verdicts',{})
    choices = []
    for name, start in STAGES.items():
        log = p['logs'].get(name, {})
        if t < start and not (name=='emitted' and p.get('streaming')):
            choices.append([False])
        elif i in log.get('ids', []):
            choices.append([True])
        else:
            choices.append([False] if log.get('coverage')=='full' or i in log.get('absent',[]) else [False, True])
    for h in options:
        hit = idx['query'].items() <= h.items()
        if str(i) in outcomes and hit!=outcomes[str(i)]:
            continue
        for f,d,c,o in product(*choices):
            # One possible input to the checker. Output faults are independent.
            if (d and not f) or (c and not d) or (end in ('cancel','error') and (c or o)):
                continue
            # A prefix cannot be retracted. Future emissions have no assumed completeness.
            stream = p.get('streaming',False)
            for final in ([False,True] if stream and not o else [o]):
                yield Local(h, tokens(idx['query'])<=tokens(h), hit, f,d,c,o,final,stream)


def enumerate_worlds(p):
    ids, keys, values = validate(p)
    ends = ['normal','cancel','error'] if p['end']=='unknown' else [p['end']]
    worlds = []
    for end in ends:
        alternatives = [list(variants(p,i,keys,values,end)) for i in ids]
        for rows in product(*alternatives):
            worlds.append((end, dict(zip(ids,rows))))
            if len(worlds)>LIMIT:
                raise Unsupported('ENUMERATION_LIMIT')
    require(worlds, 'Несовместимы документы, исходы, завершение или порядок formed → delivered → checked')
    return ids,keys,worlds


def facts(world, t):
    end, rows = world
    def select(attr):
        return tuple(i for i,row in rows.items() if getattr(row,attr))
    a = {name:select(name) for name in STAGES}
    a.update(matches=select('match'), expected=select('expected'), required=a['delivered'])
    for i,r in rows.items():
        a['row_match',i] = r.match
        a['permit',i] = False
        for name,(cause,done) in dict(transfer=(r.formed,r.delivered),
                                      recheck=(r.delivered,r.checked)).items():
            state = fate(cause,done,end,t,CONTRACTS[name]['deadline'])
            a[name,i,'state'] = state
            a[name,i,'arose'] = cause
            for metric in ('open','satisfied','violated','ceased'):
                a[name,i,metric] = state==metric.upper()
    a['generation'] = a['expected']==a['formed'] if t>=1 else 'NOT_DUE'
    streaming = next(iter(rows.values())).streaming
    final = set(select('at_close'))
    missing = tuple(sorted(set(a['matches'])-final))
    extra = tuple(sorted(final-set(a['matches'])))
    for k,v in dict(missing=missing,extra=extra,complete=not missing,sound=not extra,
                    correct=not missing and not extra).items():
        a[k] = ('NOT_APPLICABLE' if end in ('cancel','error') else
                'NOT_DUE' if t<5 and not streaming else v)
    a['result'] = ('CEASED' if end in ('cancel','error') else 'OPEN' if t<5 else
                   'SATISFIED' if not missing and not extra else 'VIOLATED')
    a['undelivered'] = tuple(i for i in a['formed'] if i not in a['delivered'])
    a['unchecked'] = tuple(i for i in a['delivered'] if i not in a['checked'])
    a['unjustified'] = tuple(i for i in a['emitted'] if i not in a['checked'] or i not in a['matches'])
    a['lost_at_selection'] = tuple(i for i in a['matches'] if i not in a['formed']) if t>=1 else 'NOT_DUE'
    a['lost_at_transfer'] = (tuple(i for i in a['matches'] if i in a['undelivered'])
                             if end=='normal' else 'NOT_DUE' if end=='pending' else 'NOT_APPLICABLE')
    return a


def record(w):
    end, rows = w
    return dict(end=end, continuation=[i for i,r in rows.items() if r.at_close and not r.emitted], rows=[dict(id=i,h=r.doc) for i,r in rows.items()],
                events={k:[i for i,r in rows.items() if getattr(r,k)] for k in STAGES},
                verdicts={str(i):r.match for i,r in rows.items() if r.checked})


def measurements(p, ids, keys, worlds):
    """Atomic readings: value (or absence), reliable presence bit, terminal reason."""
    cols = []
    def add(meta, f):
        values = [f(*w) for w in worlds]
        if len(set(values))>1:
            cols.append((meta,values))
    for k in sorted(keys,key=lambda k:k not in p['index']['query']):
        for i in ids:
            add(dict(kind='cell',id=i,key=k), lambda e,rs:rs[i].doc.get(k))
    for k in STAGES:
        for i in ids:
            add(dict(kind=k,id=i), lambda e,rs:getattr(rs[i],k))
    if p.get('streaming'):
        for i in ids:
            add(dict(kind='at_close',id=i), lambda e,rs:rs[i].at_close)
    add(dict(kind='end'),lambda e,rs:e)
    return cols


def summary(answers):
    vals = sorted(set(answers),key=lambda v:(0,len(v),v) if isinstance(v,tuple) else (1,0,str(v)))
    if len(vals)==1:
        return dict(status='VALID',answer=vals[0])
    return dict(status='UNKNOWN',reason='INSUFFICIENT_OBSERVATION',alternatives=vals)


def certify(p, ids, keys, worlds, answers):
    result = summary(answers)
    result['sufficiency'] = dict(method='exact-partition',worlds=len(worlds),
                                 groups=1, constant=result['status']=='VALID')
    if result['status']=='VALID':
        result['minimality'] = dict(cost=0,sets=[[]],smaller_rejected={})
        return result
    cols = measurements(p,ids,keys,worlds)
    # A conflict in a finer partition also disproves all its subsets.
    conflicts = []
    rejected = {}
    for size in range(len(cols)+1):
        solutions = []
        rejected[size] = 0
        for subset in combinations(range(len(cols)),size):
            mask = sum(1<<j for j in subset)
            if any(not mask & diff for diff in conflicts):
                rejected[size]+=1
                continue
            groups = {}
            for n,a in enumerate(answers):
                signature = tuple(cols[j][1][n] for j in subset)
                m = groups.setdefault(signature,n)
                if answers[m]!=a:
                    if not conflicts:
                        result['witnesses'] = [dict(world=record(worlds[j]),value=answers[j])
                                               for j in (m,n)]
                    diff = sum(1<<j for j,(_,v) in enumerate(cols) if v[m]!=v[n])
                    conflicts.append(diff)
                    rejected[size]+=1
                    break
            else:
                solutions.append(dict(measurements=[cols[j][0] for j in subset],
                                      constant_groups=len(groups)))
        if solutions:
            del rejected[size]
            sets = [s['measurements'] for s in solutions]
            result['sufficiency']['refinements'] = solutions
            result['minimality'] = dict(cost=size,sets=sets,smaller_rejected=rejected,
                                         method='all smaller subsets have a conflicting pair')
            result['next'] = sets[0][0]
            return result
    raise RuntimeError('Incomplete measurement vocabulary')
