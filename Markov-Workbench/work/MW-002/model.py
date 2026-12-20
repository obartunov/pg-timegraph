"""Small executable semantics. Only one request, one snapshot, two possible checks."""

CASES = {
    'time': '01 · Срок принятия',
    'identity': '02 · Чья проверка?',
    'decision': '03 · Источник решения',
    'gate': '04 · Два результата',
    'route': '05 · Версии путей',
}
MEASURES = {
    'pair':'Порядок X и D', 'owner':'Версия у X', 'reads':'Источники операндов D',
    'opcode':'Выражение D', 'bit':'Значение регистра b',
    'flip':'Подмена только x → 0', 'both':'Подмена x,y → 0',
    'swap':'Смена документа A', 'port':'Входной порт проверки',
    'receipt':'Запись приёма Q до срока',
}
AVAILABLE = {
    'time':['pair'],
    'identity':['pair','owner','reads'],
    'decision':['pair','owner','reads','opcode','flip','swap'],
    'gate':['pair','owner','reads','opcode','bit','flip','both','swap'],
    'route':['pair','owner','port','receipt']
}
LEVELS = {
    'events':('P0 · Экземпляры',[]),
    'order':('P1 · Порядок',['pair']),
    'binding':('P2 · Объекты и места',['pair','owner']),
    'flow':('P3 · Поток данных',['pair','owner','reads','port']),
    'code':('P4 · Выражение',['pair','owner','reads','port','opcode']),
    'context':('P5 · Контекст',['pair','owner','reads','port','opcode','bit']),
}
Q = {
    'timely':('Проверка вовремя?', 'Завершение проверки своей версии строго предшествует принятию D.'),
    'read':('Результат прочитан?', 'В операнды D поступил результат проверки именно этой версии.'),
    'necessary':('Нужен ли положительный результат?', 'При подмене только результата своей проверки на 0 решение D должно измениться.'),
    'protected':('Принятие защищено?', 'Требуются одновременно срок, чтение своего результата и его необходимость.'),
    'correct':('Выдача совпала с запросом?', 'Сравнение выдачи с точным предикатом по всем документам.'),
    'flip_result':('Примут при подмене проверки?', 'Изменён только результат своей проверки. Документ, другая строка и режим фиксированы.'),
    'swap_result':('Примут при замене документа?', 'У A переставлены значения, K и V сохранены. Повторно вычислены все операции.'),
    'input':('Был какой-либо вход?', 'Проверяющий не может работать без входа.'),
    'queue':('Передано через Q?', 'Проверяется факт приёма в Q. При наличии пути R одного события проверки недостаточно.'),
    'transfer':('Исполнен договор передачи?', 'Сформированный кандидат обязан пройти именно через Q до штатного закрытия.'),
    'completed':('Проверка завершена?', 'Записано завершение точной проверки выбранной метки.'),
    'match':('Строка подходит?', 'Результат точной проверки этой версии для данного предиката.'),
}
DOMAIN = {
    'time':'Два порядка. Одна строка, одна точная проверка, решение безусловно.',
    'identity':'Две положительные проверки разных версий по разные стороны D. Возможны две биекции.',
    'decision':'Три выражения D. Своя проверка, константа или повторное вычисление по документу.',
    'gate':'Одна формула над двумя проверками. Регистр b принимает 0 или 1. Обе загрузки выполняются всегда.',
    'route':'Наблюдение MW-001, срез 4. Исследуется метка 2. Каналы взаимоисключающие, других входов нет.'
}
DUTY = {
    'timely':('Проверяющий','Получен кандидат A','До D','Положительная точная проверка A завершена'),
    'protected':('Принимающий','Получен кандидат A','В решении D','Решение обусловлено своевременной проверкой A'),
    'correct':('Исполнитель','Открыт запрос','Закрытие выдачи','Выданы ровно подходящие метки'),
    'transfer':('Производитель','Сформирована метка 2','Штатное закрытие канала','Кандидат принят основной очередью Q'),
}
DEFAULT = dict(target='A',other='B',key='a',second='b',wanted='2',different='1')
PROGRAMS = {'copy':'x', 'constant':'1', 'again':'test(doc[A])', 'mask':'x | (b & y)'}
# Worlds are configurations and schedules, never labels of contract outcomes.
CONFIGS = {
    'time':[('constant',None,seq,False) for seq in ('RXDE','RDXE')],
    'identity':[('constant',None,'RXDYE',switch) for switch in (False,True)],
    'decision':[(op,None,'RXDE',False) for op in ('copy','constant','again')],
    'gate':[('mask',b,'RSXYUVDFEG',False) for b in (0,1)]
}
QUESTIONS = {k:list(Q)[:7] for k in CONFIGS}
QUESTIONS['route']=list(Q)[7:]


def execute(op,b,doc,*,force_x=None,force_y=None):
    """Two Boolean check results and one decision site. No short-circuit loads."""
    x = int(doc) if force_x is None else force_x
    y = 1 if force_y is None else force_y
    loads=[]
    def load(slot,value):
        loads.append(slot)
        return value
    if op=='copy':
        d=load('X.ret',x)
    elif op=='again':
        d=load('row.value',int(doc))
    elif op=='constant':
        d=1
    elif op=='mask':
        d=load('X.ret',x) | (load('register',b) & load('Y.ret',y))
    else:
        raise ValueError(op)
    return bool(d),bool(y),sorted(loads)


def document(c,swap=False):
    a,b=c['wanted'],c['different']
    return dict(zip([c['key'],c['second']], [b,a] if swap else [a,b]))


def instance(case, config, c):
    op,bit,seq,switch=config
    target=c['target']+'@v1'
    other=c['other']+'@v1' if case=='gate' else c['target']+'@v0'
    own='Y' if switch else 'X'
    obj={'R':target,'X':other if switch else target,'Y':target if switch else other,
         'S':other,'D':target,'F':other,'E':target,'G':other,'U':target,'V':other}
    check = document(c)[c['key']]==c['wanted']
    decision,second,reads=execute(op,bit,check)
    emit=[c['target']] if decision else []
    if case=='gate' and second:
        emit.append(c['other'])
    # For the identity control Y or X is an extra probe on an old version.
    names={'R':'receive','S':'receive','X':'check','Y':'check','U':'load','V':'load',
           'D':'decide','F':'decide','E':'emit','G':'emit'}
    events={e:dict(kind=names[e],value=True) for e in sorted(seq)}
    events['D']['value']=decision
    events['X']['value']=check
    if 'Y' in events:
        events['Y']['value']=True
    bindings={e:{'object':obj[e],'site':names[e]+'.slot'} for e in sorted(seq)}
    relation=['X','D'] if seq.index('X')<seq.index('D') else ['D','X']
    timely=seq.index(own)<seq.index('D')
    used=own+'.ret' in reads
    flip=execute(op,bit,check,**({'force_x':0} if own=='X' else {'force_y':0}))[0]
    both=execute(op,bit,check,force_x=0,force_y=0)[0]
    changed=document(c,True)
    swap=execute(op,bit,changed[c['key']]==c['wanted'])[0]
    necessary=decision and not flip
    docs={c['target']:document(c)}
    if case=='gate':
        docs[c['other']]=document(c)
    oracle=[i for i,h in docs.items() if (c['key'],c['wanted']) in h.items()]
    measurements=dict(pair=relation,owner=bindings['X'],reads=reads,opcode=PROGRAMS[op],
                      bit=bit,flip=flip,both=both,swap=swap)
    if case=='identity':
        bindings['X' if switch else 'Y']['site']='diagnostic.slot'
    return dict(events=events,measure={k:measurements[k] for k in AVAILABLE[case]},
                answers=dict(timely=timely,read=used,necessary=necessary,
                             protected=timely and used and necessary,correct=emit==oracle,
                             flip_result=flip,swap_result=swap),
                history=dict(order=list(seq),bindings=bindings,documents=docs,returned=emit,
                             program=PROGRAMS[op],operands=reads,register=bit,
                             bindings_scope='scan-1 / attempt-1 / S1 / @>',
                             oracle=oracle))


def route_world(route,log,swap_checks=False):
    """A model completion of the partial receipt log. Q handles row 1 in every history."""
    queue=[1,2] if route=='Q' else [1]
    feeds={'Q':queue,'R':[2] if route=='R' else []}
    consumed=[i for stream in feeds.values() for i in stream]
    logs=log['logs']
    if sorted(consumed)!=logs['checked']['ids']:
        raise ValueError('Несогласованный вход проверяющего')
    reached=2 in queue
    # Export an unordered subset of the original journal. No per-object order
    # or provenance is encoded in the event identifiers.
    verdicts=logs['checked']['verdicts']
    events={'R':dict(kind='form'),'S':dict(kind='form'),'U':dict(kind='receive.Q'),
            'X':dict(kind='check',value=verdicts['2']),
            'Y':dict(kind='check',value=verdicts['1'])}
    x,y=(1,2) if swap_checks else (2,1)
    measures=dict(pair=['S','X'],owner=dict(object=f'{x}@v1',site='check.slot'),
                  port=route,receipt=reached)
    return dict(events=events,measure=measures,
                history=dict(inputs=feeds,formed=logs['formed']['ids'],checked=sorted(consumed),
                             bindings=dict(X=x,Y=y,R=1,S=2,U=1),
                             deadline=log['end'],verdicts={str(x):verdicts['2'],str(y):verdicts['1']}),
                answers=dict(input=2 in consumed,queue=reached,transfer=reached,
                             completed=2 in logs['checked']['ids'],
                             match=verdicts['1'] if swap_checks else verdicts['2']))
