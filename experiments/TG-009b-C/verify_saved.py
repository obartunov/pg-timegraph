"""Verify saved observations; this does not execute SQL or native capture."""
import json, pathlib, re
E=pathlib.Path(__file__).parent
P=E/'results'
def load(p): return json.loads(p.read_text())
r=load(P/'mvcc-wal.json')
assert len(r['trials'])==4
for t in r['trials']:
    assert t['before']['v']=='10'
    commit=t['terminal']=='COMMIT'; rc=t['isolation']=='READ COMMITTED'
    assert t['after']['v']==('20' if commit and rc else '10')
    assert t['fresh']['v']==('20' if commit else '10')
    assert t['before']['reader_xid'] is None and t['after']['reader_xid'] is None
    wal=(P/(t['case']+'.wal.txt')).read_text()
    assert re.search(r'rmgr:\s+Heap\s+.*desc:\s+(?:HOT_)?UPDATE\b',wal)
    assert re.search(r'rmgr:\s+Transaction\s+.*desc:\s+'+('COMMIT' if commit else 'ABORT')+r'\b',wal)
    assert all(int(x)==int(t['writer_xid']) for x in re.findall(r'tx:\s+(\d+)',wal))
for base,has_bool in ((P,False),(P/'return-values',True)):
    for iso in ('read-committed','repeatable-read'):
        records=[]
        for terminal in ('commit','rollback'):
            r=load(base/(iso+'-'+terminal+'.frida.json'))
            assert r['status']==('committed' if terminal=='commit' else 'aborted')
            assert r['before']['observed']['v']=='10'
            assert r['after']['observed']['v']==('20' if terminal=='commit' and iso=='read-committed' else '10')
            for phase in ('before','after'):
                t=r[phase]['trace']; assert t['lost']==t['clock_errors']==0
                assert t['seq']==len(t['rows']); stack=[]
                for j,row in enumerate(t['rows'],1):
                    seq,ns,kind,i,pair,ret,tid=row[:7]; assert seq==j
                    if kind=='enter': stack.append((seq,i,tid))
                    else: assert stack.pop()==(pair,i,tid)
                    if has_bool:
                        if kind=='exit' and i in (2,3,4): assert row[7] in (0,1)
                        else: assert row[7] is None
                assert not stack
            records.append(r['after']['trace']['rows'])
        a,b=records
        norm=lambda rs:[r[:1]+r[2:6] for r in rs]
        assert norm(a)==norm(b)
        assert len(a)==(26 if iso=='read-committed' else 16)
        if has_bool:
            enriched=lambda rs:[r[:1]+r[2:6]+r[7:] for r in rs]
            assert (enriched(a)==enriched(b))==(iso=='repeatable-read')
            outcome=lambda rs:[r[7] for r in rs if r[2]=='exit' and r[3]==2]
            assert outcome(a)==([0,1] if iso=='read-committed' else [1,0]) and outcome(b)==[1,0]
print('PASS: 4 SQL/WAL cases, 8 traced cases, 16 complete capture windows, exact normalized collisions, return refinement')
