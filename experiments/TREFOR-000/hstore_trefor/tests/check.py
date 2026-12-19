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
root = Path(__file__).resolve().parents[1]
pgconfig = Path(shutil.which(sys.argv[1] if len(sys.argv)>1 else 'pg_config')).resolve()
env = dict(os.environ, LC_ALL='C')
def config(key, pg=pgconfig):
    return sp.check_output([pg,'--'+key],env=env,text=True).strip()

out=root/'evidence'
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
    if tag=='mutant':
        # Negative control: disable recheck at one and only one site.
        src=(root/'generated/native.c').read_text()
        assert src.count('*recheck = true;')==1
        (build/'bad.c').write_text(src.replace('*recheck = true;', '*recheck = false;'))
    file={'original':'original/hstore_gin.c','native':'generated/native.c',
          'trace':'generated/hstore_gin.c','mutant':'bad.c'}[tag]
    sp.run(['make','-s','-j4','PG_CONFIG='+str(pgconfig),'SOURCE='+file,
            'TRACE='+str(int(tag=='trace'))],cwd=build,env=env,check=True)
    shutil.copy2(build/'pg/hstore.so',lib/'hstore.so')

def aggregate(where,table='corpus'):
    return "SELECT coalesce(array_agg(id ORDER BY id),'{}') AS answer FROM "+table+' WHERE '+where+';'

demo=(root/'tests/demo.sql').read_text().splitlines()
def probe(tag):
    reports=[]
    for name,predicate in [('contains',"h @> 'a=>1'"),('all',"h ?& ARRAY['a','b']"),
                           ('one',"h ? 'a'"),('any',"h ?| ARRAY['a','c']")]:
        query=aggregate(predicate,'pair')
        raw,_=sql(['SET enable_bitmapscan=off;','SET enable_seqscan=on;',query])
        truth=ids(raw)
        raw,log=sql(['SET enable_seqscan=off;', 'SET log_min_messages=debug1;',
                    plan+'SELECT id FROM pair WHERE '+predicate+';'])
        pp=plans(raw)
        events=re.findall(r'TRF use=([^\n]+)',log)
        actual=ids(sql(['SET enable_seqscan=off;',query])[0])
        assert any('Bitmap Index Scan on pair_gin' in p for p in pp),pp
        assert truth==(['{1}'] if name=='contains' else ['{1,2}'])
        if name=='contains':
            assert ('Rows Removed by Index Recheck: 1' in '\n'.join(pp))==(tag!='mutant'),pp
            assert actual==(['{1,2}'] if tag=='mutant' else ['{1}'])
        else:
            assert actual==truth
        if tag=='trace':
            match={'contains':'strategy=7 n=2 res=1 recheck=1 check0=1 check1=1',
                   'all':'strategy=11 n=2 res=1 recheck=0 check0=1 check1=1',
                   'one':'strategy=9 n=1 res=1 recheck=0',
                   'any':'strategy=10 n=2 res=1 recheck=0'}[name]
            assert any(match in e for e in events),events
            if name=='all':assert '_decide_all_test body=_decide_contains_test' in events
            if name=='any':assert any('_decide_any body=_decide_one' in e for e in events)
        reports.append('\n'.join([predicate,'SeqScan '+truth[0], 'GIN '+actual[0]]+pp+
                         ['TRF use='+s for s in events]))
    (out/(tag+'.txt')).write_text('\n\n'.join(reports)+'\n')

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
commands=['CREATE TABLE corpus(id int, h hstore);',
          'INSERT INTO corpus VALUES '+','.join('('+str(i)+','+v+')' for i,v in enumerate(rows,1))+';',
          'CREATE INDEX corpus_gin ON corpus USING gin(h gin_hstore_ops) WITH (fastupdate=off);']
def sample(tag):
    text=(root/'pg/sql/hstore.sql').read_text().split('create index hidx on testhstore using gin (h);')[1]
    queries=[s for s in text.splitlines() if s.startswith('select count(*) from testhstore where')][:6]
    data=(root/'pg/data/hstore.data').resolve()
    setup=['CREATE TABLE testhstore (h hstore);',"COPY testhstore FROM '"+str(data).replace("'","''")+"';",
           'CREATE INDEX hidx ON testhstore USING gin(h);','SET enable_seqscan=off;']
    raw,_=sql(setup+[q for query in queries for q in (plan+query,query)])
    counts=[int(s) for s in re.findall(r'count = "(\d+)"\t',raw)]
    if tag!='mutant':
        assert counts==[1,15,2,194,337,42],counts
    assert len(counts)==6
    assert sum('Bitmap Index Scan on hidx' in p for p in plans(raw))==6
    return counts

def matrix(indexed):
    setting='SET enable_seqscan=off;' if indexed else 'SET enable_bitmapscan=off;'
    cmd=[setting]
    for pred in predicates:
        cmd.extend([plan+aggregate(pred),aggregate(pred)])
    raw,_=sql(cmd)
    label='Bitmap Index Scan on corpus_gin' if indexed else 'Seq Scan on corpus'
    count=sum(label in s for s in plans(raw))
    result=ids(raw)
    assert count==len(result)==len(predicates),(label,count,len(result))
    return result

summary={'version':version,'rows':len(rows),'predicates':len(predicates),'variants':{}}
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
    for tag in ['original','native','trace','mutant']:
        print('testing',tag,flush=True)
        make_library(tag)
        db=work/tag
        sp.run([prefix/'bin'/'initdb','-D',db,'--no-locale','-E','UTF8','--no-sync','--auth=trust'],
               env=env,cwd=work,stdout=sp.DEVNULL,check=True)
        sql(demo[:4])
        probe(tag)
        counts=sample(tag)
        sql(commands)
        seq=matrix(False)
        gin=matrix(True)
        if tag=='mutant':
            assert seq==baseline
            diffs=[(p,a,b) for p,a,b in zip(predicates,seq,gin) if a!=b]
            assert diffs and all(p.startswith('h @>') for p,a,b in diffs)
            def aset(val):
                return set(val[1:-1].split(',')) if val!='{}' else set()
            assert all(aset(a)<aset(b) for _,a,b in diffs)
            summary['negative_control']=dict(upstream_counts=counts, changed=len(diffs),
                contains=sum(p.startswith('h @>') for p in predicates),
                extra_rows=sum(len(aset(b)-aset(a)) for _,a,b in diffs))
            with (out/'negative.tsv').open('w') as f:
                w=csv.writer(f,delimiter='\t')
                w.writerow(['predicate','seq_ids','mutant_ids'])
                w.writerows(diffs)
            continue
        if tag=='original': baseline=seq
        assert gin==seq==baseline,[(p,s,g) for p,s,g in zip(predicates,seq,gin) if s!=g][:3]
        summary['variants'][tag]=dict(upstream_counts=counts,match=len(gin))
        if tag=='native':
            with (out/'matrix.tsv').open('w') as f:
                w=csv.writer(f,delimiter='\t')
                w.writerow(['predicate','seq_ids','gin_ids'])
                w.writerows(zip(predicates,seq,gin))
    # Read the original build's physical index through the new library.
    db=work/'original'
    make_library('native')
    assert matrix(True)==baseline
    summary['original_index_read_by_native']=len(baseline)
    (out/'results.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(summary)
