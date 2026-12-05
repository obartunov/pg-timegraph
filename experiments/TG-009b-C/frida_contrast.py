"""Independent read-side native projection on the exact baseline, local synthetic lab."""
import collections, csv, hashlib, json, os, pathlib
import frida
from pqlab import Connection
from mvcc_wal import read

E=pathlib.Path(__file__).resolve().parent
PGKG=E.parent/'TG-003'
O=pathlib.Path(os.environ['TG_C_OUT'])
P=pathlib.Path(os.environ['TG_C_BIN'])/'postgres'
G=json.loads((PGKG/'pgkg.json').read_text())
assert hashlib.sha256(P.read_bytes()).hexdigest()==G['binary_sha256']
names=['GetTransactionSnapshot','GetSnapshotData','HeapTupleSatisfiesMVCC','XidInMVCCSnapshot','TransactionIdDidCommit']
symbols=list(csv.DictReader((PGKG/'compiled-symbols.tsv').open(),delimiter='\t'))
hooks=[]; anchors=[]
for i,n in enumerate(names):
    sym=[s for s in symbols if s['symbol']==n and int(s['size'])>=16]
    assert len(sym)==1,(n,sym)
    nodes=[(j,G['files'][v[0]],v[1]) for j,v in enumerate(G['nodes']) if v[4]==n]
    assert len(nodes)==1,(n,nodes)
    hooks.append(dict(id=i,name=n,offset='0x'+sym[0]['address_hex']))
    anchors.append(dict(name=n,node_id=nodes[0][0],file=nodes[0][1],line=nodes[0][2]))

def capture(api,c):
    api.start(60000)
    observed=read(c)
    t=api.stop()
    assert not t['lost'] and not t['clock_errors']
    assert t['seq']==len(t['rows'])
    stack=[]
    for row in t['rows']:
        seq,stamp,kind,i,pair,ret,tid=row[:7]
        if len(row)==8:
            if kind=='exit' and names[i] in names[2:]: assert row[7] in (0,1)
            else: assert row[7] is None
        if kind=='enter': stack.append((seq,i,tid))
        else: assert stack.pop()==(pair,i,tid)
    assert not stack
    assert len(t['rows'])>0
    return dict(observed=observed,trace=t)

trials=[]
for isolation in ('READ COMMITTED','REPEATABLE READ'):
    for terminal in ('COMMIT','ROLLBACK'):
        name=isolation.lower().replace(' ','-')+'-'+terminal.lower()
        with Connection() as a, Connection() as b, Connection() as c:
            for conn in (a,b,c): conn.execute('SET statement_timeout=5000')
            c.execute('TRUNCATE tg_c_row')
            c.execute('INSERT INTO tg_c_row VALUES(1,10)')
            # Cache metadata before the measured transaction, same warmup per case.
            b.execute('SET enable_indexscan=off')
            b.execute('SET enable_bitmapscan=off')
            read(b)
            a.execute('BEGIN')
            xid=a.execute('UPDATE tg_c_row SET v=20 WHERE id=1 RETURNING pg_current_xact_id()::text').scalar()
            s=frida.attach(b.pid)
            script=None
            try:
                script=s.create_script(pathlib.Path(os.environ.get('TG_C_CAPTURE',str(E.parent/'TG-007'/'capture.js'))).read_text());script.load(); api=script.exports_sync
                info=api.setup(hooks)
                assert info['installed']==list(range(len(hooks))) and not info['failed']
                b.execute('BEGIN ISOLATION LEVEL '+isolation)
                before=capture(api,b)
                a.execute(terminal)
                after=capture(api,b)
                b.execute('COMMIT')
                assert before['observed']['v']=='10'
                assert after['observed']['v']==('20' if terminal=='COMMIT' and isolation=='READ COMMITTED' else '10')
                api.cleanup()
            finally:
                if script is not None: script.unload()
                s.detach()
            assert b.execute('SELECT 1').scalar()=='1'
            status=c.execute('SELECT pg_xact_status($1::xid8)',(xid,)).scalar()
            assert status==('committed' if terminal=='COMMIT' else 'aborted')
            rec=dict(case=name,xid=xid,status=status,reader_pid=b.pid,before=before,after=after)
            (O/(name+'.frida.json')).write_text(json.dumps(rec,indent=2)+'\n')
            trials.append(rec)

def projection(t, selected):
    return [(r[2],names[r[3]]) for r in t['after']['trace']['rows'] if names[r[3]] in selected]
contrasts=[]
for selected in ([names[2]],names[:3],names):
    for i,a in enumerate(trials):
        for b in trials[i+1:]:
            pa,pb=projection(a,selected),projection(b,selected)
            if pa==pb:
                contrasts.append(dict(projection=selected,cases=[a['case'],b['case']],events=len(pa),values=[a['after']['observed']['v'],b['after']['observed']['v']],writer_status=[a['status'],b['status']]))
summary=dict(binary_sha256=G['binary_sha256'],frida=frida.__version__,uid=os.getuid(),hooks=hooks,anchors=anchors,contrasts=contrasts,cases=[dict(case=t['case'],before=t['before']['observed'],after=t['after']['observed'],status=t['status'],counts=dict(collections.Counter(names[r[3]] for r in t['after']['trace']['rows'] if r[2]=='enter'))) for t in trials])
(O/'frida-summary.json').write_text(json.dumps(summary,indent=2)+'\n')
print(json.dumps(summary,indent=2))
