#!/usr/bin/env python3
"""Compiler-aware source index, same libclang scanner as archived PGKG 19b1.
Analyze core C TUs in the restored f03a0f8 configured snapshot. Use build log
-I/-D/-U flags where the source argument and main include path identify a TU.
Keep parse errors and optional scope explicit; never treat AST as runtime."""
import argparse, pathlib, shlex, collections, json, concurrent.futures, subprocess, time, hashlib
p=argparse.ArgumentParser();p.add_argument('kit',type=pathlib.Path);p.add_argument('scanner',type=pathlib.Path);p.add_argument('out',type=pathlib.Path);p.add_argument('--jobs',type=int,default=4);p.add_argument('--start',type=int,default=0);p.add_argument('--count',type=int,default=10000);a=p.parse_args()
s=(a.kit/'src').resolve();a.out.mkdir(parents=True,exist_ok=True)
paths=sorted({x for area in ('backend','pl','common','port','timezone') for x in (s/'src'/area).rglob('*.c') if x.is_file()})
allnames=collections.defaultdict(list)
for x in s.rglob('*.c'):
 if x.is_file():allnames[x.name].append(x)
commands=collections.defaultdict(list); ambiguous=[]
for i,l in enumerate((a.kit/'logs/build.log').read_text(errors='replace').splitlines(),1):
 if not l.startswith('gcc ') or ' -c ' not in l:continue
 try:t=shlex.split(l)
 except ValueError:continue
 src=[x for x in t if x.endswith('.c') and not x.startswith('-')]
 if len(src)!=1:continue
 src=pathlib.Path(src[0]);flags=[x for x in t if x.startswith(('-I','-D','-U'))];cand=[]
 for x in allnames[src.name]:
  if src.is_absolute():continue
  if tuple(x.parts[-len(src.parts):])!=src.parts:continue
  cwd=x.parents[len(src.parts)-1];inc=[(cwd/f[2:]).resolve() for f in flags if f.startswith('-I')]
  if (s/'src/include').resolve() in inc:cand.append((x,cwd))
 if len(cand)!=1:
  if any(x in paths for x,cwd in cand):ambiguous.append({'log_line':i,'source':str(src),'candidates':[str(x.relative_to(s)) for x,cwd in cand]})
  continue
 x,cwd=cand[0]
 if x not in paths:continue
 commands[x].append({'log_line':i,'flags':[('-I'+str((cwd/f[2:]).resolve())) if f.startswith('-I') else f for f in flags]})
paths.sort(key=lambda x:(x not in commands, str(x)))
(a.out/'inventory.json').write_text(json.dumps({'scope':['src/backend','src/pl','src/common','src/port','src/timezone'],'selected':len(paths),'uniquely_log_matched':sum(x in commands for x in paths),'ambiguous_build_commands':ambiguous,'inputs':[{'path':str(x.relative_to(s)),'sha256':hashlib.sha256(x.read_bytes()).hexdigest(),'commands':commands.get(x,[])} for x in paths]},indent=2)+'\n')
def job(item):
 i,x=item;rel=str(x.relative_to(s));pref=a.out/f'{i:04d}';flags=['-std=gnu17','-D_GNU_SOURCE','-I'+str(x.parent),'-I'+str(s/'src/include'),'-resource-dir=/usr/local/swift/usr/lib/clang/17','-Wno-everything'];chosen=None
 if commands.get(x):
  chosen=sorted(commands[x],key=lambda r:('-DFRONTEND' in r['flags'],-len(r['flags']),r['log_line']))[0];flags+=chosen['flags']
 else:
  flags+=['-I'+str(s/y) for y in ('src/interfaces/libpq','src/port','src/common','src/timezone','src/include/snowball','src/include/snowball/libstemmer')]
 try:
  with pref.with_suffix('.tsv').open('w') as f,pref.with_suffix('.err').open('w') as err:r=subprocess.run([str(a.scanner.resolve()),str(s),str(x),*flags],stdout=f,stderr=err,timeout=30)
  status='ok' if r.returncode==0 else f'parse-error-{r.returncode}'
 except subprocess.TimeoutExpired:status='timeout'
 result={'i':i,'path':rel,'status':status,'log_matched':chosen is not None,'log_line':chosen['log_line'] if chosen else None,'flags':flags,'diagnostics':pref.with_suffix('.err').read_text(errors='replace')}
 pref.with_suffix('.json').write_text(json.dumps(result)+'\n');return result
start=time.monotonic();statuses=collections.Counter();results=[]
with concurrent.futures.ThreadPoolExecutor(max_workers=a.jobs) as ex:
 for r in ex.map(job,list(enumerate(paths))[a.start:a.start+a.count]):
  results.append(r);statuses[r['status']]+=1
print(json.dumps({'total':len(paths),'matched':sum(x in commands for x in paths),'start':a.start,'processed':len(results),'statuses':dict(statuses),'seconds':round(time.monotonic()-start,2)}),flush=True)
