"""Simulated histories, deliberately outside the research engine."""
import json
from pathlib import Path
from copy import deepcopy
from model import STAGES, CONTRACTS, fields, require, tokens

FIXTURES = Path(__file__).resolve().parent.parent/'fixtures'
INDEX = json.loads((FIXTURES/'index.json').read_text())
X,Y = [r['h'] for r in json.loads((FIXTURES/'world-a.json').read_text())['rows']]
SCENES = {
    'first': ('Опыт I · передан один', [Y,X], [1], 'normal'),
    'second': ('Опыт II · передан один', [Y,Y], [1], 'normal'),
    'shadow': ('Контроль · пропуск записи', [Y,X], [1,2], 'normal'),
    'base': ('Мир A · штатный', [X,Y], [1,2], 'normal'),
    'swap': ('Мир B · штатный', [Y,X], [1,2], 'normal'),
    'stream': ('Префикс · выдача продолжается', [Y,Y], [1,2], 'normal'),
    'abort': ('Отмена до закрытия', [Y,X], [1], 'cancel')}
SOURCES = {'formed':'Формирование','delivered':'Приём','checked':'Проверки','emitted':'Выдача'}
REVEALS = {'none':'Скрыты','a':'Только a','b':'Только b','all':'Полный документ'}


def menu():
    return dict(stream_scene='stream',stream_point=4,masked='shadow',masked_log='delivered',default_question='complete',omit_label='Скрыть запись приёма № 2',scenes={k:v[0] for k,v in SCENES.items()},logs=SOURCES,reveals=REVEALS,
                rows=INDEX['visible_labels'],modes={'full':'Полный','partial':'Частичный','off':'Скрыт'},
                initial=controls())


def controls(scene='first',point=5):
    return dict(scene=scene,point=point,coverage={s:'full' for s in STAGES},
                reveal=['none','none'],show_end=True,verdicts=True,
                omit_receipt=(scene=='shadow'))


def simulate(scene,t):
    _,docs,delivery,end = SCENES[scene]
    ids = INDEX['visible_labels']
    rows = dict(zip(ids,docs))
    truth = [i for i in ids if INDEX['query'].items()<=rows[i].items()]
    end = end if t>=3 else 'pending'
    formed = [i for i in ids if all(i in INDEX['postings'][token]
              for token in tokens(INDEX['query']))] if t>=1 else []
    delivered = delivery if t>=2 else []
    checked = delivered if t>=4 and end=='normal' else []
    emitted = [i for i in checked if i in truth] if t>=5 else []
    events = dict(formed=formed,delivered=delivered,checked=checked,emitted=emitted)
    if scene=='stream' and t==4:
        emitted = checked[:1]
        events['emitted'] = emitted
    actual = {}
    for kind,pre,post in [('transfer',formed,delivered),('recheck',delivered,checked)]:
        states = dict.fromkeys(map(str,ids),'NOT_TRIGGERED')
        for i in pre:
            states[str(i)] = 'OPEN'
            if i in post:
                states[str(i)] = 'SATISFIED'
            elif end in ('cancel','error'):
                states[str(i)] = 'CEASED'
            elif t >= CONTRACTS[kind]['deadline']:
                states[str(i)] = 'VIOLATED'
        actual[kind] = states
    actual['result'] = ('CEASED' if end in ('cancel','error') else 'OPEN' if t<5 else
                        'SATISFIED' if emitted==truth else 'VIOLATED')
    return dict(source='simulation',point=t,end=end,events=events,truth=truth,
                rows=[dict(id=i,h=h) for i,h in rows.items()],
                verdicts={str(i):i in truth for i in checked},actual=actual)


def observe(c):
    fields(c, list(controls()))
    t = c['point']
    require(type(t) is int and t in range(6),'Неверный момент')
    require(all(type(c[k]) is bool for k in ('show_end','verdicts','omit_receipt')),
            'Ожидается переключатель')
    require(len(c['reveal'])==2 and all(r in REVEALS for r in c['reveal']),'Неверное раскрытие')
    fields(c['coverage'],list(STAGES))
    sim = simulate(c['scene'],t)
    streaming = c['scene']=='stream' and t==4
    logs = {}
    for s,start in STAGES.items():
        coverage = c['coverage'][s]
        require(coverage in ('full','partial','off'),'Неверное покрытие')
        if (start>t and not (streaming and s=='emitted')) or coverage=='off':
            continue
        labels = sim['events'][s]
        if s=='delivered' and c['omit_receipt']:
            labels = [i for i in labels if i!=2]
            coverage = 'partial'
        logs[s] = dict(coverage=coverage,ids=labels)
        if s=='checked' and c['verdicts']:
            logs[s]['verdicts'] = sim['verdicts']
    rows = []
    for row,mode in zip(sim['rows'],c['reveal']):
        if mode=='all':
            rows.append(dict(row,coverage='full'))
        elif mode!='none':
            rows.append(dict(id=row['id'],coverage='partial',h={mode:row['h'][mode]}))
    return deepcopy(dict(streaming=streaming,index=INDEX,index_coverage='full',rows=rows,logs=logs,point=t,
                         end=sim['end'] if t<3 or c['show_end'] else 'unknown',
                         scope_id='demo/S1/one-visible-version',source='simulation'))
