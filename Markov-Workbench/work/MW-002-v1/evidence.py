"""Finite QREF partitions. Nothing here inspects a scenario's secret selector."""
import json
from itertools import combinations
from functools import lru_cache
from pathlib import Path
from hashlib import sha256
import model as m

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]


def canonical(obj):
    return json.dumps(obj,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False)


def digest(obj):
    return sha256(canonical(obj).encode()).hexdigest()


def read(name):
    return json.loads((HERE/'knowledge'/name).read_bytes())


CAT=read('catalog.json')
LOG=read('observed.json')
STRUCTURE=read('structure.json')


def enumerate_paths(edges):
    def visit(path):
        if path[-1]=='check':
            yield path
            return
        for a,b in edges:
            if a==path[-1]:
                if b in path:
                    raise ValueError('Цикл вне модели')
                yield from visit(path+[b])
    return list(visit(['form']))


def knowledge(tag):
    entry=CAT[tag]
    visible={k:v for k,v in entry.items() if k!='actual'}
    edges=STRUCTURE[entry['system']]
    paths=enumerate_paths(edges)
    if sorted(path[-2] for path in paths)!=sorted('take.'+r for r in entry['actual']):
        raise ValueError('Каналы не соответствуют графу')
    listed=[p for p in paths if p[-2][5:] in entry['paths']]
    # Closed-world claims are certified only by exhaustive enumeration of this toy system.
    if entry['coverage']=='verified' and sorted(entry['paths'])!=sorted(entry['actual']):
        raise ValueError('Неполный граф для подтверждённой версии')
    return dict(**visible,stamp=digest([visible,listed]),model_build=digest(edges),
                routes=listed,origin='MANUAL_MODEL',
                certificate='exhaustive DAG' if entry['coverage']=='verified' else 'none')


@lru_cache(maxsize=1)
def pgkg():
    root=ROOT/'reference/HSTORE-WALK-001/input'
    manifest={s[66:]:s[:64] for s in (ROOT/'SHA256SUMS').read_text().splitlines()}
    def checked(filename):
        data=(root/filename).read_bytes()
        if sha256(data).hexdigest()!=manifest[str((root/filename).relative_to(ROOT))]:
            raise ValueError('Изменились основания PGKG')
        return data
    g=json.loads(checked('pgkg-hstore-extended.json'))
    names=['BitmapHeapNext','ExecQualAndReset','ExecQual','ExecEvalExprSwitchContext','hstore_contains']
    nodes=[]
    for name in names:
        (j,n),=[(j,n) for j,n in enumerate(g['nodes']) if n[4]==name]
        nodes.append(dict(name=name,id=j,path=g['files'][n[0]],line=n[1]))
    pairs={(a,b) for a,b,_ in g['edges']}
    edges=[]
    for a,b in zip(nodes,nodes[1:]):
        edges.append(dict(src=a['name'],dst=b['name'],
                          type='DIRECT' if (a['id'],b['id']) in pairs else 'UNRESOLVED'))
    lines=checked('executor.h').decode().splitlines()
    return dict(revision=g['source_snapshot'],binary=g['binary_sha256'],nodes=nodes,edges=edges,
                sha256=manifest[str((root/'pgkg-hstore-extended.json').relative_to(ROOT))],
                returns=[dict(line=j,text=l.strip()) for j,l in enumerate(lines,1)
                         if 527<=j<=561 and any(s in l for s in ('return','ret =','state =='))],
                note='Ручной выбор фрагмента. PGKG не устанавливает использование результата в D. '
                     'Порты Q и R, место D и выражения решений заданы моделью, не извлечены из PostgreSQL.')


def worlds(case,k,c):
    if case=='route':
        paths=[p[-2][5:] for p in k['routes']] if k['coverage']!='open' else ['Q','R']
        return [m.route_world(r,LOG,swap) for r in paths for swap in (False,True)]
    return [m.instance(case,a,c) for a in m.CONFIGS[case]]


def project(w,names):
    return dict(events=w['events'],facts={k:w['measure'][k] for k in names})


def compatible(domain,p):
    return [w for w in domain if canonical(project(w,p['facts']))==canonical(p)]


def partition(domain,cols,q):
    buckets={}
    for w in domain:
        buckets.setdefault(canonical(project(w,cols)),[]).append(w)
    bad=[b for b in buckets.values() if len({w['answers'][q] for w in b})>1]
    result=dict(classes=len(buckets),mixed=len(bad),determines=not bad)
    if bad:
        u=bad[0][0]
        v=next(v for v in bad[0] if v['answers'][q]!=u['answers'][q])
        result['pair']=[domain.index(u),domain.index(v)]
    return result


def refine(case,ws,q,known):
    free=[a for a in m.AVAILABLE[case] if a not in known]
    rejected={}
    for n in range(len(free)+1):
        solutions=[]
        for subset in combinations(free,n):
            proof=partition(ws,subset,q)
            if proof['determines']:
                solutions.append(dict(add=list(subset),classes=proof['classes']))
        if solutions:
            return dict(cost=n,minimum_sets=[s['add'] for s in solutions],
                        sufficiency=solutions,smaller_rejected=rejected)
        rejected[str(n)]=len(list(combinations(free,n)))
    raise RuntimeError('Модель не имеет различающего измерения')


def verdict(ws,q):
    values=sorted({w['answers'][q] for w in ws})
    if len(values)==1:
        return dict(status='VALID',answer=values[0])
    return dict(status='UNKNOWN',reason='INSUFFICIENT_OBSERVATION',alternatives=values)


def support(domain,p,q):
    keys=list(p['facts'])
    proofs=[]
    for n in range(len(keys)+1):
        for subset in combinations(keys,n):
            if any(set(proof)<=set(subset) for proof in proofs):
                continue
            sliced=dict(events=p['events'],facts={k:p['facts'][k] for k in subset})
            if verdict(compatible(domain,sliced),q)['status']=='VALID':
                proofs.append(list(subset))
    return proofs


def study(case,k,c,p,q,domain,ws):
    result=verdict(ws,q)
    names=list(p['facts'])
    result.update(refinement=refine(case,ws,q,names),
                  determinacy=partition(domain,names,q),
                  support=support(domain,p,q) if result['status']=='VALID' else [])
    if result['status']=='UNKNOWN':
        a=ws[0]
        b=next(w for w in ws if w['answers'][q]!=a['answers'][q])
        result['witnesses']=[dict(history=w['history'],value=w['answers'][q],
                                  same_projection=digest(project(w,names))) for w in (a,b)]
    if q in ('queue','transfer'):
        independent=bool(set(names) & {'port','receipt'})
        result['depends']=['scope','event.check','channels.exclusive']
        if q=='transfer':
            result['depends']+=['formed','end.normal','requires.Q']
        if not independent:
            result['depends']+=['channels.predecessors','channels.coverage']
        result['depends']+=sorted(set(names)&{'port','receipt'})
        if k['coverage']=='assumed' and not independent:
            result['conditional_on']='K1 предполагает исчерпывающий перечень входов'
    elif case=='route':
        result['depends']=['scope','event.check','one_check_per_label']
        if q=='input':
            result['depends'].append('requires.input')
        if q=='match':
            result['depends'].append('check.binding')
    return result
