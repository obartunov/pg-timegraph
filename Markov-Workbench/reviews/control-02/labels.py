"""Public cross-client number-boundary regression. Requires Node.js."""
import json
from pathlib import Path
import subprocess
import sys
if not __debug__: raise RuntimeError('No -O')
HERE=Path(__file__).resolve().parent
src=HERE.parents[1]/'work/MW-001'
subprocess.run(['sha256sum','-c',HERE/'frozen.sha256'],cwd=src,check=True,stdout=subprocess.DEVNULL)
def sample(value,retain):
    p=json.loads((HERE/'projections.json').read_text())[10]
    labels={86:value,94:94}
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
    if not retain:
        p['logs']['checked'].pop('verdicts')
    return json.dumps(dict(projection=p,question=dict(name='missing'))).encode()
for sign in [1,-1]:
    for v in [2**53-1,2**53,2**53+1]:
        for keep in [True,False]:
            label=sign*v
            raw=sample(label,keep)
            serialized=subprocess.check_output(['node','-e',"process.stdout.write(JSON.stringify(JSON.parse(require('fs').readFileSync(0,'utf8'))))"],input=raw)
            for k,data in [('CLI',raw),('JS -> CLI',serialized)]:
                res=json.loads(subprocess.check_output([sys.executable,'-B','research.py','project'],input=data,cwd=src))
                if v<=2**53-1:assert res['status']=='VALID' and res['answer']==[label]
                else: assert res['status']=='MALFORMED' and 'answer' not in res
                print(label,'verdicts',keep,k,res['status'],res.get('answer',res.get('reason')))
