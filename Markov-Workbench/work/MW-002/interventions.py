"""Fresh experimental runs on two explicit documents. No import of the research model."""


def run(program, mode, action):
    doc={'A':{'a':'2','b':'1'},'B':{'a':'2','b':'1'}}
    if action=='change_A':
        doc['A']={'a':'1','b':'2'}
    expected=[i for i in doc if ('a','2') in doc[i].items()]
    raw={i:doc[i].get('a')=='2' for i in doc}
    slots=dict(raw)
    if action in ('zero_x','zero_xy'):
        slots['A']=False
    if action=='zero_xy':
        slots['B']=False
    loads=[]
    def load(i):
        loads.append(i)
        return slots[i]
    if program=='own':
        accept=load('A')
    elif program=='always':
        accept=True
    elif program=='again':
        accept=doc['A']['a']=='2'
    elif program=='combine':
        # No short circuit. Independent reference: threshold on the sum of true inputs.
        accept=int(load('A'))+int(mode)*int(load('B'))>=1
    else:
        raise ValueError(program)
    result=(['A'] if accept else [])+(['B'] if slots['B'] else [])
    return dict(program=program,b=mode,action=action,rows=doc,computed=raw,returned=slots,
                loads_for_A=loads,accept_A=accept,expected=expected,output=result,
                index={i:sorted(['K'+k for k in row]+['V'+v for v in row.values()]) for i,row in doc.items()})


def experiments():
    trials=[]
    for op,b in [('own',None),('always',None),('again',None),('combine',0),('combine',1)]:
        group={a:run(op,b,a) for a in ('observe','zero_x','zero_xy','change_A')}
        base=group['observe']
        assert all(r['index']==base['index'] for r in group.values())
        assert group['zero_x']['rows']==base['rows']
        assert group['zero_x']['returned']['B']==base['returned']['B']
        assert group['change_A']['expected']==['B']
        assert base['output']==base['expected']==['A','B']
        trials.append(group)
    return trials
