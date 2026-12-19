"""Validate scoped histories and emit evidence-bearing typed relations.
Visibility oracle restricted to one committed predecessor, one ordinary updater,
external reader, no deletes/subxids/locks/vacuum/wraparound. Not general MVCC.
"""
import json, pathlib, re, copy, os
D=pathlib.Path(os.environ.get("TG_C_OUT", pathlib.Path(__file__).parent/"results"))
def lsn(x): a,b=x.split('/'); return int(a,16)*2**32+int(b,16)
def tid(x): return tuple(map(int,re.fullmatch(r'\((\d+),(\d+)\)',x).groups()))
def in_snapshot(x,s):
    lo,hi,active=s.split(':'); x=int(x)
    return x>=int(hi) or x in set(map(int,filter(None,active.split(','))))

def check(r):
    e={x['id']:x for x in r['events']}; row=lambda k:e[k]['rows'][0]; cell=lambda k:row(k)[0]
    assert len(e)==len(r['events']) and [x['seq'] for x in r['events']]==list(range(1,len(e)+1))
    for key in ('writer','reader','control'):
        assert len({x['pid'] for x in e.values() if x['session']==key})==1
    assert len({x['pid'] for x in e.values()})==3
    assert [e[k]['seq'] for k in ('old','update','page-before','status-before','read-before','read-repeat','terminal','status-after','read-after','read-fresh','checkpoint')]==sorted(e[k]['seq'] for k in ('old','update','page-before','status-before','read-before','read-repeat','terminal','status-after','read-after','read-fresh','checkpoint'))
    old,new=row('old'),row('update'); cluster,tli,db,filenode,path,oid=row('relation'); xid=new[3]
    assert 0<int(old[0])<int(xid)<2**32 and new[0]==xid and old[2]=='10' and new[2]==str(r['value'])
    assert path==f'base/{db}/{filenode}' and tid(old[1])[0]==tid(new[1])[0]==0
    oldoff,newoff=tid(old[1])[1],tid(new[1])[1]; assert oldoff!=newoff
    for k in ('page-before','page-after'):
        pages={int(x[0]):x for x in e[k]['rows']}; assert set(pages)=={oldoff,newoff}
        assert pages[oldoff][1:]==[old[0],xid,new[1]] and pages[newoff][1:]==[xid,'0',new[1]]
    assert cell('status-before')=='in progress'
    status=cell('status-after'); assert status==('committed' if r['terminal']=='COMMIT' else 'aborted')
    wal=r['wal'].splitlines(); assert len(wal)==2
    update,terminal=wal
    u=re.search(r'tx:\s+(\d+), lsn: ([\dA-F/]+),.*desc: HOT_UPDATE old_xmax: (\d+), old_off: (\d+),.*new_off: (\d+), blkref #0: rel (\d+)/(\d+)/(\d+) blk (\d+)',update)
    assert u and u.group(1)==u.group(3)==xid and tuple(map(int,u.group(4,5)))==(oldoff,newoff) and u.group(6,7,8,9)==('1663',db,filenode,'0')
    t=re.search(r'tx:\s+(\d+), lsn: ([\dA-F/]+), prev ([\dA-F/]+), desc: (COMMIT|ABORT)\b',terminal)
    assert t and t.group(1)==xid  and t.group(4)==('COMMIT' if status=='committed' else 'ABORT')
    assert lsn(cell('wal-start'))<=lsn(u.group(2))<lsn(cell('page-lsn'))<=lsn(cell('wal-after-update'))<=lsn(t.group(2))<lsn(row('wal-terminal')[0])<=lsn(cell('flush-checkpoint'))
    # xl_prev links the global stream, not the transaction. Preserve intervening records.
    full=r['wal_full'].splitlines(); assert update in full and terminal in full
    all_records=[re.search(r'tx:\s+(\d+), lsn: ([\dA-F/]+), prev ([\dA-F/]+), desc: (.*)',line) for line in full]
    assert all(all_records)
    for a,b in zip(all_records,all_records[1:]): assert a.group(2)==b.group(3) and lsn(a.group(2))<lsn(b.group(2))
    assert [line for line,m in zip(full,all_records) if m.group(1)==xid]==wal
    if status=='committed': assert lsn(row('wal-terminal')[1])>=lsn(row('wal-terminal')[0])
    # The fixture excludes hint bit interpretation; verify a read independently from the observed return.
    tx=(cluster,xid); rel=(cluster,'1663',db,filenode); V=lambda x:(rel,x[1],x[0]); oldv,newv=V(old),V(new)
    edge=[]
    def add(src,kind,dst,evidence,grade='observed_join'):
        edge.append(dict(src=src,kind=kind,dst=dst,evidence=evidence,grade=grade))
    add(tx,'creates',newv,['update','page-before','wal:0']); add(oldv,'updated_to',newv,['page-before','wal:0'])
    add((cluster,tli,u.group(2)),'records_update_of',newv,['wal:0','update','relation','page-before'])
    add((cluster,tli,t.group(2)),'records_terminal_of',tx,['wal:1','status-after','update'])
    for j,(a,b) in enumerate(zip(all_records,all_records[1:])): add((cluster,tli,a.group(2)),'wal_prev_of',(cluster,tli,b.group(2)),[f'wal_full:{j}',f'wal_full:{j+1}'])
    add((cluster,tli,u.group(2)),'same_writer_order',(cluster,tli,t.group(2)),['wal:0','wal:1','update','terminal'],'derived')
    for a,b in zip(r['events'],r['events'][1:]): add(a['id'],'ack_before_issue',b['id'],[a['id'],b['id']],'client_order')
    reads={}
    for k in ('read-before','read-repeat','read-after','read-fresh'):
        v,x,c,s,reader_xid=row(k); assert reader_xid is None
        st='in progress' if e[k]['seq']<e['terminal']['seq'] else status
        # old creator was committed before reader began; writer visible iff committed and not excluded by snapshot.
        assert not in_snapshot(old[0],s)
        choose_new=st=='committed' and not in_snapshot(xid,s)
        expected=new if choose_new else old; assert [x,c,v]==expected[:3]
        # Distinct observation identity even when snapshot descriptors equal. No internal pointer identity claim.
        add(k,'observes_snapshot_descriptor',s,[k],'sql_observation')
        add(k,'returns_version',V(expected),[k,'page-before','relation'],'observed_join')
        add(k,'expected_version_under_fixture_model',V(expected),[k,'status-before' if st=='in progress' else 'status-after','update','old'],'derived')
        reads[k]={'payload':v,'version':'new' if choose_new else 'old','snapshot_descriptor':s,'writer_status':st}
    assert reads['read-before']['snapshot_descriptor']==reads['read-repeat']['snapshot_descriptor']
    assert reads['read-after']['version']==('new' if r['isolation']=='READ COMMITTED' and status=='committed' else 'old')
    return dict(case=r['case'],rel=rel,oid=oid,reader_pid=e['reader-begin']['pid'],read_version=reads,edges=edge,page_lsn=cell('page-lsn'),terminal_wal=t.group(2),flush_at_terminal=row('wal-terminal')[1],intervening_wal=len(full)-2)

def verdict(r):
    try: return 'PASS',check(r)
    except (KeyError,IndexError,TypeError): return 'UNKNOWN',None
    except (AssertionError,ValueError): return 'FAIL',None

if __name__=='__main__':
    raw=[json.loads(p.read_text()) for p in sorted(D.glob('*-*.json')) if p.name!='graph-summary.json']; assert len(raw)==8
    gs=[check(r) for r in raw]; assert len({tuple(g['rel']) for g in gs})==8 and len({g['oid'] for g in gs})==1
    for r in raw: assert (D/(r['case']+'.wal.txt')).read_text()==r['wal'] and (D/(r['case']+'.wal-full.txt')).read_text()==r['wal_full']
    # Negative controls are corrupted observations, not injected PostgreSQL defects.
    controls=[]
    def mutate(name,fn,expected):
        m=copy.deepcopy(raw[0]); fn(m); actual,_=verdict(m); assert actual==expected,(name,actual); controls.append([name,actual])
    def change_read(m):
        e={x['id']:x for x in m['events']}; old=e['old']['rows'][0]; r=e['read-after']['rows'][0]; assert r[0]==old[2]; r[1:3]=old[:2]
    mutate('same payload, wrong tuple version',change_read,'FAIL')
    mutate('wrong WAL new offset',lambda m:m.update(wal=m['wal'].replace('new_off: 2','new_off: 1')),'FAIL')
    mutate('wrong physical relation',lambda m:m.update(wal=m['wal'].replace('/'+next(e for e in m['events'] if e['id']=='relation')['rows'][0][3]+' blk','/99999 blk')),'FAIL')
    mutate('missing status evidence',lambda m:next(e for e in m['events'] if e['id']=='status-after').update(rows=[]),'UNKNOWN')
    mutate('wrong WAL terminal',lambda m:m.update(wal=m['wal'].replace('desc: COMMIT','desc: ABORT')),'FAIL')
    def wrong_prev(m):
        orig=m['wal'].splitlines()[1]; bad=re.sub(r'prev [\dA-F/]+','prev 0/0',orig); assert orig!=bad
        for k in ('wal','wal_full'): m[k]=m[k].replace(orig,bad)
    mutate('wrong global WAL predecessor (both streams)',wrong_prev,'FAIL')
    mutate('missing unfiltered WAL evidence',lambda m:m.pop('wal_full'),'UNKNOWN')
    out=dict(cases=gs,controls=controls,scope='fixture only; no native decision event, physical snapshot identity, page write or power loss proof')
    (D/'graph-summary.json').write_text(json.dumps(out,indent=2)+'\n')
    print('PASS:',len(gs),'histories;',sum(len(g['edges']) for g in gs),'typed edge instances;',len(controls),'negative controls')
    print(controls)
    print('intervening WAL records:',sum(g['intervening_wal'] for g in gs))
