"""PGXS + private, socket-free PostgreSQL backend. No system installation."""
import csv
import itertools
import json
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys
import tempfile

if not __debug__:
    raise SystemExit('Run without -O')
base=Path(__file__).resolve().parent
root=base/'hstore_trefor'
pgconfig = Path(shutil.which(sys.argv[1] if len(sys.argv)>1 else 'pg_config')).resolve()
env = dict(os.environ, LC_ALL='C')
def config(key, pg=pgconfig):
    return sp.check_output([pg,'--'+key],env=env,text=True).strip()

out=base/'evidence'
out.mkdir(exist_ok=True)
version=config('version')
print(version,flush=True)
plan="EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF, SUMMARY OFF, BUFFERS OFF) "
def plans(text):
    return re.findall(r'QUERY PLAN = "(.*?)"\t\(typeid',text)
def ids(text):
    return re.findall(r'\banswer = "(.*?)"\t\(typeid',text)
def sql(cmds):
    run=sp.run([prefix/'bin'/'postgres','--single','-D',db,'postgres'],
               input='\n'.join(cmds)+'\n',text=True,cwd=work,capture_output=True,env=env)
    if run.returncode or re.search(r'(?:FATAL|PANIC|ERROR):',run.stderr):
        raise RuntimeError(run.stderr[-3500:])
    return run.stdout,run.stderr

def make_library(tag):
    file=tag+'.c'
    (build/file).write_text(sources[tag])
    for suffix in ['o','bc']:
        (build/'pg'/('hstore_gin.'+suffix)).unlink(missing_ok=True)
    sp.run(['make','-s','-j4','PG_CONFIG='+str(pgconfig),'SOURCE='+file,
            'TRACE='+str(int(tag=='trace'))],cwd=build,env=env,check=True)
    shutil.copy2(build/'pg/hstore.so',lib/'hstore.so')

def aggregate(where,table='corpus'):
    return "SELECT coalesce(array_agg(id ORDER BY id),'{}') AS answer FROM "+table+' WHERE '+where+';'

def hs(d):
    return "'"+','.join(k+'=>'+('NULL' if v is None else v) for k,v in d.items())+"'::hstore"
domain=[dict((k,v) for k,v in zip('abc',vs) if v!='absent')
        for vs in itertools.product(['absent',None,'1','2','a'],repeat=3)]
# Cross-product covers missing, null, repeated and exchanged values.
predicates=['h @> '+hs(d) for d in domain]+["h @> 'ключ=>слово'", """h @> 'x=>"NULL"'""",
              """h @> '""=>""'"""]
import hashlib

def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()

native=(root/'generated/native.c').read_text()
assert native.count('*recheck = true;')==1
def unchecked(s):
    return s.replace('*recheck = true;', '*recheck = false;')
pair=native[:native.index('        if (HSTORE_VALISNULL')] + (base/'pair.inc').read_text()+native[native.index('entries[2 * i + 1]'):]
anchor="if (entries == NULL)"
assert native.count(anchor)==1
keys=(base/'keys/generated/native.c').read_text()
assert keys==native.replace(anchor,(base/'keys.inc').read_text()+anchor)
assert pair.count("#define KEYFLAG     'K'")==1
other=pair.replace("#define KEYFLAG     'K'", "#define KEYFLAG     'X'")
sources={'split':native,'pair':pair,'keys':keys,'keys_skip':unchecked(keys),'other':other}
for tag in ['shared','separate','normalized','copies']:
    sources[tag]=(base/tag/'generated/native.c').read_text()
sources['no_recheck']=unchecked(sources['separate'])
sources.pop('keys_skip')
def consistent(src):
    return src[src.index('PG_FUNCTION_INFO_V1(gin_consistent_hstore)'):]
assert consistent(native)==consistent(pair)==consistent(keys)
summary={'version':version,'encoding':'UTF8','locale':'C','builds':{},'cases':{}}
for tag,src in sources.items():
    summary['builds'][tag]={'source_sha256':digest(src),'consistent_source_sha256':digest(consistent(src))}
qpred=predicates[:128]
values=','.join(f"({i},{p[5:]})" for i,p in enumerate(qpred))
more=[
    'CREATE TABLE probes(qid int, q hstore);',
    'INSERT INTO probes VALUES '+values+';',
    "CREATE TABLE twins(id int,qid int,h hstore);",
    "INSERT INTO twins SELECT 2*qid,qid,q || hstore('__z','__v') FROM probes WHERE q<>''::hstore;",
    "INSERT INTO twins SELECT 2*qid+1,qid,q || hstore(ARRAY['__z',k], ARRAY[q->k, '__v']) FROM (SELECT *, (akeys(q))[1] AS k FROM probes WHERE q<>''::hstore) s;",
    "CREATE INDEX twins_gin ON twins USING gin(h gin_hstore_ops) WITH (fastupdate=off);",
    "ANALYZE twins;"]
def run_twins(label,indexed,queries=qpred):
    cmds=['SET enable_seqscan=off;' if indexed else 'SET enable_bitmapscan=off;']
    for i,p in enumerate(queries):
        stmt=aggregate(p+(f' AND qid={i}' if i else ''),'twins')
        cmds.extend([plan+stmt,stmt])
    raw,_=sql(cmds)
    pp=plans(raw)
    target='Bitmap Index Scan on twins_gin' if indexed else 'Seq Scan on twins'
    assert sum(target in line for line in pp)==len(queries)==len(ids(raw)),(label,pp[:10])
    assert not any('lossy=' in line for line in pp)
    (out/(label+'.plans')).write_text('\n'.join(pp)+'\n')
    return ids(raw)
def compare(oracle,run):
    def unpack(x):
        return set(map(int,x[1:-1].split(','))) if x!='{}' else set()
    a=list(map(unpack,oracle)); b=list(map(unpack,run))
    assert len(a)==len(b)
    return dict(different=sum(x!=y for x,y in zip(a,b)),extra=sum(len(y-x) for x,y in zip(a,b)),missing=sum(len(x-y) for x,y in zip(a,b)))
def table(filename,keys,columns):
    assert all(len(c)==len(keys) for c in columns.values())
    with (out/filename).open('w',newline='') as f:
        writer=csv.writer(f,delimiter='\t')
        writer.writerow(['query']+list(columns)); writer.writerows(zip(keys,*columns.values()))

tests={}
with tempfile.TemporaryDirectory(prefix='hstore-trf-') as tmp:
    work = Path(tmp)
    # Copy only the relocatable server files. No writes in pg_config's prefix.
    prefix = work/'pg'
    bindir = Path(config('bindir'))
    src = bindir.parent
    if src in (Path('/'),Path('/usr'),Path('/usr/local')) or bindir.name!='bin':
        raise SystemExit('Pass pg_config of a private PostgreSQL installation under its own prefix')
    for key in ['sharedir','pkglibdir']:
        orig=Path(config(key))
        rel=orig.relative_to(src)
        if not rel.parts: raise ValueError('Expected a dedicated share/lib directory')
        shutil.copytree(orig,prefix/rel)
    (prefix/'bin').mkdir()
    for f in ['postgres','initdb','pg_config']:
        shutil.copy2(bindir/f,prefix/'bin'/f)
    env['LD_LIBRARY_PATH']=config('libdir')+':'+env.get('LD_LIBRARY_PATH','')
    local = prefix/'bin'/'pg_config'
    share = Path(config('sharedir',local)).resolve()
    lib = Path(config('pkglibdir',local)).resolve()
    if not all(prefix in p.parents for p in (share,lib)):
        raise ValueError('Non-relocatable PostgreSQL build')
    for f in (root/'pg').glob('hstore*'):
        if f.suffix in ('.sql','.control'): shutil.copy2(f,share/'extension'/f.name)
    build=work/'build'
    shutil.copytree(root,build,ignore=shutil.ignore_patterns('*.o','*.so','*.bc','evidence','.git'))
    db=work/'data'
    sp.run([prefix/'bin'/'initdb','-D',db,'--no-locale','-E','UTF8','--no-sync','--auth=trust'],
           env=env,cwd=work,stdout=sp.DEVNULL,check=True)
    for tag in sources:
        print('building',tag,flush=True)
        make_library(tag)
        shutil.copy2(lib/'hstore.so',work/(tag+'.so'))
    def use(tag):
        shutil.copy2(work/(tag+'.so'),lib/'hstore.so')
    def stamp():
        return ids(sql(["SELECT ARRAY['twins_gin'::regclass::oid,pg_relation_filenode('twins_gin'::regclass)] AS answer;"])[0])[0]
    use('split')
    sql(['CREATE EXTENSION hstore;']+more)
    initial=stamp()
    summary['index_oid_and_relfilenode']=initial
    summary['pg_config']={key:config(key) for key in ('version','configure','cc','cflags','cppflags','ldflags')}
    summary['runtime_version']=ids(sql(["SELECT version() AS answer;"])[0])[0]
    summary['executable_sha256']={f:hashlib.sha256((prefix/'bin'/f).read_bytes()).hexdigest() for f in ('postgres','initdb','pg_config')}
    summary['extensions_sha256']={tag:hashlib.sha256((work/(tag+'.so')).read_bytes()).hexdigest() for tag in sources}
    sql(['CREATE TABLE ctrl(id int,h hstore);',
         "INSERT INTO ctrl VALUES (1,'a=>1'),(2,'b=>2'),(3,'a=>1,b=>2'),(4,'c=>3');",
         'CREATE INDEX ctrl_gin ON ctrl USING gin(h gin_hstore_ops) WITH (fastupdate=off);'])
    def ctrl(label,indexed):
        q=aggregate("h ?& ARRAY['a','b']",'ctrl')
        p='enable_seqscan' if indexed else 'enable_bitmapscan'
        raw=sql(['SET '+p+'=off;',plan+q,q])[0]
        expected='Bitmap Index Scan on ctrl_gin' if indexed else 'Seq Scan on ctrl'
        assert any(expected in x for x in plans(raw))
        return dict(answer=ids(raw)[0],plan=plans(raw))
    control={'seq':ctrl('seq',False),'split':ctrl('split',True)}
    for tag in ['keys','copies','shared','separate','normalized']:
        use(tag)
        control[tag]=ctrl(tag,True)
    (out/'control.json').write_text(json.dumps(control,indent=2)+'\n')
    print({tag:val['answer'] for tag,val in control.items()},flush=True)
    for offset,writer in [(1000,'pair'),(2000,'other')]:
        use(writer)
        sql([f'INSERT INTO twins SELECT id+{offset},qid,h FROM twins WHERE id<1000;', 'ANALYZE twins;'])
    tests['seq']=run_twins('seq',False)
    for tag in ['keys','shared','separate','no_recheck','normalized']:
        use(tag)
        assert stamp()==initial
        tests[tag]=run_twins(tag,True)
        summary['cases'][tag]=compare(tests['seq'],tests[tag])
    # Exercise ?& separately on the same mixed index. No row-id filter here.
    arrays=["ARRAY[]::text[]","ARRAY[NULL]::text[]","ARRAY['a',NULL,'a']","ARRAY['ключ',NULL]","ARRAY['','x']","ARRAY['__z']"]
    for size in (1,2,3):
        arrays+=['ARRAY['+','.join("'"+k+"'" for k in group)+']'
                 for group in itertools.product(['a','b','c','missing'],repeat=size)]
    queries=['h ?& '+v for v in arrays]
    def arrayscan(tag,indexed):
        cmds=['SET enable_seqscan=off;' if indexed else 'SET enable_bitmapscan=off;']
        for q in queries:
            stmt=aggregate(q,'twins')
            cmds+=[plan+stmt,stmt]
        raw,_=sql(cmds)
        pp=plans(raw)
        target='Bitmap Index Scan on twins_gin' if indexed else 'Seq Scan on twins'
        assert sum(target in v for v in pp)==len(queries)==len(ids(raw))
        assert not any('lossy=' in v for v in pp)
        (out/(tag+'.plans')).write_text('\n'.join(pp)+'\n')
        return ids(raw)
    results={'seq':arrayscan('all_seq',False)}
    for tag in ['shared','separate','normalized']:
        use(tag)
        assert stamp()==initial
        results[tag]=arrayscan('all_'+tag,True)
        summary.setdefault('all_mixed',{})[tag]=compare(results['seq'],results[tag])
    table('all_mixed.tsv',queries,results)
    print(summary['all_mixed'],flush=True)
    assert results['normalized']==results['seq']
    assert tests['normalized']==tests['seq']
    assert control['shared']['answer']=='{1,2,3}'
    assert all(control[t]['answer']=='{3}' for t in ['normalized','copies','keys'])
table('answers.tsv',qpred,tests)
def format_ids(*elements):
    return '{'+','.join(map(str,elements))+'}'
for i in range(1,128):
    a=2*i
    assert tests['seq'][i]==tests['separate'][i]==tests['shared'][i]==format_ids(a,a+1000,a+2000)
    assert tests['keys'][i]==format_ids(a,a+1000)
    assert tests['no_recheck'][i]==format_ids(a,a+1,a+1000,a+1001,a+2000,a+2001)
for label in tests:
    assert tests[label][0]==format_ids(*(offset+i for offset in range(0,3000,1000) for i in range(2,256)))
assert control['seq']['answer']==control['split']['answer']==control['separate']['answer']=='{3}'
(out/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
print(summary['cases'])
