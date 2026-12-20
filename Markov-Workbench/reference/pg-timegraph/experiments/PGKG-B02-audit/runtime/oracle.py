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
root=base/'src'
pgconfig = Path(shutil.which(sys.argv[1] if len(sys.argv)>1 else 'pg_config')).resolve()
env = dict(os.environ, LC_ALL='C')
def config(key, pg=pgconfig):
    return sp.check_output([pg,'--'+key],env=env,text=True).strip()

out=base/'oracle'
out.mkdir(exist_ok=True)
version=config('version')
print(version,flush=True)
plan="EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF, SUMMARY OFF, BUFFERS OFF) "
def plans(text):
    return re.findall(r'QUERY PLAN = "(.*?)"\t\(typeid',text)
def ids(text):
    return re.findall(r'\banswer = "(.*?)"\t\(typeid',text)
def hs(d):
    return "'"+','.join(k+'=>'+('NULL' if v is None else v) for k,v in d.items())+"'::hstore"
domain=[dict((k,v) for k,v in zip('abc',vs) if v!='absent')
        for vs in itertools.product(['absent',None,'1','2','a'],repeat=3)]
# Cross-product covers missing, null, repeated and exchanged values.
rows=[hs(d) for d in domain]+["NULL::hstore","'ключ=>слово'::hstore",
     """'""=>"", x=>"NULL"'::hstore""","'a=>NULL,b=>1'::hstore"]
predicates=['h @> '+hs(d) for d in domain]+["h @> 'ключ=>слово'", """h @> 'x=>"NULL"'""",
              """h @> '""=>""'"""]+["h ? '"+k+"'" for k in ['a','b','c','x','1','ключ','','missing']]
arrays=['ARRAY[]::text[]','ARRAY[NULL]::text[]',"ARRAY['a',NULL,'a']","ARRAY['ключ',NULL]"]
for size in range(1,4):
    arrays += ['ARRAY['+','.join("'"+k+"'" for k in group)+']'
               for group in itertools.product(['a','b','c','missing'],repeat=size)]
predicates+=['h '+op+' '+a for op in ('?|','?&') for a in arrays]
def make_library(tag):
    file=tag+'.c'
    (build/file).write_text(sources[tag])
    for suffix in ['o','bc']:
        (build/'pg'/('hstore_gin.'+suffix)).unlink(missing_ok=True)
    sp.run(['make','-s','-j4','PG_CONFIG='+str(pgconfig),'SOURCE='+file,
            'TRACE='+str(int(tag=='trace'))],cwd=build,env=env,check=True)
    shutil.copy2(build/'pg/hstore.so',lib/'hstore.so')

import time,hashlib
def hashfile(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
original=root/'original/hstore_gin.c'
newpath=Path(sys.argv[2]).resolve() if len(sys.argv)>2 else root/'konly.c'
sources={'old':original.read_text(),'new':newpath.read_text()}
info={'version':version,'configure':config('configure'),'new_source':newpath.name,
    'source_sha256':{k:hashlib.sha256(v.encode()).hexdigest() for k,v in sources.items()},
    'stages':{},'loaded':[]}
def save(name,obj):
    (out/name).write_text(json.dumps(obj,indent=2,ensure_ascii=False)+'\n')

for name,src_text in sources.items(): (out/(name+'.c')).write_text(src_text)
def sql(label,reader,commands):
    # Boot a separate server for every change in library, no open sessions.
    so=lib/'hstore.so'
    shutil.copyfile(work/(reader+'.so'),so)
    with sp.Popen([prefix/'bin'/'postgres','--single','-D',db,'postgres'],
            text=True,cwd=work,env=env,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.PIPE) as p:
        p.stdin.write("LOAD '$libdir/hstore';\n")
        p.stdin.flush()
        for attempt in range(500):
            if p.poll() is not None: raise RuntimeError(p.stderr.read()[-750:])
            mappings=[l for l in Path(f'/proc/{p.pid}/maps').read_text().splitlines() if l.endswith(' '+str(so)) and 'r-x' in l]
            if mappings: break
            time.sleep(.01)
        else:
            p.kill()
            raise RuntimeError('No mapping for the expected library')
        st=so.stat()
        assert len(mappings)==1
        device,inode=mappings[0].split()[3:5]
        assert int(inode)==st.st_ino and tuple(int(x,16) for x in device.split(':'))==(os.major(st.st_dev),os.minor(st.st_dev))
        observed=hashfile(so)
        assert observed==info['library_sha256'][reader]
        info['loaded'].append(dict(stage=label,pid=p.pid,library=reader,device=device,inode=inode,
            executable_mapping=True,so_sha256=observed,postgres_sha256=hashfile(Path(f'/proc/{p.pid}/exe'))))
        (out/(label+'.sql')).write_text("LOAD '$libdir/hstore';\n"+'\n'.join(commands)+'\n')
        raw,err=p.communicate('\n'.join(commands)+'\n',timeout=75)
        if p.returncode or re.search(r'(?:FATAL|PANIC|ERROR):',err):raise RuntimeError(err[-1600:])
        return raw

rows+=["'a=>x,b=>y'","'a=>x'","'a=>y'","'a=>NULL'", """'a=>"NULL"'"""]
predicates+=["h @> 'a=>x'","h @> 'a=>y'","h @> 'a=>NULL'", """h @> 'a=>"NULL"'""","h @> 'hot=>needle'","h ? 'hot'"]
make_seed=['CREATE EXTENSION hstore;', 'CREATE TABLE seed(id int, h hstore);',
 'INSERT INTO seed VALUES '+','.join('('+str(i)+','+v+')' for i,v in enumerate(rows,1))+';',
 "INSERT INTO seed SELECT 1000+i, hstore('hot', CASE WHEN i=1 THEN 'needle' ELSE 'other' END) FROM generate_series(1,500) s(i);"]
first='INSERT INTO t SELECT id,h FROM seed;'
second='INSERT INTO t SELECT id+10000,h FROM seed;'
index='CREATE INDEX t_gin ON t USING gin(h gin_hstore_ops) WITH (fastupdate=off);'
stamp="SELECT ARRAY['t_gin'::regclass::oid,pg_relation_filenode('t_gin'::regclass), (SELECT count(*) FROM t)] AS answer;"
def measure(label,reader):
    cmds=[stamp]
    for mode in ['seq','gin']:
        cmds.extend(['SET enable_seqscan='+('on' if mode=='seq' else 'off')+';',
                     'SET enable_bitmapscan='+('off' if mode=='seq' else 'on')+';'])
        for q in predicates:
            stmt="SELECT coalesce(array_agg(id ORDER BY id),'{}') AS answer FROM t WHERE "+q+';'
            cmds.extend([plan+stmt,stmt])
    raw=sql(label,reader,cmds)
    n=len(predicates)
    ident,*values=ids(raw)
    pp=plans(raw)
    assert len(values)==2*n and sum('Seq Scan on t ' in x for x in pp)==n
    assert sum('Bitmap Index Scan on t_gin ' in x for x in pp)==n and not any('lossy=' in x for x in pp)
    trace=[]
    for line in pp:
        if line.startswith('Aggregate '):trace.append([])
        trace[-1].append(line)
    assert len(trace)==2*n,pp[:12]
    stats=[]
    for j,q in enumerate(predicates):
        s='\n'.join(trace[n+j])
        cand=int(re.search(r'Bitmap Index Scan on t_gin .*?actual rows=(\d+)',s)[1])
        removed=re.search('Rows Removed by Index Recheck: (\\d+)',s)
        rejected=int(removed[1]) if removed else 0
        a,b=[set(map(int,v[1:-1].split(','))) if v!='{}' else set() for v in [values[j],values[j+n]]]
        assert cand==len(b)+rejected,(label,q,cand,rejected,len(b))
        stats.append(dict(q=q,seq=sorted(a),gin=sorted(b),candidates=cand,rejected=rejected))
    save(label+'.json',stats)
    (out/(label+'.plans')).write_text('\n'.join(pp)+'\n')
    affected=[r for r in stats if r['seq']!=r['gin']]
    info['stages'][label]=dict(reader=reader,index_oid_node_count=ident,queries=n,
        changed=len(affected),errors_by_operator={op:sum(x['q'].split()[1]==op for x in affected) for op in ['@>','?','?|','?&']},
        hot=stats[-2])
    print(label,info['stages'][label],flush=True)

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
    info['library_sha256']={tag:hashfile(work/(tag+'.so')) for tag in sources}
    sql('init','old',['CREATE EXTENSION hstore;'])
    def statements(name):
        s=' '.join(l.strip() for l in (base/name).read_text().splitlines() if not l.lstrip().startswith('--'))
        return [v.strip()+';' for v in s.split(';') if v.strip()]
    original=statements('original-regression.sql')
    original[0]=original[0].replace('CREATE TEMP TABLE','CREATE TABLE')
    q=[x for x in original if x.startswith('SELECT ')]
    assert len(q)==10
    check=[("h @> 'a=>x'","{1,2}"), ("h @> 'a=>y'","{}"), ("h @> 'a=>NULL'","{4}"),
           ("""h @> 'a=>"NULL"'""","{3}"), ("h @> ''","{1,2,3,4,5}"), ("h ? 'a'","{1,2,3,4}"),
           ("h ?| ARRAY['z','b']","{2,4}"), ("h ?& ARRAY['a','b']","{2,4}"),
           ("h ?& ARRAY[]::text[]","{1,2,3,4,5}"), ("h ?| ARRAY[NULL]::text[]","{}")]
    fixed=original[:4]+['SET enable_indexscan=off;', 'SET enable_bitmapscan=on;']
    for pred,want in check:
        stmt="SELECT coalesce(array_agg(id ORDER BY id),'{}') AS answer, '"+want+"'::int[] AS expected_ids FROM b02_k_only WHERE "+pred+";"
        fixed.extend([plan+stmt,stmt])
    fixed.extend(['RESET enable_indexscan;', 'RESET enable_bitmapscan;', 'RESET enable_seqscan;'])
    (base/'fixed-regression.sql').write_text('-- Fresh index, separate session, hstore already installed. Check plans and ordered IDs using oracle.py.\n'+'\n'.join(fixed)+'\n')
    for tag in ['old','new']:
        for kind,cmds in [('original',original[:-1]+[plan+x for x in q]+original[-1:]),('fixed',statements('fixed-regression.sql'))]:
            label=tag+'_'+kind
            raw=sql(label,tag,cmds+['DROP TABLE b02_k_only;'])
            (out/(label+'.txt')).write_text(raw)
            pp=plans(raw)
            n=sum('Bitmap Index Scan on b02_k_only_idx' in p for p in pp)
            st={'gin_plans':n}
            if kind=='original':
                actual=re.findall(r'\bactual = "([tf])"\t',raw)
                expected=re.findall(r'\bexpected = "([tf])"\t',raw)
                st.update(actual=actual,expected=expected)
                assert len(actual)==len(expected)==18 and [i for i in range(len(actual)) if actual[i]!=expected[i]]==[3] and n==0,st
                assert re.findall(r'\bid = "([0-9]+)"\t',raw)[:5]==list('12345')
            else:
                st.update(results=ids(raw),expected=[w for p,w in check])
                assert n==len(check) and st['results']==st['expected'],st
            info['stages'][label]=st
            print(label,st)
save('run.json',info)
