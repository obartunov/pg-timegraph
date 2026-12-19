from pathlib import Path
import json,hashlib,sqlite3,subprocess as sp,collections
m=json.load(open('snapshot-manifest.json'))
def sha(p):
 return hashlib.sha256(Path(p).read_bytes()).hexdigest()
bundle=Path(m['bundle_file'])
assert sha(bundle)==m['bundle_sha256'] and bundle.stat().st_size==m['bundle_size']
def git(*a):return sp.check_output(['git','-C','restored',*a]).decode().strip()
assert git('rev-list','HEAD').splitlines()==m['commits'] and git('rev-parse','HEAD^{tree}')==m['tree']
def entries(f):
 return {a.split(b'\t',1)[1].decode():a.split(b'\t',1)[0].decode().split() for a in Path(f).read_bytes().split(b'\0') if a}
old=entries('main.tree'); new=entries('kimi.tree')
assert len(new)==m['tracked_entries']
db=[];total=0
for name,(mode,kind,oid) in new.items():
 p=(Path('restored')/name)
 raw=p.read_bytes()
 total+=len(raw)
 assert hashlib.sha1(f'blob {len(raw)}\0'.encode()+raw).hexdigest()==oid,(name,oid)
 assert mode=='100644' and not p.stat().st_mode&73
 if raw.startswith(b'SQLite format 3\0') or name.endswith('.db'):
  try:
   with sqlite3.connect(p.resolve().as_uri()+'?mode=ro&immutable=1',uri=True) as conn:
    conn.execute("PRAGMA trusted_schema=OFF")
    ok=conn.execute('PRAGMA integrity_check').fetchall()
    fk=conn.execute('PRAGMA foreign_key_check').fetchall()
    rec=dict(name=name,sha256=sha(p),ok=ok==[('ok',)],fk=len(fk))
  except Exception as e: rec=dict(name=name,sha256=sha(p),error=str(e),ok=False)
  db.append(rec)
assert any(d['name'].endswith('/semantic-timegraph.db') and d['sha256']==m['verification']['sqlite_sha256'] and d['ok'] for d in db)
print(len(new),'verified',total,'bytes',len(db),'SQLite',len(set(i['sha256'] for i in db)),'unique', [i for i in db if not i['ok'] or i['fk']])
both=set(old)&set(new)
stats={'main_files':len(old),'snapshot_files':len(new),'same':sorted(n for n in both if old[n]==new[n]),'different':sorted(n for n in both if old[n]!=new[n]),'only_main':sorted(set(old)-set(new)),'only_snapshot':sorted(set(new)-set(old))}
for k,v in stats.items():print(k, len(v) if type(v)==list else v,v[:7] if type(v)==list else '')
Path('comparison.json').write_text(json.dumps(stats,indent=2))
Path('databases.json').write_text(json.dumps(db,indent=2))
