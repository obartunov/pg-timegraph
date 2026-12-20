"""One-step isolated replay, shortest continuations and memory controls."""
from check import *
def without_root(s):
    return dict(s,live={p:dict(slot,root=None) for p,slot in s['live'].items()})
def outcomes(a,b):
    found={}
    for word in suffixes:
        left=inspect(a+word)[0]
        right=inspect(b+word)[0]
        for q in questions:
            if left[q]!=right[q]:found.setdefault(q,[]).append(word)
    return found
def validate(h,u,m):
    args=inspect(h)[1][m]
    clean=isolation.resume(json.loads(dump(args)),u)
    assert clean[0]['state']==args
    for n,z in enumerate(clean):
        ans,state=inspect(h+u[:n])
        assert z['answers']==ans and z['state']==state[m]
    # No earlier process outputs or suffix changes may affect a prefix.
    isolated=args
    for n,e in enumerate(u,1):
        block=isolation.resume(isolated,e)
        assert block[0]==clean[n-1] and block[1]==clean[n]
        isolated=block[1]['state']
    return clean[-1]['answers']
def trials():
    a,b='XYIGCG','XYIRCG'
    sa,sb=[inspect(h)[1] for h in (a,b)]
    for m in ['M0','M1','M2']:assert sa[m]==sb[m]
    assert sa['P']!=sb['P'] and without_root(sa['P'])==without_root(sb['P'])
    assert outcomes(a,b)=={'origin':['RD','TD'],'allowed':['RD','TD']}
    assert inspect(a+'CRD')[0]==inspect(b+'CRD')[0]
    assert inspect(a+'CR')[1]['P+']==inspect(b+'CR')[1]['P+']
    # Stale X cannot be confused with current X although the predicate stayed true.
    assert inspect('XVR')[1]['P']==inspect('VXR')[1]['P']
    assert outcomes('XVR','VXR')['timely'][0]=='D'
    assert inspect('XVVR')[1]['P+']!=inspect('VXVR')[1]['P+']
    assert inspect('XVVR')[1]['compact']==inspect('VXVR')[1]['compact']
    # A missing X number becomes observable at the next X.
    assert inspect('XR')[1]['M0']==inspect('XXR')[1]['M0']
    assert inspect('XRXD')[0]['origin']!=inspect('XXRXD')[0]['origin']
    pairs={}
    for one,two in [(a,b),('XVR','VXR'),('XVVR','VXVR'),('XY','XYR'),('XR','XXR')]:
        pairs[one+' / '+two]=outcomes(one,two)
    # P decoder abstains even with proof supplied by av=1 and calls.X>0.
    p=inspect('XR')[1]['P']
    assert p['av']==1 and p['calls']['X']==1
    decoder=impl.verdict(p)['timely']
    assert decoder=='UNKNOWN'
    restored=[]
    for h in (a,b,'XVR','VXR','FXIYRCGV','FFXXYYIRT','VFX'):
        for m in ('P+','M3'):
            for u in ['D','RD','TD','CRD']:
                restored.append(dict(h=h,u=u,m=m,answers=validate(h,u,m)))
    rows=[]
    for k in (0,1,2,3,32,4096,32768):
        h1,h2=[h+'N'*k for h in [a,b]]
        for h in (h1,h2):
            s=impl.initial('M1',k)
            for e in h:s=impl.step(s,e)
            assert s['tail']=='N'*k
        assert inspect(h1)[1]['M0']==inspect(h2)[1]['M0']
        assert inspect(h1+'RD')[0]['allowed'] and not inspect(h2+'RD')[0]['allowed']
        sizes={}
        for op in ('N','X','C','V'):
            st=inspect(a+op*k)[1]
            sizes[op]={m:len(dump(st[m]).encode()) for m in ('M2','M3','P','P+','compact','M4')}
        rows.append(dict(k=k,sizes=sizes))
    save('probes.json',dict(pairs=pairs,controls=restored,sizes=rows,decoder_XR=decoder))
    print(len(restored),'isolated cases, all passed')
if __name__=='__main__':trials()
