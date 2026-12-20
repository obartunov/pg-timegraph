"""Small separating family and an independent search beyond the length-two cut."""
import collections
from check import *
def result(h):
    x=source_bits(h)
    v=1+h.count('V')+h.count('F')
    timely=h.rfind('X')>max(h.rfind('V'),h.rfind('F'))
    r,origin=x['r']
    return [timely,origin,bool(r and origin and origin[0]=='A' and origin[1]==v),r==(h.count('F')%2==0)]
a,b='CN','YCN'
for m in ('M0','M1','M2'):
    assert inspect(a)[1][m]==inspect(b)[1][m]
diff={}
for length in range(3):
    for p in itertools.product(alpha,repeat=length):
        u=''.join(p)+'D'
        x,y=result(a+u),result(b+u)
        if x!=y:diff[u]=[x,y]
assert set(diff)=={'YRD','YTD'}
us=['D','RD','GD','XD','YRD']
observations={}
kernel={}
short=collections.defaultdict(set)
for length in range(5):
    for p in itertools.product(alpha,repeat=length):
        h=''.join(p)
        out,states=inspect(h)
        assert list(out.values())==result(h)
        base=states['M0']
        test=dump([base,[result(h+u) for u in us]])
        initial=dump([base,[result(h+u) for u in suffixes]])
        key=dump(states['compact'])
        assert observations.setdefault(test,key)==key
        assert kernel.setdefault(key,test)==test
        short[initial].add(key)
summary=dict(pair=[a,b],difference=diff,tests=us,compact=len(kernel),profiles=len(observations),
             profiles_horizon_two=len(short),mixed_horizon_two=sum(len(classes)>1 for classes in short.values()))
print(summary)
save('horizon.json',summary)
