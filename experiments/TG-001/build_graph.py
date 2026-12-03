"""Build per-execution trace graphs from observed hook spans and EXPLAIN JSON.
Only stdlib. Resource targets named in EXPLAIN are NOT block-touch events.
"""
import argparse, json, re, pathlib

def build(directory):
    p=pathlib.Path(directory)
    raw=p.joinpath('server.log').read_text().splitlines()
    cases=json.loads(p.joinpath('results.json').read_text())
    graphs=[]
    for case in cases:
        name=case['case']; plan=json.loads(p.joinpath(f'plan_{name}.json').read_text())[0]
        spans=[]
        for line_no,line in enumerate(raw,1):
            if f'[plan_{name}]' in line and 'PGTRACEKG {' in line:
                s=json.loads(line.split('PGTRACEKG ',1)[1]); s['source_line']=line_no; spans.append(s)
        assert spans and len({s['backend_pid'] for s in spans})==1
        byid={s['span_id']:s for s in spans}
        assert len(byid)==len(spans)
        qid=plan['Query Identifier']
        top=[s for s in spans if s['parent_id']==0]
        assert [s['phase'] for s in sorted(top,key=lambda s:s['span_id'])]==['planner','executor_start','executor_run','executor_finish','executor_end']
        assert all(s['query_id']==qid for s in top)
        for s in spans:
            assert s['clock_ok'] and s['end_ns']>=s['start_ns'] and s['cpu_ns']>=0
            if s['parent_id']:
                parent=byid[s['parent_id']]
                assert parent['start_ns']<=s['start_ns']<=s['end_ns']<=parent['end_ns']
        origin=min(s['start_ns'] for s in spans)
        nodes=[{'id':'root','kind':'execution','label':name}]; edges=[]
        def edge(a,b,typ,**kw):edges.append({'from':a,'to':b,'kind':typ,**kw})
        for s in sorted(spans,key=lambda s:s['span_id']):
            sid=f"s{s['span_id']}"; parent=f"s{s['parent_id']}" if s['parent_id'] else 'root'
            nodes.append({'id':sid,'kind':'span','label':s['phase'],'query_id':str(s['query_id']),
                          'backend_pid':s['backend_pid'],'start_offset_ns':s['start_ns']-origin,
                          'end_offset_ns':s['end_ns']-origin,'wall_ns':s['end_ns']-s['start_ns'],
                          'cpu_ns':s['cpu_ns'],'rows':None if s['rows']<0 else s['rows'],
                          'counters':{k:s[k] for k in ('shared_hits','shared_reads','shared_dirtied','shared_written','temp_reads','temp_writes','wal_records','wal_fpi','wal_bytes')},
                          'evidence':{'file':'server.log','line':s['source_line']},'inclusive':True})
            edge(parent,sid,'observed_nesting' if s['parent_id'] else 'execution_phase')
        run=next(s for s in top if s['phase']=='executor_run')
        def walk(n,path,parent=None):
            nid='p'+'.'.join(map(str,path)); pointer='/0/Plan'+''.join('/Plans/'+str(x) for x in path[1:]);
            metrics={k:v for k,v in n.items() if k!='Plans'}
            nodes.append({'id':nid,'kind':'plan_node','label':n['Node Type'],'metrics':metrics,'evidence':{'file':f'plan_{name}.json','json_pointer':pointer},'note':'EXPLAIN aggregated statistics; not a per-invocation span'})
            edge(parent or f"s{run['span_id']}",nid,'plan_child' if parent else 'same_execution_plan')
            for key,kind in [('Relation Name','relation'),('Index Name','index')]:
                if key in n:
                    label=n[key]; rid=f"{kind}:{n.get('Schema','?')}.{label}"
                    if not any(x['id']==rid for x in nodes):nodes.append({'id':rid,'kind':kind,'label':label})
                    edge(nid,rid,'plan_named_target',evidence='EXPLAIN, not an individual physical touch')
            for i,x in enumerate(n.get('Plans',[])):walk(x,path+[i],nid)
        walk(plan['Plan'],[0]); ids={n['id'] for n in nodes}; assert all(e['from'] in ids and e['to'] in ids for e in edges)
        graph={'schema':'pgtracekg.demo.v0','case':name,'query':p.joinpath(name+'.sql').read_text().strip(),
               'source_snapshot':'f03a0f8 (developer kit manifest; PostgreSQL 20devel)',
               'kit_sha256':'4b784e158eaced17683a6f4c294505b0d2d6cc6fafc7b93ccb3ed59d4e6705b9',
               'query_identifier':str(qid),'plan_summary':{k:v for k,v in plan.items() if k!='Plan'},
               'nodes':nodes,'edges':edges,'semantic_control':case['semantic_control'],
               'oracle_evidence':[f'oracle_plain_{name}.txt',f'oracle_trace_{name}.txt'],
               'scope':{'single_backend':True,'explain_analyze':True,'jit':False,'parallel':False,'synthetic_data':True,'complete_function_trace':False,'error_span_coverage':False}}
        graphs.append(graph)
    return graphs
if __name__=='__main__':
    a=argparse.ArgumentParser(); a.add_argument('directory'); a.add_argument('--out',required=True); args=a.parse_args()
    graphs=build(args.directory)
    pathlib.Path(args.out).write_text(''.join(json.dumps(g,ensure_ascii=False,separators=(',',':'))+'\n' for g in graphs))
    for g in graphs:print(g['case'], 'nodes',len(g['nodes']),'edges',len(g['edges']),'spans',sum(n['kind']=='span' for n in g['nodes']))
