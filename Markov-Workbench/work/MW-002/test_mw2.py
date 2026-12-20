"""Contract, projection, minimality and negative controls."""
import unittest
from copy import deepcopy
from itertools import combinations
import json
import subprocess
import sys
import model as m
from research import api
from scenarios import settings,observe,reveal,menu
from evidence import LOG,HERE,digest
from tour import build


def sample(case,level='events',n=0,tag=None,extra=()):
    s=settings(case,n,level,tag)
    s['columns']+=list(extra)
    return observe(s)


def ask(p,q):
    return api('project',dict(slice=p,question=q))


class Test(unittest.TestCase):
    def test_deadline(self):
        p=sample('time')
        self.assertEqual(p,sample('time',n=1))
        a=ask(p,'timely')
        self.assertEqual(a['refinement']['minimum_sets'],[['pair']])
        u,v=a['witnesses']
        self.assertEqual(u['same_projection'],v['same_projection'])
        self.assertEqual(u['history']['bindings'],v['history']['bindings'])
        self.assertTrue(u['value']!=v['value'])
        for i in [0,1]:
            q=sample('time','order',i)
            self.assertEqual(ask(q,'timely')['answer'],i==0)
            self.assertTrue(ask(q,'correct')['answer'])
            self.assertFalse(ask(q,'protected')['answer'])

    def test_same_order(self):
        self.assertEqual(sample('identity','order'),sample('identity','order',1))
        for i in [0,1]:
            p=sample('identity','binding',i)
            self.assertEqual(ask(p,'timely')['answer'],i==0)
            self.assertTrue(ask(p,'correct')['answer'])
        self.assertEqual(ask(sample('identity','order'),'timely')['refinement']['minimum_sets'],[['owner']])

    def test_three_programs(self):
        p=sample('decision','binding')
        for n in range(3):
            self.assertEqual(sample('decision','binding',n),p)
            richer=sample('decision','flow',n)
            self.assertEqual(ask(richer,'read')['answer'],n==0)
            self.assertEqual(ask(richer,'necessary')['answer'],n==0)
            self.assertTrue(ask(richer,'correct')['answer'])
            self.assertEqual(ask(richer,'swap_result')['answer'],n==1)
        p=sample('decision','binding',extra=['swap'])
        self.assertEqual(ask(p,'necessary')['status'],'UNKNOWN')
        self.assertEqual(ask(p,'necessary')['basis']['compatible'],2)
        self.assertEqual(ask(sample('decision','binding',extra=['flip']),'necessary')['answer'],True)

    def test_mask(self):
        for level in ('events','order','binding','flow','code'):
            x=sample('gate',level,extra=['both'])
            self.assertEqual(x,sample('gate',level,1,extra=['both']))
            self.assertFalse(x['projection']['facts']['both'])
            self.assertEqual(ask(x,'necessary')['status'],'UNKNOWN')
            self.assertTrue(ask(x,'read')['answer'])
        for i in [0,1]:
            for evidence in ['flip','bit','swap']:
                p=sample('gate','code',i,extra=[evidence])
                self.assertEqual(ask(p,'necessary')['answer'],i==0)
                self.assertTrue(ask(p,'correct')['answer'])
            s=settings('gate',i)
            w=reveal(s)
            self.assertEqual(w['snapshot']['oracle'],['A','B'])
            self.assertEqual(w['facts']['flip'],bool(i))
            self.assertEqual(w['facts']['swap'],bool(i))

    def test_transfer(self):
        for k in ['s1','s2','old','new','open']:
            p=sample('route','binding',tag=k)
            r=ask(p,'queue')
            self.assertEqual(r['basis']['projection'],digest(sample('route','binding')['projection']))
            if k in ('s1','old'):
                self.assertTrue(r['answer'])
                self.assertEqual('conditional_on' in r,k=='old')
            else:
                self.assertEqual(r['status'],'UNKNOWN')
                self.assertEqual(r['refinement']['minimum_sets'],[['port'],['receipt']])
            self.assertFalse(ask(p,'match')['answer'])
            self.assertTrue(ask(p,'input')['answer'])
            self.assertTrue(ask(p,'completed')['answer'])
            self.assertEqual(ask(sample('route','events',tag=k),'match')['status'],'UNKNOWN')
        for key in ['port','receipt']:
            r=ask(sample('route','binding',tag='new',extra=[key]),'queue')
            self.assertFalse(r['answer'])
        self.assertEqual(reveal(settings('route',tag='old')),reveal(settings('route',tag='new')))
        self.assertEqual(ask(sample('route','flow',tag='old'),'queue')['status'],'MALFORMED')

    def test_log(self):
        src=HERE.parent/'MW-001'
        out=subprocess.check_output([sys.executable,'-B','-c',
            "import json;from scenarios import observe,controls;print(json.dumps(observe(controls('shadow',4))))"],cwd=src)
        self.assertEqual(json.loads(out),LOG)

    def test_recheck(self):
        for k,to in menu()['comparisons'].items():
            for n in [0,1]:
                for level in ['events','order','binding','flow']:
                    p=sample('route',level,n,k)
                    if k=='old' and level=='flow' and n==0:
                        continue
                    a=api('compare',dict(slice=p,to=to))
                    self.assertTrue(a['same_log'])
                    self.assertEqual(a['before']['run']==a['after']['run'],k!='s1')
                    self.assertEqual(a['before']['model_build']==a['after']['model_build'],k!='s1')
                    for key,r in a['questions'].items():
                        self.assertTrue(r['agrees_with_recompute'])
                        self.assertEqual(bool(r['recheck']),key in ('queue','transfer') and level!='flow')
                        fresh=ask(dict(p,knowledge=to),key)
                        for field,v in r['new'].items():
                            self.assertEqual(v,fresh[field])
        a=api('compare',dict(slice=sample('route','flow',1,'s1'),to='s2'))
        r=a['questions']['queue']
        self.assertEqual(r['old']['support'],[[]])
        self.assertEqual(r['new']['support'],[['port']])

    def test_renaming(self):
        s=settings('identity',1,'binding')
        s['context']=dict(target='94',other='86',key='ochre',second='mint',wanted='lake',different='sea')
        p=observe(s)
        a=ask(p,'timely')
        self.assertFalse(a['answer'])
        self.assertEqual(a['obligations'][0]['object'],'94@v1')
        p['projection']['events']=dict(reversed(p['projection']['events'].items()))
        self.assertEqual(a,ask(p,'timely'))

    def test_invalid(self):
        for pair in [['X','X'],['D','X','D'],['D','E']]:
            p=sample('time','order')
            p['projection']['facts']['pair']=pair
            self.assertEqual(ask(p,'timely')['status'],'MALFORMED')
        p=sample('gate','context')
        p['projection']['facts']['bit']=True
        self.assertEqual(ask(p,'read')['status'],'MALFORMED')
        p['projection']['facts']['protected']=True
        self.assertEqual(ask(p,'protected')['status'],'MALFORMED')
        self.assertEqual(ask(sample('decision'),'plan')['reason'],'NO_RULE')

    def test_saved(self):
        data=build()['saved']
        self.assertEqual(len(api('view.open',data)['history']),22)
        data['view']['cursor']=5
        self.assertEqual(api('view.open',data)['status'],'MALFORMED')
        self.assertEqual(api('open',sample('time'))['compatible'],2)

    def test_key_order(self):
        p=sample('gate','code',extra=['swap','flip','bit'])
        req=dict(slice=p,question='necessary')
        view=api('view.save',dict(history=[req],cursor=0))
        got=api('view.open',json.loads(json.dumps(view,sort_keys=True)))
        self.assertEqual(got['result'],api('project',req))
        self.assertEqual(api('view.open',json.loads(json.dumps(build()['saved'],sort_keys=True)))['cursor'],0)

    def test_graph(self):
        g=api('catalog')['pgkg']
        self.assertEqual([x['type'] for x in g['edges']],['DIRECT']*3+['UNRESOLVED'])
        self.assertTrue(any('return ret' in l['text'] for l in g['returns']))

    def test_matrix(self):
        for case in m.CASES:
            for k in (['s1','s2','old','new','open'] if case=='route' else ['fixed']):
                p=sample(case,tag=k)
                report=api('matrix',p)
                ws=report['witnesses']
                for q in m.QUESTIONS[case]:
                    previous=False
                    for row in report['rows']:
                        r=row['results'][q]
                        self.assertFalse(previous and not r['determines'])
                        previous=r['determines']
                        if not previous:
                            a,b=[ws[j] for j in r['pair']]
                            self.assertEqual(a['events'],b['events'])
                            self.assertNotEqual(a['answers'][q],b['answers'][q])
                            for j in row['columns']:
                                self.assertEqual(a['measure'][j],b['measure'][j])
                    self.assertTrue(previous)


if __name__=='__main__':
    unittest.main(verbosity=2)
