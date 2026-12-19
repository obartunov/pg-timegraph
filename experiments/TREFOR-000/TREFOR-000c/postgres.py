"""Two runs of the same PostgreSQL operation, observed across a caught ERROR."""
import ast, json, os, re, shutil, subprocess as sp, sys, tempfile
from pathlib import Path
from single import single_lines
if not __debug__: raise SystemExit('Run without -O')
base=Path(__file__).resolve().parent
root=base/'hstore_trefor'
out=base/'evidence'
pgconfig=Path(shutil.which(sys.argv[1] if len(sys.argv)>1 else 'pg_config')).resolve()
env=dict(os.environ,LC_ALL='C')
def config(key,pg=pgconfig):
    return sp.check_output([pg,'--'+key],env=env,text=True).strip()
# Isolate exactly the decoder from the original test, without running its main.
mod=ast.parse((base/'TREFOR-000b/check.py').read_text())
decoder=next(f for f in mod.body if isinstance(f,ast.FunctionDef) and f.name=='stack_decoder')
ns={}
exec(compile(ast.Module(body=[decoder],type_ignores=[]),'000b.decoder','exec'),ns)
def evaluate(events,show_abort):
    rows=[]
    for event in events:
        if not event.startswith('OBS '):continue
        tag,use,aid,kind,*value=event.split()
        if kind=='abort' and not show_abort:continue
        rows.append(['r',str(len(rows)+1),use,aid,kind,value[0] if value else '-', '-'])
    malformed,answer=ns['stack_decoder'](rows,show_abort)
    return dict(malformed=malformed,attribution=list(answer))
with tempfile.TemporaryDirectory(prefix='trf000c-') as tmp:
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
    sp.run(['make','-s','-j4','PG_CONFIG='+str(pgconfig),'TRACE=1'],cwd=build,env=env,check=True)
    shutil.copy2(build/'pg/hstore.so',lib/'hstore.so')
    db=work/'data'
    sp.run([prefix/'bin'/'initdb','-D',db,'--no-locale','-E','UTF8','--no-sync','--auth=trust'],
           env=env,cwd=work,stdout=sp.DEVNULL,check=True)
    def sql(commands):
        run=sp.run([prefix/'bin'/'postgres','--single','-D',db,'postgres'],
                   input=commands,text=True,cwd=work,capture_output=True,env=env)
        if run.returncode or re.search(r'(?:FATAL|PANIC|ERROR):',run.stderr):
            raise RuntimeError(run.stderr[-3500:])
        return run.stdout,run.stderr
    sql(single_lines((base/'experiment.sql').read_text()))
    views=[];summary={'version':config('version')}
    for before in (True,False):
        label='before' if before else 'after'
        body=(base/'case.sql').read_text().replace('run_case(true)','run_case('+str(before).lower()+')')
        stdout,log=sql(body)
        events=re.findall(r'(?:LOG|DEBUG):\s+((?:OBS |TRF use=)[^\n]*)',log)
        assert events.count('OBS X 2 abort 2')==1
        assert any(e.startswith('TRF use=_decide_contains ') and 'res=1 recheck=1' in e for e in events)
        assert events.count('OBS W 3 hit {1}')==1
        assert (events.index('OBS W 3 hit {1}')<events.index('OBS X 2 abort 2'))==before
        views.append([e for e in events if ' abort ' not in e])
        (out/(label+'.txt')).write_text('\n'.join(events)+'\n')
        check=sql('SELECT count(*) AS survived FROM audit;\n')[0]
        counts=[int(re.search(r'survived = "(\d+)"',s).group(1)) for s in (stdout,check)]
        assert counts==[int(not before)]*2
        old=evaluate(events,False)
        new=evaluate(events,True)
        assert old==dict(malformed=True,attribution=['B'])
        assert new==dict(malformed=False,attribution=['B' if before else 'A'])
        summary[label]=dict(without_abort=old,with_abort=new,rows_after_commit=counts[1])
    # Keep the inner recovery visible but change the outer outcome.
    # The final loop iteration used run_case(false), followed by COMMIT.
    alt,log=sql(body.replace('COMMIT;', 'ROLLBACK;'))
    rolled=re.findall(r'(?:LOG|DEBUG):\s+((?:OBS |TRF use=)[^\n]*)',log)
    assert rolled==events
    assert 'survived = "1"' in alt
    assert 'survived = "0"' in sql('SELECT count(*) AS survived FROM audit;\n')[0]
    (out/'outer_rollback.txt').write_text('\n'.join(rolled)+'\n')
    summary['outer_rollback']=dict(same_OBS_TRF_as_after_including_abort=True,rows_inside=1,rows_after_rollback=0)
    assert views[0]==views[1]
    summary['identical_after_projection']=True
    summary['projected_events']=len(views[0])
    (out/'projection.txt').write_text('\n'.join(views[0])+'\n')
    (out/'postgres.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(summary)
