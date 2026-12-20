from pathlib import Path
import re, json, hashlib, subprocess,sys
if not __debug__: raise SystemExit("Run without -O")
p=Path(__file__).resolve().parent
r=p/'runtime'
subprocess.run([sys.executable,r/'replay.py'],check=True)
d=json.loads((p/'databases.json').read_text())
assert len(d)==19 and all(x['ok'] and x['fk']==0 for x in d)
s=json.loads((p/'sem.txt').read_text())
assert s['valid'] and len(s['checks'])==38 and all(s['checks'].values()) and s['evidence_checked']==30 and not s['missing'] and not s['mismatched']
comp=json.loads((p/'comparison.json').read_text())
assert len(comp['only_main'])==1426 and len(comp['only_snapshot'])==2436 and comp['different']==['.gitignore'] and not comp['same']
o=r/'oracle'
data=json.loads((o/'run.json').read_text())
assert data['source_sha256']==json.loads((r/'evidence/run.json').read_text())['source_sha256']
assert hashlib.sha256((r/'kimi.patch').read_bytes()).hexdigest()=='c99d95fc62fca833c51c3bea8c83c8f3ade5595d57bd74098b642baa1b61a8d5'
for stage in data['loaded']:
    assert stage['so_sha256']==data['library_sha256'][stage['library']] and stage['executable_mapping']
    assert stage['postgres_sha256']==json.loads((r/'provenance.json').read_text())['kit_executables_verified']['postgres']
for tag,n in [('old',3),('new',4)]:
    txt=(o/(tag+'_original.txt')).read_text()
    a=re.findall(r'\bactual = "([tf])"\t',txt)
    b=re.findall(r'\bexpected = "([tf])"\t',txt)
    assert len(a)==len(b)==18 and [i for i in range(len(a)) if a[i]!=b[i]]==[3]
    assert re.findall(r'\bid = "(\d+)"\t',txt)[:5]==list('12345')
    assert a[3]=='f' and 'Bitmap Index Scan on b02_k_only_idx' not in txt
    fixed=(o/(tag+'_fixed.txt')).read_text()
    assert fixed.count('Bitmap Index Scan on b02_k_only_idx')==10
    assert f'Bitmap Index Scan on b02_k_only_idx (actual rows={n}.00 loops=1)' in fixed.split('answer = "')[0]
    assert re.findall(r'\banswer = "(.*?)"\t',fixed)==re.findall(r'\bexpected_ids = "(.*?)"\t',fixed)==['{1,2}','{}','{4}','{3}','{1,2,3,4,5}','{1,2,3,4}','{2,4}','{2,4}','{1,2,3,4,5}','{}']
print('PASS recorded snapshot checks, original SQL discrepancy and corrected GIN tests')
