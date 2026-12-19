"""Check the December 19 import from a clean checkout, without touching saved data."""
import csv, hashlib, json, os, runpy, shutil, subprocess as sp, sys, tarfile, tempfile, zipfile
from pathlib import Path
if not __debug__: raise SystemExit('Run without -O')
base=Path(__file__).resolve().parent
tr=base/'TREFOR-000'
pg=base/'PGKG-B01'
tg=base/'TG-009b-C2'

def sums(d):
    lines=(d/'SHA256SUMS').read_text().splitlines()
    for line in lines:
        want,rel=line.split('  ',1)
        assert hashlib.sha256((d/rel).read_bytes()).hexdigest()==want,rel
    print(d.name, len(lines), 'checksums OK')

def member(root,name,data):
    p=(root/name).resolve()
    assert root in p.parents and p.read_bytes()==data, name

def compare_archive(root,archive):
    if archive.suffix=='.zip':
        with zipfile.ZipFile(archive) as z:
            for i in z.infolist():
                if not i.is_dir(): member(root,i.filename,z.read(i))
    else:
        with tarfile.open(archive) as z:
            for i in z:
                if i.isdir(): continue
                assert i.isfile()
                member(root,i.name,z.extractfile(i).read())

def run(d,*args,**env):
    result=sp.run([sys.executable,'-B',*args],cwd=d,env={**os.environ,**env},
                  stdout=sp.PIPE,text=True,check=True)
    return result.stdout

for folder in [tr,pg,tg]: sums(folder)
for a in (tr/'archives').iterdir(): compare_archive(tr,a)
compare_archive(base,pg/'PGKG-B01.zip')
print('Archive members match checked-out files')
if '--integrity-only' in sys.argv: raise SystemExit(0)

with tempfile.TemporaryDirectory() as work:
    lab=Path(work)
    for letter in 'abcdefgh':
        orig=tr/('TREFOR-000'+letter)
        d=lab/orig.name
        shutil.copytree(orig,d)
        if letter in 'ab':
            assert json.loads(run(d,'check.py'))==json.loads((d/'result.json').read_text())
        elif letter=='c':
            run(d,'recursive.py')
            for name in ['loss.json','reproduced.json']:
                assert json.loads((d/'evidence'/name).read_text())==json.loads((orig/'evidence'/name).read_text())
        elif letter=='d':
            infer=runpy.run_path(str(d/'model.py'))['infer']
            ev=d/'evidence'
            rows=list(csv.DictReader((ev/'results.tsv').open(),delimiter='\t'))
            assert len(rows)==24
            for r in rows:
                events=(ev/(r['scenario']+'.txt')).read_text().splitlines()
                known=infer(events,r['owner'],r['outer']).answer
                assert known['next'].answer==int(r['nextval'])
                assert known['row'].answer==int(r['audit_rows'])
                assert type(infer(events,None,r['outer']).answer['next']).__name__==r['no_generation']
        else: run(d,'replay.py')
        print(d.name, 'PASS')
    for level in ['O0','O2']: run(pg,'verify.py',level+'/graph.json')
    print('PGKG-B01 O0/O2 PASS')
    for cohort in ['results','second-run','third-run']:
        dst=lab/cohort
        shutil.copytree(tg/cohort,dst)
        out=run(tg,'verify.py',TG_C_OUT=str(dst))
        assert json.loads((dst/'graph-summary.json').read_text())==json.loads((tg/cohort/'graph-summary.json').read_text())
        print(cohort,out.splitlines()[0])
