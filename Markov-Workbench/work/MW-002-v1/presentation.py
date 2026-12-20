"""Drawing data, computed only from the public projection and structural knowledge."""
import model as m


def diagram(case,p,k):
    f=p['facts']
    nodes=[[name,e['kind']] for name,e in sorted(p['events'].items())]
    if case=='route':
        paths=[[' → '.join(path),k['coverage']] for path in k['routes']]
    else:
        paths=[]
    return dict(nodes=nodes,relation=f.get('pair'),structure=paths,
                legend='Позиции узлов не задают время. Стрелка показывает предъявленную пару.' if 'pair' in f
                else 'Показано множество. Положение узлов не задаёт время.',
                facts=[dict(title=m.MEASURES[a],value=v) for a,v in f.items()])
