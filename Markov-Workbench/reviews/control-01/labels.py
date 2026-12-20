"""Open supplementary test of web JSON handling. Requires Node.js."""
import json
from pathlib import Path
import subprocess
import sys
import hashlib

HERE=Path(__file__).resolve().parent
src=HERE.parents[1]/'work/MW-001-v1'
subprocess.run(['sha256sum','-c',HERE/'frozen.sha256'],cwd=src,check=True,stdout=subprocess.DEVNULL)
p=json.loads((HERE/'projections.json').read_text())[10]
labels={86:9007199254740993,94:94}
def rename(xs):
    return [labels[i] for i in xs]
x=p['index']
x['visible_labels']=rename(x['visible_labels'])
x['postings']={t:rename(ids) for t,ids in x['postings'].items()}
for r in p['rows']:
    r['id']=labels[r['id']]
for log in p['logs'].values():
    log['ids']=rename(log['ids'])
    if 'verdicts' in log:
        log['verdicts']={str(labels[int(i)]):v for i,v in log['verdicts'].items()}
# Checking both with and without optional verdicts.
for retain in (True,False):
    if not retain:
        p['logs']['checked'].pop('verdicts')
    raw=json.dumps(dict(projection=p,question=dict(name='missing'))).encode()
    js=subprocess.check_output(['node','-e',"process.stdout.write(JSON.stringify(JSON.parse(require('fs').readFileSync(0,'utf8'))))"],input=raw)
    for k,data in [('CLI',raw),('JS -> CLI',js)]:
        res=json.loads(subprocess.check_output([sys.executable,'-B','research.py','project'],input=data,cwd=src))
        print('verdicts',retain,k,res['status'],res.get('answer',res.get('reason')))
