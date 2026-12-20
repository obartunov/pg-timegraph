"""Small CLI for replay with user-supplied observations. No oracle access."""
import argparse, json, runpy
from pathlib import Path
here = Path(__file__).resolve().parent
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--index',type=Path,default=here/'blind/index.json')
p.add_argument('--request',type=Path,default=here/'blind/question.json')
p.add_argument('--row',type=int)
p.add_argument('--fact',action='append',nargs=3,metavar=('ID','KEY','VALUE'),default=[])
p.add_argument('--rule',default='split-kv-finite/1')
args = p.parse_args()
try:
    x,q = (json.loads(path.read_bytes()) for path in (args.index,args.request))
    if args.row is not None:
        q.update(question='row_match',focus=args.row)
    for i,k,v in args.fact:
        q['facts'].append(dict(id=int(i),key=k,value=v))
    ans = runpy.run_path(str(here/'predict.py'))['predict'](dict(index=x,request=q,rule=args.rule))
except OSError as e:
    ans = dict(status='UNAVAILABLE',reason=str(e))
except (ValueError,TypeError,KeyError,AttributeError) as e:
    ans = dict(status='MALFORMED',reason=str(e))
print(json.dumps(ans,indent=2,sort_keys=True))
