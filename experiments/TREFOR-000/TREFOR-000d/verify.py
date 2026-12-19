import os, json, re, shutil, subprocess as sp, sys, tempfile, itertools, csv
from pathlib import Path
from model import infer, Valid, Unknown, Malformed
if not __debug__: raise SystemExit('Run without -O')
base=Path(__file__).resolve().parent
root=base/'hstore_trefor'
out=base/'evidence'
out.mkdir(exist_ok=True)
pgconfig=Path(shutil.which(sys.argv[1] if len(sys.argv)>1 else 'pg_config')).resolve()
env=dict(os.environ,LC_ALL='C')
def config(key,pg=pgconfig):
    return sp.check_output([pg,'--'+key],env=env,text=True).strip()
def single_lines(sql):
    lines=[]
    inside=False
    for s in sql.splitlines():
        if s.startswith('--'): continue
        if inside: lines[-1]+=' '+s.strip()
        else: lines.append(s)
        if s.count('$$')%2: inside=not inside
    assert not inside
    return '\n'.join(lines)+'\n'
def field(text,label):
    values=re.findall(r'\b'+label+r' = "([^"]+)"\t\(typeid',text)
    assert len(values)==1,(label,text[-1600:])
    return values[0]
with tempfile.TemporaryDirectory(prefix='trf000d-') as tmp:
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
    saved=db
    db=work/'run'
    rows=[]; views={}; details={}
    for scenario,placement,end in itertools.product(['before','after','release','partial'],['base','A','B'],['COMMIT','ROLLBACK']):
        if db.exists(): shutil.rmtree(db)
        shutil.copytree(saved,db)
        name='-'.join((scenario,placement,end))
        body=f"""SET enable_seqscan=off;
SET log_min_messages=debug1;
SET log_error_verbosity=terse;
BEGIN;
SELECT pg_current_xact_id() AS outer_id;
SELECT run_case('{scenario}','{placement}');
{end};
SELECT currval('tickets') AS session_value;
"""
        stdout,log=sql(body)
        xid=int(field(stdout,'outer_id'))
        curr=int(field(stdout,'session_value'))
        assert curr==42
        events=re.findall(r'(?:LOG|DEBUG):\s+((?:OBS |TRF use=)[^\n]*)',log)
        assert any('TRF use=_decide_contains ' in e and 'res=1 recheck=1' in e for e in events)
        meta=re.findall(r'LOG:\s+META (\w+) (\d+) (\d+) (\d+) ([tf])',log)
        assert len(meta)==6,log
        points={key:(int(oid),int(file),int(last),called) for key,oid,file,last,called in meta}
        orig=points['initial']; now=points['before_next']; changed=points['after_next']
        assert orig[2:]==now[2:]==(42,'f') and changed==(*now[:2],42,'t')
        assert len({v[0] for v in points.values()})==1
        owner=('base' if now[1]==orig[1] else 'A' if now[1]==points['in_A'][1] else 'B')
        assert owner==('base' if placement=='B' and scenario=='after' else placement)
        verdict=infer(events,owner,end)
        assert isinstance(verdict,Valid),verdict
        facts=verdict.answer
        # Independently observe the committed state in a new single-user backend.
        probe=f"""SELECT pg_xact_status('{xid}'::xid8) AS outcome;
SELECT count(*) AS audit_rows, count(*) FILTER(WHERE ticket=42 AND matched=ARRAY[1]) AS good_rows FROM audit;
SELECT 'tickets'::regclass::oid AS seq_oid,pg_relation_filenode('tickets') AS final_file,last_value AS raw_last,is_called AS used FROM tickets;
SELECT nextval('tickets') AS next_ticket;
"""
        obs,_=sql(probe)
        assert field(obs,'outcome')==('committed' if end=='COMMIT' else 'aborted')
        row=int(field(obs,'audit_rows')); nxt=int(field(obs,'next_ticket'))
        after=int(field(obs,'final_file')); used=field(obs,'used')
        assert int(field(obs,'good_rows'))==row==facts['row'].answer
        assert int(field(obs,'seq_oid'))==orig[0] and int(field(obs,'raw_last'))==42
        assert (after==now[1])==(used=='t')==(nxt==43)
        assert nxt==facts['next'].answer, (name,nxt,verdict)
        basic=infer(events,None,end).answer['next']
        if isinstance(basic,Valid):assert basic.answer==nxt
        broken=infer([e for e in events if 'B_ABORT' not in e and 'B_RELEASE' not in e],owner,end)
        assert isinstance(broken,Malformed) and not hasattr(broken,'answer')
        if isinstance(basic,Unknown):assert not hasattr(basic,'answer')
        views[name]=events
        details[name]=dict(points=points,outer_status=field(obs,'outcome'),final_file=after,
                           is_called=used,observed_next=nxt,audit_rows=row,events=events)
        rows.append(dict(scenario=scenario,ddl=placement,outer=end,owner=owner,completed=facts['completed'],
                    audit_rows=row,currval=curr,last_value=42,is_called=used,nextval=nxt,
                    no_generation=type(basic).__name__))
    for scenario in ['before','after','release','partial']:
        group=[tuple(ev) for name,ev in views.items() if name.startswith(scenario+'-')]
        assert len(set(group))==1
        (out/(scenario+'.txt')).write_text('\n'.join(group[0])+'\n')
    assert details['before-A-COMMIT']['observed_next']==43
    assert details['before-B-COMMIT']['observed_next']==42
    assert len({x['points']['initial'] for x in details.values()})==1
    assert len({x['points']['before_next'] for k,x in details.items() if k in ('before-A-COMMIT','before-B-COMMIT')})==1
    # Indistinguishability for the no-generation view, verified over the enumerated corpus.
    for r in rows:
        possibilities={t['nextval'] for t in rows if (t['scenario'],t['outer'])==(r['scenario'],r['outer'])}
        assert (len(possibilities)>1)==(r['no_generation']=='Unknown')
    with (out/'results.tsv').open('w') as f:
        writer=csv.DictWriter(f,fieldnames=rows[0],delimiter='\t',lineterminator='\n')
        writer.writeheader();writer.writerows(rows)
    (out/'observations.json').write_text(json.dumps(details,indent=2)+'\n')
    check,_=sql(single_lines((base/'minimal.sql').read_text()))
    assert field(check,'ordinary_next')=='43' and field(check,'next_after_rewrite')=='42'
    assert field(check,'original_file')==field(check,'restored_file')!=field(check,'changed_file')
    print(config('version'),len(rows),'runs OK',sum(r['no_generation']=='Unknown' for r in rows),'ambiguous without owner')
    demo,_=sql(single_lines((base/'sequence_scope.sql').read_text()))
    for name,val in [('outer','43'),('inner','42')]:
        assert field(demo,name+'_ticket')==field(demo,name+'_curr')=='42'
        assert field(demo,name+'_rows')=='0'
        assert field(demo,name+'_used')==('t' if name=='outer' else 'f')
        assert field(demo,name+'_next')==val
    print('Both stand-alone SQL demonstrations OK')
