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

import hashlib

def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()

native=(root/'generated/native.c').read_text()
assert native.count('*recheck = true;')==1
def unchecked(s):
    return s.replace('*recheck = true;', '*recheck = false;')
pair=native[:native.index('        if (HSTORE_VALISNULL')] + (base/'pair.inc').read_text()+native[native.index('entries[2 * i + 1]'):]
sources={'split_check':native,'split_skip':unchecked(native),'pair_check':pair,'pair_skip':unchecked(pair)}
def consistent(src):
    return src[src.index('PG_FUNCTION_INFO_V1(gin_consistent_hstore)'):]
for action in ('check','skip'):
    assert consistent(sources['split_'+action])==consistent(sources['pair_'+action])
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
    "ANALYZE twins;", "ANALYZE corpus;"]
def read_twins():
    q="SELECT encode(convert_to(json_build_array(id,qid,hstore_to_json(h))::text,'UTF8'),'hex') AS answer FROM twins ORDER BY id;"
    return [json.loads(bytes.fromhex(t)) for t in ids(sql([q])[0])]
def run_twins(label,indexed):
    cmds=['SET enable_seqscan=off;' if indexed else 'SET enable_bitmapscan=off;']
    for i,p in enumerate(qpred):
        stmt=aggregate(p+(f' AND qid={i}' if i else ''),'twins')
        cmds.extend([plan+stmt,stmt])
    raw,_=sql(cmds)
    pp=plans(raw)
    target='Bitmap Index Scan on twins_gin' if indexed else 'Seq Scan on twins'
    assert sum(target in line for line in pp)==len(qpred)==len(ids(raw)),(label,pp[:10])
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

old={}; tests={}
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
    for tag in ('split_check','split_skip','pair_check','pair_skip'):
        print('testing',tag,flush=True)
        make_library(tag)
        db=work/tag
        sp.run([prefix/'bin'/'initdb','-D',db,'--no-locale','-E','UTF8','--no-sync','--auth=trust'],
               env=env,cwd=work,stdout=sp.DEVNULL,check=True)
        sql(['CREATE EXTENSION hstore;']+commands+more)
        if tag=='split_check':
            old['seq']=matrix(False)
            tests['seq']=run_twins('seq',False)
            original=read_twins()
            assert len(original)==254 and tests['seq'][0]=='{'+','.join(map(str,range(2,256)))+'}'
            assert all(tests['seq'][i]=='{'+str(2*i)+'}' for i in range(1,128))
            (out/'twins.json').write_text(json.dumps(original,ensure_ascii=False,indent=1)+'\n')
        else:
            assert original==read_twins() and matrix(False)==old['seq']
        old[tag]=matrix(True)
        tests[tag]=run_twins(tag,True)
    db=work/'split_check'
    make_library('split_check')
    sql(["CREATE TABLE history(id int,h hstore);",
         "INSERT INTO history VALUES(1,'a=>1,b=>2');",
         "CREATE INDEX history_gin ON history USING gin(h gin_hstore_ops) WITH (fastupdate=off);"])
    history=[]
    def snapshot(stage,format_id):
        state=ids(sql(["SELECT ARRAY['history_gin'::regclass::oid,pg_relation_filenode('history_gin'::regclass)] AS answer;"])[0])[0]
        oid,node=map(int,state[1:-1].split(','))
        sample=dict(stage=stage,reader=format_id,index_oid=oid,relfilenode=node)
        for label,pred in [('contains',"h @> 'a=>1'"),('key',"h ? 'a'")]:
            query=aggregate(pred,'history')
            for kind,setting,expected in [('seq','enable_bitmapscan','Seq Scan on history'),('gin','enable_seqscan','Bitmap Index Scan on history_gin')]:
                raw=sql(['SET '+setting+'=off;',plan+query,query])[0]
                pp=plans(raw)
                assert any(expected in x for x in pp) and not any('lossy=' in x for x in pp)
                sample[label+'_'+kind]=ids(raw)[0]
                sample[label+'_'+kind+'_plan']=pp
        history.append(sample)
        assert sample['key_gin']==sample['key_seq']==sample['contains_seq']
    snapshot('built_split','split_check')
    # Negative control only in the throwaway cluster. Keep recheck enabled.
    # Same heap, index OID, library and backend settings across the two probes.
    db=work/'split_check'
    make_library('pair_check')
    snapshot('read_split_with_pair','pair_check')
    sql(["INSERT INTO history SELECT 2,h FROM history WHERE id=1;"])
    snapshot('added_copy_with_pair','pair_check')
    make_library('split_check')
    snapshot('read_mixed_with_split','split_check')
    make_library('pair_check')
    sql(["REINDEX INDEX history_gin;"])
    snapshot('rebuilt_pair','pair_check')
    assert len({x['index_oid'] for x in history})==1
    assert len({x['relfilenode'] for x in history[:-1]})==1
    assert history[-1]['relfilenode']!=history[0]['relfilenode']
    assert [x['contains_seq'] for x in history]==['{1}','{1}','{1,2}','{1,2}','{1,2}']
    assert [x['contains_gin'] for x in history]==['{1}','{}','{2}','{1}','{1,2}']
    (out/'history.json').write_text(json.dumps(history,indent=2)+'\n')
    assert run_twins('mixed_seq' ,False)==tests['seq']
    tests['mixed']=run_twins('mixed',True)
    sql(['REINDEX INDEX twins_gin;'])
    tests['rebuilt']=run_twins('rebuilt',True)
for tag in tests:
    summary['cases'][tag]=dict(twins=compare(tests['seq'],tests[tag]))
    if tag in old: summary['cases'][tag]['corpus']=compare(old['seq'],old[tag])
table('corpus.tsv',predicates,old)
table('twins.tsv',qpred,tests)
summary['old_no_difference']=[p for i,p in enumerate(qpred) if old['seq'][i]==old['split_skip'][i]]
for tag in ('split_check','pair_check','pair_skip','rebuilt'):
    assert tests[tag]==tests['seq']
    if tag in old: assert old[tag]==old['seq']
assert summary['cases']['split_skip']['corpus']==dict(different=124,extra=2213,missing=0)
assert len(summary['old_no_difference'])==4
assert summary['cases']['split_skip']['twins']==dict(different=127,extra=127,missing=0)
assert summary['cases']['mixed']['twins']==dict(different=127,extra=0,missing=127)
(out/'results.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(summary['cases'],indent=1))
