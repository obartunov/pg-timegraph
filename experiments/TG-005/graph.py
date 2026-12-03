import numpy as np, gzip, json, time, sys
from pathlib import Path
p=Path(sys.argv[1]); o=Path('results'); N=25211
pair=np.dtype([('src','<u4'),('dst','<u4')]); triple=np.dtype(pair.descr+[('mask','u1')]); a=np.fromfile(p/'edges-g1.bin',pair);b=np.fromfile(p/'edges-g2.bin',pair);u=np.fromfile(p/'edge-membership.bin',triple)
assert len(u)==131917 and set(u['mask'])=={1,2,3}
def varint(n):
 out=bytearray()
 while n>=128:out.append((n&127)|128);n>>=7
 out.append(n);return out
def readvar(buf,i):
 n=s=0
 while True:
  x=buf[i];i+=1;n|=(x&127)<<s
  if x<128:return n,i
  s+=7
def encode(data,packed=False,delta=False,reverse=False):
 src,dst=('dst','src') if reverse else ('src','dst');data=np.sort(data,order=[src,dst]); counts=np.bincount(data[src].astype(np.int64),minlength=N+1); offs=np.r_[0,np.cumsum(counts)].astype('<u4');raw=bytearray();new_off=[0]
 if not delta:
  return offs.tobytes()+data[dst].astype('<u4').tobytes()+(data['mask'].tobytes() if packed else b'')
 for j in range(N+1):
  prev=0
  for r in data[offs[j]:offs[j+1]]:
   v=int(r[dst]);d=v-prev;assert d>0;prev=v;raw.extend(varint((d<<2)|int(r['mask']) if packed else d))
  new_off.append(len(raw))
 return np.array(new_off,dtype='<u4').tobytes()+raw
def decode(blob,packed,delta,reverse=False):
 offs=np.frombuffer(blob,'<u4',N+2);payload=blob[4*(N+2):];out=[]
 if not delta:
  d=np.frombuffer(payload,'<u4',int(offs[-1]));m=payload[4*int(offs[-1]):]
 for j in range(N+1):
  i,end=map(int,offs[j:j+2]);prev=0
  while i<end:
   if delta:
    x,i=readvar(payload,i);mask=x&3 if packed else None;prev+=x>>2 if packed else x;v=prev
   else:v=int(d[i]);mask=m[i] if packed else None;i+=1
   pair=(v,j) if reverse else (j,v);out.append(pair+(mask,) if packed else pair)
  assert i==end
 return sorted(out)
res=[]
def record(name,blobs,raw_pairs,extra=None):
 res.append(dict(method=name,bytes=sum(map(len,blobs)),gzip_bytes=sum(len(gzip.compress(x,compresslevel=6,mtime=0)) for x in blobs),records=raw_pairs,**(extra or {})))
record('Independent uint32 pairs',[a.tobytes(),b.tobytes()],len(a)+len(b));record('Shared uint32 pairs + u8 mask',[u.tobytes()],len(u))
for delta in [False,True]:
 for shared in [False,True]:
  datasets=[u] if shared else [a,b];t=time.perf_counter(); blobs=[encode(d,shared,delta) for d in datasets];build=time.perf_counter()-t
  for d,blob in zip(datasets,blobs): assert decode(blob,shared,delta)==sorted(d.tolist())
  if shared:
   got=decode(blobs[0],True,delta)
   assert [(x,y) for x,y,m in got if m&1]==sorted(a.tolist());assert [(x,y) for x,y,m in got if m&2]==sorted(b.tolist())
  record(('Shared' if shared else 'Independent')+' CSR '+('delta-varint' if delta else 'uint32'),blobs,sum(map(len,datasets)),{'build_s_python':build})
  for i,blob in enumerate(blobs): (o/f"graph-{'shared' if shared else 'independent'}-{'delta' if delta else 'fixed'}-{i}.bin").write_bytes(blob)
r=encode(u,True,True,True);assert decode(r,True,True,True)==sorted(u.tolist());record('Shared reverse CSR delta-varint',[r],len(u));(o/'graph-reverse.bin').write_bytes(r)
(o/'graph.json').write_text(json.dumps(res,indent=2));print(json.dumps(res,indent=2));print('ALL GRAPH RECONSTRUCTION ORACLES PASS')
