"""Stage 1. No oracle inputs. Save once, or verify byte-for-byte."""
from pathlib import Path
import hashlib, itertools, json, shutil, subprocess, sys, tempfile

ROOT = Path(__file__).resolve().parent
def read(p):
    return json.loads((ROOT/p).read_bytes())
def sha(data):
    return hashlib.sha256(data).hexdigest()
def dump(x):
    return (json.dumps(x,indent=2,sort_keys=True)+'\n').encode()
def seal(name, obj):
    p = ROOT/'evidence'/name
    data = dump(obj)
    if p.exists():
        if data!=p.read_bytes():
            raise SystemExit('Mismatch: '+name)
    else:
        with p.open('xb') as f:
            f.write(data)
    print(name,sha(data),flush=True)

def forecast():
    x,q = read('blind/index.json'),read('blind/question.json')
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copyfile(ROOT/'predict.py', Path(tmp)/'predict.py')
        def ask(index,request):
            call = subprocess.run([sys.executable,'-I','-B','predict.py'],cwd=tmp,
                input=dump(dict(index=index,request=request)),stdout=subprocess.PIPE,check=True)
            return json.loads(call.stdout)
        primary = ask(x,q)
        single = ask(x,dict(q,question='row_match',focus=1))
        # Fixed, generated factorial design. No reference SQL or returned IDs involved.
        controls = []
        for keys in ('ab','abc'):
            for vals in itertools.product('12',repeat=len(keys)):
                doc = dict(zip(keys,vals))
                p = {'K'+k:[1] for k in keys}
                p.update({'V'+v:[1] for v in vals})
                for k,v in itertools.product(keys,'12'):
                    inp = dict(x,query={k:v},visible_labels=[1],postings=p,
                               scope=dict(x['scope'],key_domain=list(keys)))
                    row = dict(q,question='row_match',focus=1,facts=[])
                    initial = step = ask(inp,row)
                    while step['status']=='UNKNOWN' and 'need' in step:
                        m = step['need']['next']
                        row['facts'].append(dict(m,value=doc[m['key']]))
                        if len(row['facts'])>len(keys):
                            raise RuntimeError('unproductive measurement')
                        step = ask(inp,row)
                    controls.append(dict(doc=doc,query=inp['query'],before=initial['status'],
                                         revealed=row['facts'],match=step['answer']))
    return dict(input_hashes={p:sha((ROOT/p).read_bytes()) for p in
           ['blind/index.json','blind/question.json','predict.py','freeze.py']},
           sql_result=primary,row_1=single,controls=controls)

if __name__=='__main__':
    seal('prediction.json',forecast())
