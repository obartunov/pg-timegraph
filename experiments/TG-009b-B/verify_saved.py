#!/usr/bin/env python3
"""Verify persisted evidence independently of a running backend."""
import csv,json,pathlib,sys
from read_journal import read,decode_native
O=pathlib.Path(sys.argv[1]) if len(sys.argv)>1 else pathlib.Path(__file__).parent/'results'
def j(n): return json.loads((O/n).read_text())
def ends(d): return [f for f in d['frames'] if f['kind']==2]
def term(d): return {f['tx']:f['kind'] for f in d['frames'] if f['kind'] in (4,5,6)}
def load(n): return read((O/n).read_bytes())
hooks=j('hooks.json'); byaddr={int(h['offset'],16):h['name'] for h in hooks}; byid={h['id']:h['name'] for h in hooks}
matched=j('matched.json'); d=load('matched-journal.bin'); ff=ends(d); assert len(ff)==len(matched)==12 and not d['open_capture'] and not d['unclosed_tx']; terms=term(d)
for r,f in zip(matched,ff):
    k=r['case']; n=f['native']; e=decode_native((O/(k+'.explicit.bin')).read_bytes()); fr=j(k+'.frida.json'); miss={'group_sort':4,'numeric':16}.get(k,0)
    assert e['events'][miss:]==n['events'],k
    assert n['count']==r['count'] and e['count']==r['explicit_count'] and not n['lost'] and not n['clock_errors'] and not n['open_spans'] and not n['mismatch'] and f['flags']==0 and terms[f['tx']]==(5 if k=='update' else 4)
    p=[(a,byaddr[b]) for a,b,c in n['events'] if b in byaddr]; q=[(1 if x[2]=='enter' else 2,byid[x[3]]) for x in fr['rows']]; off=2 if k=='numeric' else 0
    assert p==q[off:]
    p=[(byaddr[b],c) for a,b,c in n['events'] if a==1 and b in byaddr]; q=[(byid[x[3]],int(x[5][1],16)) for x in fr['rows'] if x[2]=='enter' and x[5][0]=='postgres']
    assert p==q[1 if k=='numeric' else 0:]
    assert not fr['lost'] and not fr['clock_errors']
ctrl=load('controls-journal.bin'); errs=[f for f in ctrl['frames'] if f['kind']==3]; assert len(errs)==1 and errs[0]['native']['open_spans']==5 and term(ctrl)[errs[0]['tx']]==5
ov=ends(load('overflow-journal.bin')); assert ov[0]['native']['lost']==24607 and ov[0]['native']['count']==5 and ov[1]['native']['lost']==0
assert [f['flags'] for f in ends(load('scope-negative.bin'))]==[1,2,0]
a,b=load('overlap-a.bin'),load('overlap-b.bin'); assert a['ident']!=b['ident'] and len(ends(a))==len(ends(b))==1
cr=load('crash-open.bin'); assert cr['open_capture'] and cr['unclosed_tx'] and j('scope-controls.json')['crash']['recovered_sum']==11
led=j('e2e-ledger.json'); d=load('e2e.bin'); e=ends(d); m={int(k,16):v for k,v in j('source-map.json').items()}; expected={'sum_null':'7','all_null':None,'empty_sum':None,'numeric':'2088.000','sum256':'32896'}
assert len(e)==len(led['rows'])==len(led['observations'])==100
for f,r,o in zip(e,led['rows'],led['observations']):
    n=f['native']; assert r['result']==expected[r['case']] and r['case']==o['case'] and f['tx']==o['tx'] and not n['lost'] and not n['clock_errors'] and not n['open_spans'] and not n['mismatch'] and not f['flags'] and term(d)[f['tx']]==4 and n['count']==o['event_count'] and sorted({m[a] for k,a,b in n['events']})==o['anchors']
assert len(list(csv.DictReader((O/'bench.csv').open())))==300
print('PASS: 12 matched executor suffixes, 12 Frida executor projections, controls, 100 oracle+graph observations, 300 timing rows; no full SQL scope claim')
