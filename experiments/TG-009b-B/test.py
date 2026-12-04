#!/usr/bin/env python3
"""Separate native-only, journal-only and Frida-only runs of one build; synthetic SQL only."""
from compare import *
from read_journal import read,decode_native
G=pathlib.Path(os.environ['TG009BB_LAB']); module=G/'journal.so'; J=G/'journal'; O=G/'results'
def load(c,mode=2,cap=65536):
    c.execute(f'SET tg009bb.mode={mode}'); c.execute(f'SET tg009bb.cap={cap}'); c.execute(f"LOAD '{module}'")
def journal(pid):
    p,=J.glob(f'{pid}-*.bin'); b=p.read_bytes(); return p,b,read(b)
def projected(n): return [(k,byaddr[f]) for k,f,r in n['events'] if f in byaddr],[(byaddr[f],r) for k,f,r in n['events'] if k==1 and f in byaddr]
def frida_proj(f): return [(1 if e[2]=='enter' else 2,hooks[e[3]]['name']) for e in f['rows']],[(hooks[e[3]]['name'],int(e[5][1],16)) for e in f['rows'] if e[2]=='enter' and e[5][0]=='postgres']
def capture_query(c,x):
    settings(c,x)
    if x['rollback']: c.execute('BEGIN')
    try: return query(c,x)
    finally:
        if x['rollback']: c.execute('ROLLBACK')

def main():
    native={}; fr={}; reports=[]; dump('hooks.json',hooks)
    with Connection() as c:
        for x in cases:
            settings(c,x)
            if x['rollback']: c.execute('BEGIN')
            try:
                start(c); query(c,x); raw=stop(c)
            finally:
                if x['rollback']: c.execute('ROLLBACK')
            n=decode_native(raw); assert not n['lost'] and not n['clock_errors'] and not n['open_spans'] and not n['mismatch']; native[x['name']]=n
            (O/(x['name']+'.explicit.bin')).write_bytes(raw)
    with Connection() as c:
        load(c); pid=c.pid
        for x in cases: capture_query(c,x)
    p,b,d=journal(pid); (O/'matched-journal.bin').write_bytes(b)
    end=[f for f in d['frames'] if f['kind']==2]; terms={f['tx']:f['kind'] for f in d['frames'] if f['kind'] in (4,5,6)}
    assert len(end)==len(cases) and not d['open_capture'] and not d['unclosed_tx']
    with Connection() as c:
        session=frida.attach(c.pid); script=None
        try:
            script=session.create_script((TG7/'capture.js').read_text()); script.load(); api=script.exports_sync
            info=api.setup(hooks); dump('attach.json',info); assert not info['failed']
            for x in cases:
                settings(c,x)
                if x['rollback']: c.execute('BEGIN')
                try: api.start(60000); query(c,x); f=api.stop()
                finally:
                    if x['rollback']: c.execute('ROLLBACK')
                assert not f['lost'] and not f['clock_errors']; fr[x['name']]=f; dump(x['name']+'.frida.json',f)
            api.cleanup()
        finally:
            if script is not None: script.unload()
            session.detach()
        assert c.execute('SELECT 1').scalar()=='1'
    for x,f in zip(cases,end):
        n=f['native']; name=x['name']; explicit=native[name]; proj=projected(n); ref=frida_proj(fr[name]);
        assert f['flags']==0 and terms[f['tx']]==(5 if x['rollback'] else 4) and n is not None and not n['lost'] and not n['clock_errors'] and not n['open_spans'] and not n['mismatch']
        rec=dict(case=name,tx=f['tx'],count=n['count'],explicit_count=explicit['count'],exact_native_equal=n['events']==explicit['events'],selected=len(proj[0]),frida_count=len(ref[0]),frida_order_equal=proj[0]==ref[0],frida_return_equal=proj[1]==ref[1]); reports.append(rec); print(rec,flush=True)
    dump('matched.json',reports)
    # A valid CRC does not imply semantic validity. Torn and corrupted frames must be rejected.
    for bad in (b[:-1],b[:-79],b[:79],b[:100]+bytes([b[100]^1])+b[101:]):
        try: read(bad); raise AssertionError('accepted corrupted journal')
        except ValueError: pass
    with Connection() as c:
        load(c); pid=c.pid
        c.execute('BEGIN'); c.execute('UPDATE tg007.t SET amount=amount+1 WHERE id=5'); assert c.execute('SELECT amount FROM tg007.t WHERE id=5').scalar()=='-4'; c.execute('ROLLBACK')
        assert c.execute('SELECT amount FROM tg007.t WHERE id=5').scalar()=='-5'
        try: c.execute('SELECT sum(1::numeric/(x-2)::numeric) FROM generate_series(1,3) x'); raise AssertionError('expected error')
        except PGError as e: assert e.sqlstate=='22012'
        assert c.execute(cases[-1]['sql']).scalar()=='8390656'
    _,b,d=journal(pid); (O/'controls-journal.bin').write_bytes(b); control=[f for f in d['frames'] if f['kind'] in (2,3)]; assert len(control)==5
    err=control[-2]; assert err['kind']==3 and err['native']['open_spans']>0 and err['native']['lost']==0 and control[-1]['kind']==2 and control[-1]['native']['open_spans']==0
    with Connection() as c:
        load(c,cap=5); pid=c.pid; assert c.execute(cases[-1]['sql']).scalar()=='8390656'; assert c.execute('SELECT 1').scalar()=='1'
    _,b,d=journal(pid); (O/'overflow-journal.bin').write_bytes(b); end=[f for f in d['frames'] if f['kind']==2]; assert len(end)==2 and end[0]['native']['count']==5 and end[0]['native']['lost']>0 and end[1]['native']['lost']==0
    controls=dict(error_sqlstate='22012',error_open_spans=err['native']['open_spans'],error_events=err['native']['count'],error_mismatch=err['native']['mismatch'],overflow_count=end[0]['native']['count'],overflow_lost=end[0]['native']['lost'],after_overflow_count=end[1]['native']['count'],corrupt_rejected=4,rollback_oracle='-5',subsequent_sum='8390656')
    dump('controls.json',controls); print(controls,flush=True)
if __name__=='__main__': main()
