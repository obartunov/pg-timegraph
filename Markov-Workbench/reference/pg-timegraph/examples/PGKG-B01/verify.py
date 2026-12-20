#!/usr/bin/env python3
import json,sys
x=json.load(open(sys.argv[1] if len(sys.argv)>1 else 'graph.json')); p=[p for p in x['predicates'] if p['function'].endswith(':decide')]
assert len(p)==3
expected=[[(1,0),(1,0),(0,1),(1,0)],[(1,0),(0,1),(0,0),(1,0)],[(1,0),(0,0),(0,0),(0,1)]]
for q,w in zip(p,expected):
    assert [(q['observations'][f'case{i}']['true'],q['observations'][f'case{i}']['false']) for i in range(4)]==w
    assert sum(a for a,b in w)>0 and sum(b for a,b in w)>0
assert len([c for c in x['calls'] if c['function'].endswith(':decide')])==1
f=next(f for f in x['cfg'] if f['signature'].startswith('int decide'))
assert len(f['blocks'])==7
assert sum(len(b['successors'])==2 for b in f['blocks'])==3
assert len(x['functions'])==3 and len(x['calls'])==5 and len(x['predicates'])==6
print('PASS: expected branches, short circuit, static call graph, three conditional CFG blocks')
