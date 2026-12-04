#!/usr/bin/env python3
"""Offline independent verification of raw projections, stack state, losses and benchmark accounting."""
import json,struct,collections,pathlib,csv,hashlib,sys
p=pathlib.Path(sys.argv[1] if len(sys.argv)>1 else pathlib.Path(__file__).parent/'results')
h=json.loads((p/'hooks.json').read_text()); by={int(x['offset'],16):x['name'] for x in h}
def read(path):
 b=path.read_bytes(); magic,n,lost,err,mode,base,origin=struct.unpack_from('<7Q',b)
 assert magic==0x5447303038000001 and len(b)==56+32*n
 rows=[(k,fn-base,ret-base,t-origin if mode else 0) for fn,ret,t,k,z in struct.iter_unpack('<QQQII',b[56:]) if z==0]
 assert len(rows)==n and all(r[0] in (1,2) for r in rows)
 if mode and not err:assert all(a[3]<=b[3] for a,b in zip(rows,rows[1:])) and all(r[3]>=0 for r in rows)
 return rows,lost,err
n_events=n_selected=n_entries=0; cases=0
for path in sorted(p.glob('*.native-only.bin')):
 name=path.name.split('.')[0]; rows,lost,err=read(path); assert not lost and not err
 f=json.loads((p/(name+'.frida-only.json')).read_text());assert not f['lost'] and not f['clock_errors']
 a=[(k,by[fn]) for k,fn,_,_ in rows if fn in by]
 b=[(1 if e[2]=='enter' else 2,h[e[3]]['name']) for e in f['rows']]; assert a==b
 aa=[(by[fn],ret) for k,fn,ret,_ in rows if fn in by and k==1]
 bb=[(h[e[3]]['name'],int(e[5][1],16)) for e in f['rows'] if e[2]=='enter' and e[5][0]=='postgres'];assert aa==bb
 stack=[]
 for k,fn,_,_ in rows:
  if k==1: stack.append(fn)
  else: assert stack.pop()==fn
 assert not stack
 n_events+=len(rows);n_selected+=len(a);n_entries+=len(aa);cases+=1
assert cases==12
assert (n_events,n_selected,n_entries)==(29416,17682,8841)
print('PASS: 12 native/Frida traces; 29416 native events; 17682 projected ordered matches; 8841 exact return/function matches')
r,l,e=read(p/'overflow.bin');assert (len(r),l,e)==(5,61,0)
r,l,e=read(p/'error.bin');stack=[]
for k,f,_,_ in r:
 if k==1:stack.append(f)
 else:assert stack.pop()==f
assert len(stack)==3 and l==e==0
print('PASS: overflow and SQL error, three open spans preserved')
a=json.loads((p/'native-graph-edges.json').read_text());c=collections.Counter()
for row in a:c[row['category']]+=1
assert sum(x['count'] for x in a)==n_events//2 and len(a)==82 and c['direct_verified']==57
print('PASS: graph pair occurrence accounting')
b=list(csv.DictReader(open(p/'bench.csv')));g=collections.Counter((x['case'],x['mode']) for x in b);assert len(b)==900 and len(g)==30 and set(g.values())=={30}
print('PASS: 900 performance observations; 6 cases × 5 modes × 30 repetitions')
