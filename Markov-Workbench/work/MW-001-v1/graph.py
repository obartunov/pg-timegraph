"""Checked structural excerpt, not an observed call sequence."""
import csv
import json
from hashlib import sha256
from pathlib import Path
from functools import lru_cache

ROOT = Path(__file__).resolve().parents[2]


@lru_cache(maxsize=1)
def excerpt():
    prefix = 'reference/HSTORE-WALK-001/input/'
    manifest = {s[66:]:s[:64] for s in (ROOT/'SHA256SUMS').read_text().splitlines()}
    digests = {}
    def read(name):
        data = (ROOT/prefix/name).read_bytes()
        digests[name] = sha256(data).hexdigest()
        if digests[name]!=manifest[prefix+name]:
            raise ValueError(f'Изменился источник {name}')
        return data.decode()
    g = json.loads(read('pgkg-hstore-extended.json'))
    rows = csv.DictReader(read('indirect-sites.tsv').splitlines(), delimiter='\t')
    site, = [r for r in rows if r['caller']=='index_getbitmap' and r['callee']=='amgetbitmap']
    names = ['MultiExecBitmapIndexScan','index_getbitmap','gingetbitmap','scanGetItem','keyGetItem',
             'gin_consistent_hstore','hstore_contains']
    nodes = []
    for name in names:
        (j,n), = [(j,n) for j,n in enumerate(g['nodes']) if n[4]==name]
        nodes.append(dict(id=j,name=name,file=g['files'][n[0]],line=n[1]))
    pairs = {(a,b):c for a,b,c in g['edges']}
    edges = []
    for a,b in zip(nodes[:4],nodes[1:5]):
        key = a['id'],b['id']
        if a['id']==int(site['caller_node']):
            if key in pairs:
                raise ValueError('Ожидался косвенный вызов')
            edges.append(dict(kind='MANUAL',src=key[0],dst=key[1],site=site,
                              condition='IndexAmRoutine текущего индекса обслуживается GIN'))
        else:
            edges.append(dict(kind='DIRECT',src=key[0],dst=key[1],count=pairs[key]))
    catalog = json.loads(read('semantic-catalog.json'))
    op, = [op for op in catalog['operations'] if op['sql']=='@>']
    if (op['strategy'],op['candidate_logic'],op['recheck'])!=(7,'all',True) or (
            '*recheck = true;' not in read('hstore_gin.c').splitlines()[172]):
        raise ValueError('Изменилось правило стратегии 7')
    return dict(revision=g['source_snapshot'],binary=g['binary_sha256'],digests=digests,nodes=nodes,
                edges=edges,root=prefix,rule='gin_hstore_ops · стратегия 7 · hstore_gin.c:173',
                gap='До hstore_contains не установлена динамическая привязка вычислителя выражения.')
