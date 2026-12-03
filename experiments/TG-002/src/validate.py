from pathlib import Path
import json,re,subprocess,hashlib
D=Path('/mnt/data/timegraph-002'); E=D/'evidence'; src=Path('/tmp/pg-dev-kit/src'); pg=Path('/tmp/pg-dev-kit/install/bin/postgres')
log=E.joinpath('server.log').read_text(); lines=log.splitlines()
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def entries(app,marker):
    out=[]
    for i,line in enumerate(lines,1):
        if f'[{app}]' in line and f'{marker} ' in line:
            e=json.loads(line.split(f'{marker} ',1)[1]);e['raw_line']=i;out.append(e)
    return out
def addr(exe,off):
    a=subprocess.check_output(['addr2line','-f','-C','-e',str(exe),hex(off-1)],text=True).splitlines()
    return dict(function=a[0],source=a[1])
fixtures={'mixed':[10,None,7,-2], 'non_null':[10,7,-2],'all_null':[None,None], 'masked':[10,None,-10,None,7], 'same_state':[10,-10,None,7]}
records=[]; shapes={}; validated=0; divergence=0; total_events=0; total_dropped=0
for variant in ['good','mutant']:
    for case,values in fixtures.items():
        app=f'{variant}_{case}'
        es=entries(app,'TG_EVENT'); caps=entries(app,'TG_CAPTURE'); ss=entries(app,'PGTRACEKG');
        assert len(caps)==1 and caps[0]['events']==len(es) and caps[0]['dropped']==0
        assert len(es)==5*len(values) and [e['seq'] for e in es]==list(range(1,len(es)+1));
        assert all(a['ns']<=b['ns'] for a,b in zip(es,es[1:])); assert len({e['pid'] for e in es})==1
        agg=ss[:5]; assert [s['phase'] for s in agg]==['planner','executor_start','executor_run','executor_finish','executor_end']; assert len({s['query_id'] for s in agg})==1
        run=agg[2]; assert all(e['pid']==run['backend_pid'] and run['start_ns']<=e['ns']<=run['end_ns'] for e in es)
        assert all(s['clock_ok'] and s['start_ns']<=s['end_ns'] for s in agg)
        shape=[]; oracle_state=None; local_violations=[]; global_divergences=[]; steps=[]; prev_state=None
        edges=[]
        for i,x in enumerate(values):
            en,be,bx,tr,ex=es[5*i:5*i+5];
            assert [(v['kind'],v['function']) for v in [en,be,bx,tr,ex]]==[('enter','tg_step'),('enter','tg_step_body'),('exit','tg_step_body'),('transition','tg_step'),('exit','tg_step')]
            assert en['caller_module'].startswith('postgres: ')
            caller=addr(pg,en['caller_return_offset']); assert caller['function']=='ExecAggPlainTransByVal',caller
            wrapper=addr(D/(variant+'.so'),be['caller_return_offset']);assert wrapper['function']=='tg_step',wrapper
            en['resolved_caller']=caller; be['resolved_caller']=wrapper
            edges.extend([dict(kind='observed_call',caller=caller,callee='tg_step',event_seq=en['seq']),dict(kind='observed_call',caller=wrapper,callee='tg_step_body',event_seq=be['seq'])])
            state= None if tr['state_null'] else tr['state']; inp=None if tr['input_null'] else tr['input']; out=None if tr['result_null'] else tr['result']
            assert inp==x and state==prev_state
            local_expected=state if x is None else x if state is None else state+x
            oracle_state=oracle_state if x is None else x if oracle_state is None else oracle_state+x
            local_ok=(out==local_expected); global_ok=(out==oracle_state)
            if not local_ok: local_violations.append(i+1)
            if not global_ok: global_divergences.append(i+1)
            steps.append(dict(index=i+1,event_seq=tr['seq'],local_expected=local_expected,global_expected=oracle_state,observed=out,local_ok=local_ok,global_ok=global_ok))
            prev_state=out;shape.extend([(e['kind'],e['function']) for e in [en,be,bx,tr,ex]])
        actual=E.joinpath(app+'.out').read_text().splitlines()[1].split('|')
        parse=lambda v:None if v=='NULL' else int(v)
        native,derived=map(parse,actual)
        nonnull=[x for x in values if x is not None]; expected=sum(nonnull) if nonnull else None
        assert native==expected==oracle_state and derived==prev_state
        assert (derived==expected)==(len(values) not in global_divergences)
        if variant=='good':assert not local_violations and derived==expected
        else:assert bool(local_violations)==(case in ('mixed','all_null','masked'))
        validated+=1;divergence+=bool(local_violations);total_events+=len(es);total_dropped+=caps[0]['dropped'];shapes[(case,variant)]=shape
        query=D.joinpath('src',case+'.sql').read_text().splitlines()[1]
        record={'schema':'timegraph.feasibility.v1','trace_id':app,'build':{'postgres_sha256':sha(pg),'source_snapshot':'f03a0f8','numeric_c_sha256':sha(src/'src/backend/utils/adt/numeric.c'),'module_sha256':sha(D/(variant+'.so')),'source_file_sha256':sha(D/'src'/f'{variant}.c')},'fixture':values,'sql':query,'sql_sha256':hashlib.sha256(query.encode()).hexdigest(),'observations':{'events':es,'capture':caps[0],'phase_spans':agg,'observed_edges':edges,'native_result':native,'derived_result':derived},'labels_separate':{'variant':variant,'obligation':'INT4_SUM_TRANSITION','semantic_oracle':'independent Python nullable integer recurrence, bounded fixture; native SUM secondary control','local_violations':local_violations,'global_divergences':global_divergences,'first_violation':local_violations[0] if local_violations else None,'step_oracle':steps,'expected_result':expected,'sql_oracle_ok':derived==expected,'mutant_executed':variant=='mutant','mutation_site_executed':variant=='mutant' and None in values,'semantic_effect_observed':bool(local_violations),'final_effect_observed':derived!=expected},'limitations':['core-derived function in extension, not mutated core','only selected function probes','no timing/overhead baseline','normal returns only'],'raw_evidence':'evidence/server.log'}
        records.append(record)
for c in fixtures:assert shapes[c,'good']==shapes[c,'mutant']
with E.joinpath('corpus.jsonl').open('w') as f:
    for r in records:f.write(json.dumps(r,ensure_ascii=False)+'\n')
# Export real observed intervals to Chrome Trace Event JSON (Perfetto import format).
# No spans are synthesized across incomplete data. Relative times are per case.
for r in records:
    o=r['observations']; spans=o['phase_spans']; events=o['events']; t0=spans[0]['start_ns']; pid=events[0]['pid']; out=[]
    for s in spans:out.append(dict(name=s['phase'],cat='phase',ph='X',pid=pid,tid=1,ts=(s['start_ns']-t0)/1000,dur=(s['end_ns']-s['start_ns'])/1000,args={'query_id':str(s['query_id']),'raw_line':s['raw_line']}))
    stack=[]
    for e in events:
        t=(e['ns']-t0)/1000
        if e['kind']=='enter':stack.append(e)
        elif e['kind']=='exit':
            b=stack.pop();assert b['function']==e['function'];out.append(dict(name=e['function'],cat='function',ph='X',pid=pid,tid=2,ts=(b['ns']-t0)/1000,dur=(e['ns']-b['ns'])/1000,args={'seq':b['seq'],'raw_line':b['raw_line']}))
        else:out.append(dict(name='transition',cat='semantic',ph='i',s='t',pid=pid,tid=3,ts=t,args={k:v for k,v in e.items() if k not in ('pid','ns','kind','function')}))
    assert not stack
    E.joinpath(r['trace_id']+'.trace.json').write_text(json.dumps({'traceEvents':out,'displayTimeUnit':'ns'},indent=2))
# Join wait samples to the same real executor interval without inventing exact wait boundaries.
w=json.loads(E.joinpath('wait.json').read_text());p=entries('tg_lock_plain','PGTRACEKG');q=entries('tg_lock_waiter','PGTRACEKG');pr=[s for s in p if s['phase']=='executor_run'];qr=[s for s in q if s['phase']=='executor_run'];assert len(pr)==len(qr)==1;pr,qr=pr[0],qr[0]
cont=w['contended']; lock_samples=[s for s in cont['samples'] if s['observation']['wait_type']=='Lock']; assert len(lock_samples)==4
for s in lock_samples:
    a=s['observation'];assert a['pid']==qr['backend_pid'] and cont['holder_pid'] in a['blockers'] and a['wait_event']=='transactionid';assert qr['start_ns']<=s['start_ns']<=s['end_ns']<=qr['end_ns'];
    assert any(l['type']=='transactionid' and not l['granted'] for l in a['locks'])
assert pr['rows']==1 and qr['rows']==0 and cont['result']=='' and cont['final_balance']=='100'
wait_result=dict(plain_run=pr,contended_run=qr,observed_blocker_pid=cont['holder_pid'],wait_samples=lock_samples,first_last_observation_separation_min_ns=lock_samples[-1]['start_ns']-lock_samples[0]['end_ns'],scope='observations at sampled points; no proof of continuous wait between them',oracle='initial balance=90, plain returns100, conflicting committed value100 fails predicate; final100',epq='inferred, not directly observed')
E.joinpath('wait_validated.json').write_text(json.dumps(wait_result,indent=2))
# Perfetto trace uses observation windows, explicitly not measured lock spans.
t0=q[0]['start_ns']; out=[]
for s in q:out.append(dict(name=s['phase'],cat='phase',ph='X',pid=s['backend_pid'],tid=1,ts=(s['start_ns']-t0)/1000,dur=(s['end_ns']-s['start_ns'])/1000,args={'raw_line':s['raw_line']}))
for s in lock_samples:out.append(dict(name='transactionid wait observation window',cat='sample',ph='X',pid=qr['backend_pid'],tid=2,ts=(s['start_ns']-t0)/1000,dur=(s['end_ns']-s['start_ns'])/1000,args=s['observation']))
E.joinpath('lock_wait.trace.json').write_text(json.dumps({'traceEvents':out},indent=2))
summary=dict(validated_cases=validated,total_events=total_events,dropped_events=total_dropped,mutant_detected_cases=divergence,mutant_final_oracle_detected_cases=sum(not r['labels_separate']['sql_oracle_ok'] for r in records),paired_shape_identical=True,matched_source_calls=True,semantic_step_checks=sum(len(r['fixture']) for r in records),lock_samples=len(lock_samples),plain_executor_ms=(pr['end_ns']-pr['start_ns'])/1e6,wait_executor_ms=(qr['end_ns']-qr['start_ns'])/1e6,scope='limited lab evidence, not core mutation or full tracing coverage')
E.joinpath('validation.json').write_text(json.dumps(summary,indent=2));print(json.dumps(summary,indent=2))
