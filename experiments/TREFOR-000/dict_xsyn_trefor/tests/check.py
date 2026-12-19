"""PGXS + private, socket-free PostgreSQL backend. No system installation."""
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

def lex(word):
    return "SELECT ts_lexize('xsyn','" + word + "');"

names = ['MATCHORIG','MATCHSYNONYMS','KEEPORIG','KEEPSYNONYMS']
def options(bits, rules='xsyn_sample', last=False):
    items = [k+'='+str(v).lower() for k,v in zip(names,bits)]
    items.insert(4 if last else 0,"RULES='"+rules+"'")
    return "ALTER TEXT SEARCH DICTIONARY xsyn ("+', '.join(items)+");"

# Disjoint keys, tabs, leading blanks, trailing comment, long group, UTF-8.
groups = [['supernova','sn','sne','1987a'], ['галактика','туманность','звезда'],
          ['solo'], ['αβ','γδ'], ['long']+['k%02d'%i for i in range(40)]]
fixtures = '# header\n\n' + ''.join('   '+'\t'.join(g)+'   # ignore\n' for g in groups)
words = ['SUPERNOVA','sn','sne','1987a','grb','', 'галактика','туманность','звезда',
         'solo','αβ','γδ','long','k00','k16','k39','k40','ignore','#','sN','not a word']
def answer(w,bits):
    mo,ms,ko,ks=bits
    for g in groups:
        if w.lower() in (g[:1] if mo else []) + (g[1:] if ms else []):
            return '{'+','.join((g[:1] if ko else [])+(g[1:] if ks else []))+'}'
    return None

upstream = [s for s in (root/'sql/dict_xsyn.sql').read_text().splitlines()
            if s.strip() and not s.startswith('--')]
expected = [s.strip() or None for s in re.findall(r'(?m)^-+\n([^\n]*)\n\(1 row\)',(root/'expected/dict_xsyn.out').read_text())]
assert len(expected)==21 and sum(s.startswith('SELECT ') for s in upstream)==21
matrix=[]; oracle=[]; cases=[]
for bits in itertools.product([False,True],repeat=4):
    for last in [False,True]:
        matrix.append(options(bits, 'xsyn_trf_cases', last))
        for w in words:
            matrix.append(lex(w))
            oracle.append(answer(w,bits))
            cases.append([''.join(str(int(b)) for b in bits),'last' if last else 'first',w])
errors = ["SET log_error_verbosity='verbose';"]
for i,param in enumerate(['badoption=true','MATCHORIG=nonsense',"rules='xsyn_no_file_000a'"]):
    errors += [f'CREATE TEXT SEARCH DICTIONARY bad{i} (TEMPLATE=xsyn_template, {param});',
               f"SELECT ts_lexize('bad{i}','x');"]
errors += [lex('supernova')]
def values(output):
    parts=output.split('1: ts_lexize\t')
    return [m.group(1) if (m:=re.search(r'1: ts_lexize = "(.*?)"\t',part)) else None
            for part in parts[1:]]

def check(got,want,label):
    assert len(got)==len(want),(label,len(got),len(want))
    for i,(a,b) in enumerate(zip(got,want)):
        assert a==b, (label,i,cases[i] if label=='matrix' else '',a,b)

out = root/'evidence'
out.mkdir(exist_ok=True)
target = config('version')
print(target,flush=True)
summary={'version':target,'variants':{},'options':names,'words':len(words)}
with tempfile.TemporaryDirectory(prefix='xsyn-') as tmp:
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
    for f in ['dict_xsyn.control','dict_xsyn--1.0.sql']:
        shutil.copy2(root/f,share/'extension'/f)
    shutil.copy2(root/'xsyn_sample.rules',share/'tsearch_data')
    (share/'tsearch_data'/'xsyn_trf_cases.rules').write_text(fixtures)
    build=work/'build'
    shutil.copytree(root,build,ignore=shutil.ignore_patterns('*.o','*.so','*.bc','evidence','.git'))
    def sql(commands, negative=False):
        run=sp.run([prefix/'bin'/'postgres','--single','-D',db,'postgres'],
                   input='\n'.join(commands)+'\n',text=True,cwd=work,capture_output=True,env=env)
        if run.returncode or re.search('FATAL:|PANIC:',run.stderr) or ('ERROR:' in run.stderr and not negative):
            raise RuntimeError(run.stderr[-3000:])
        return run.stdout,run.stderr
    variants={'original':'original/dict_xsyn.c','native':'generated/native.c',
              'adapted':'generated/dict_xsyn.c','trace':'generated/dict_xsyn.c'}
    for variant,source in variants.items():
        cmd=['make','-s','PG_CONFIG='+str(pgconfig),'SOURCE='+source,
             'TRACE='+str(int(variant=='trace')),'PG_CFLAGS=-Werror']
        sp.run(cmd+['clean'],cwd=build,env=env,check=True)
        sp.run(cmd+['all'],cwd=build,env=env,check=True)
        shutil.copy2(build/'dict_xsyn.so',lib/'dict_xsyn.so')
        db=work/variant
        sp.run([prefix/'bin'/'initdb','-D',db,'--no-locale','-E','UTF8','--no-sync','--auth=trust'],
               env=env,cwd=work,stdout=sp.DEVNULL,check=True)
        raw,log=sql(upstream)
        check(values(raw),expected,'upstream')
        before,log=sql([lex('sn'),lex('supernova')])
        check(values(before),['{}','{}'],'previous settings')
        raw,log=sql(matrix)
        actual=values(raw)
        check(actual,oracle,'matrix')
        raw,log=sql(errors,True)
        states=re.findall(r'ERROR:\s+([A-Z0-9]{5}):',log)
        check(states,['22023','42601','F0000'],'SQLSTATE')
        check(values(raw),[answer('supernova',[True]*4)],'after errors')
        pipeline=(root/'tests/pipeline.sql').read_text().splitlines()
        raw,log=sql(pipeline)
        vectors=re.findall(r'pipeline = "(.*?)"\t',raw)
        check(vectors,["'grb':2 'sn':1", "'grb':2", "'1987a':1 'grb':2 'sn':1 'sne':1 'supernova':1"],'pipeline')
        report=dict(upstream=len(expected),matrix=len(actual),states=states,pipeline=vectors)
        if variant=='original':
            reference=actual
        else:
            check(actual,reference,'original')
        if variant=='trace':
            # Capture just one lexical call after warming up the dictionary.
            for label,bits,word in [('miss',[1,0,0,0],'sn'),('empty',[1,1,0,0],'sn'),
                                    ('full',[1,1,1,1],'sn')]:
                setup=options(list(map(bool,bits)))
                raw,log=sql([setup,lex('supernova'),"SET log_min_messages=debug1;",lex(word)])
                check(values(raw),[answer('supernova',bits),answer(word,bits)],label)
                trace=re.findall(r'TREFOR ([+-] _\w+)',log)
                stack=[]
                for event in trace:
                    if event.startswith('+'): stack.append(event[2:])
                    else: assert stack.pop()==event[2:]
                assert not stack and trace[:2]==['+ _lex_lookup','- _lex_lookup']
                assert trace.count('+ _lex_emit_append')=={'miss':0,'empty':0,'full':4}[label]
                assert ('+ _lex_emit_finish' in trace)==(label!='miss')
                (out/(label+'.txt')).write_text(setup+'\n'+lex(word)+'\n'+str(values(raw)[-1] or 'NULL')+'\n'+'\n'.join(trace)+'\n')
        summary['variants'][variant]=report
        print(variant,report,flush=True)
    (out/'results.json').write_text(json.dumps(summary,indent=2)+'\n')
    (out/'matrix.tsv').write_text('flags\trules\tword\tresult\n'+''.join(
        '\t'.join(case+[res if res is not None else 'NULL'])+'\n' for case,res in zip(cases,reference)))
