import itertools
import json
import runpy
import subprocess
import sys
import unittest
from copy import deepcopy
from pathlib import Path

import model
from research import api, HERE
from scenarios import controls, observe, simulate, SCENES


def request(p,name,i=None,metric=None):
    q = dict(name=name)
    if i is not None:
        q['id'] = i
    if metric:
        q['metric'] = metric
    return dict(projection=p,question=q)


def ask(*args):
    return api('project',request(*args))


class Experiment(unittest.TestCase):
    def test_worlds(self):
        p = observe(controls(point=0))
        a = ask(p,'matches')
        self.assertEqual(a['alternatives'],[[],[1],[2],[1,2]])
        self.assertEqual(a['world_count'],4)
        self.assertEqual(a['minimality']['smaller_rejected'],{'0':1,'1':4})
        self.assertEqual(len(a['minimality']['sets']),4)
        self.assertEqual(ask(p,'expected')['answer'],[1,2])
        self.assertFalse(ask(p,'permit',1)['answer'])
        self.assertEqual(ask(p,'row_match',1)['minimality']['cost'],1)
        p['rows'] = [dict(id=1,h={'a':'1'},coverage='partial')]
        self.assertFalse(ask(p,'row_match',1)['answer'])
        self.assertEqual(ask(p,'matches')['alternatives'],[[],[2]])
        p['rows'][0]['coverage']='full'
        problem=ask(p,'matches')
        self.assertEqual(problem['status'],'MALFORMED')
        self.assertIn('Kb',problem['reason'])
        p['rows'][0]['h']['b']='1'
        self.assertIn('V2',ask(p,'matches')['reason'])

    def test_observation(self):
        p=observe(controls(point=0))
        p['index']['postings']={'Ka':[1]}
        self.assertEqual(ask(p,'expected')['status'],'MALFORMED')
        p['index_coverage']='partial'
        self.assertEqual(ask(p,'expected')['status'],'UNKNOWN')
        p['rows']=[dict(id=1,coverage='partial',h={},absent=['a'])]
        self.assertEqual(ask(p,'matches')['status'],'MALFORMED')

    def test_boundary_and_minimality(self):
        p=observe(controls(point=0))
        idx=p['index']
        idx.update(visible_labels=[70],postings={k:[70] for k in idx['postings']})
        p['rows']=[dict(id=70,coverage='partial',h={'b':'1'})]
        self.assertEqual(ask(p,'matches')['answer'],[70])
        idx['scope']['key_domain'].append('c')
        idx['postings']['Kc']=[70]
        a=ask(p,'matches')
        self.assertEqual(a['world_count'],3)
        self.assertEqual(a['minimality']['sets'],[[dict(kind='cell',key='a',id=70)]])
        p['rows'][0]['h']['a']='1'
        self.assertEqual(ask(p,'matches')['minimality']['cost'],0)

    def test_delivery(self):
        for point,state in enumerate(['NOT_TRIGGERED','OPEN','OPEN','VIOLATED','VIOLATED','VIOLATED']):
            a=observe(controls('first',point))
            b=observe(controls('second',point))
            self.assertEqual(a,b)
            self.assertEqual(ask(a,'transfer',2)['answer'],state)
            self.assertEqual(ask(a,'transfer',2,'arose')['answer'],point!=0)
            self.assertEqual(ask(a,'transfer',2,'violated')['answer'],point>=3)
            if point<5:
                self.assertEqual(ask(a,'correct')['answer'],'NOT_DUE')
        self.assertTrue(ask(a,'sound')['answer'])
        self.assertEqual(ask(a,'emitted')['answer'],[1])
        for k in ['complete','correct','lost_at_transfer']:
            r=ask(a,k)
            self.assertEqual(r['status'],'UNKNOWN')
            self.assertNotIn('answer',r)
            self.assertEqual(len(r['witnesses']),2)
            self.assertEqual(r['minimality']['sets'],[[dict(kind='cell',id=2,key=j)] for j in 'ab'])
        for scene,ok in (('first',True),('second',False)):
            c=controls(scene)
            c['reveal'][1]='b'
            self.assertEqual(ask(observe(c),'correct')['answer'],ok)

    def test_loss_vs_absence(self):
        c=controls('shadow',3)
        p=observe(c)
        self.assertEqual(simulate('shadow',3)['events']['delivered'],[1,2])
        self.assertEqual(ask(p,'transfer',2)['alternatives'],['SATISFIED','VIOLATED'])
        self.assertEqual(ask(p,'recheck',2,'arose')['alternatives'],[False,True])
        self.assertEqual(ask(p,'transfer',2)['next'],dict(kind='delivered',id=2))
        p['logs']['delivered']['absent']=[2]
        self.assertTrue(ask(p,'transfer',2,'violated')['answer'])
        c['point']=4
        self.assertTrue(ask(observe(c),'transfer',2,'satisfied')['answer'])
        c['coverage']['checked']='off'
        self.assertEqual(ask(observe(c),'transfer',2)['status'],'UNKNOWN')

    def test_termination(self):
        p=observe(controls('abort',5))
        self.assertTrue(ask(p,'transfer',2,'ceased')['answer'])
        self.assertEqual(ask(p,'recheck',1)['answer'],'CEASED')
        self.assertEqual(ask(p,'complete')['answer'],'NOT_APPLICABLE')
        p['end']='unknown'
        self.assertEqual(ask(p,'transfer',2)['alternatives'],['CEASED','VIOLATED'])
        self.assertEqual(ask(p,'transfer',2,'ceased')['next'],dict(kind='end'))
        p['end']='error'
        self.assertEqual(ask(p,'transfer',2)['answer'],'CEASED')

    def test_missing_and_failed_formation(self):
        p=observe(controls())
        p['logs']['formed']['ids']=[1]
        self.assertFalse(ask(p,'generation')['answer'])
        self.assertFalse(ask(p,'transfer',2,'arose')['answer'])
        p['logs']['formed']['coverage']='partial'
        self.assertEqual(ask(p,'transfer',2)['alternatives'],['NOT_TRIGGERED','VIOLATED'])

    def test_check_is_not_inference(self):
        p=observe(controls('base',5))
        self.assertFalse(p['logs']['checked']['verdicts']['1'])
        self.assertEqual(ask(p,'recheck',1)['answer'],'SATISFIED')
        p['logs']['emitted']['ids']=[1,2]
        self.assertFalse(ask(p,'sound')['answer'])
        self.assertTrue(ask(p,'complete')['answer'])
        self.assertEqual(ask(p,'unjustified')['answer'],[1])
        p['logs']['checked']=dict(ids=[],coverage='full')
        p['rows']=[dict(id=2,coverage='partial',h={'b':'1'})]
        self.assertTrue(ask(p,'row_match',2)['answer'])
        self.assertTrue(ask(p,'recheck',2,'violated')['answer'])
        self.assertEqual(ask(p,'unjustified')['answer'],[1,2])

    def test_bad_evidence(self):
        p=observe(controls())
        p['logs']['delivered']['ids']=[]
        self.assertEqual(ask(p,'matches')['status'],'MALFORMED')
        p=observe(controls())
        p['point']=3
        self.assertEqual(ask(p,'delivered')['status'],'MALFORMED')
        p=observe(controls())
        p['rows']=[dict(id=1,coverage='partial',h={'a':'1'})]
        self.assertEqual(ask(p,'matches')['status'],'MALFORMED')

    def test_all_questions_and_truth(self):
        for scene,t in itertools.product(SCENES,range(6)):
            c=controls(scene,t)
            p=observe(c)
            sim=simulate(scene,t)
            for k in model.QUESTIONS:
                i=2 if k in ('permit','transfer','recheck','row_match') else None
                r=ask(p,k,i)
                self.assertEqual('answer' in r,r['status']=='VALID')
                self.assertIn(r['status'],('VALID','UNKNOWN'))
                if r.get('reason')=='INSUFFICIENT_OBSERVATION':
                    u,v=r['witnesses']
                    self.assertNotEqual(u['value'],v['value'])
            for duty in r['obligations']:
                a=sim['actual'][duty['kind']]
                if isinstance(a,dict):
                    a=a[str(duty['object'])]
                kn=duty['knowledge']
                self.assertIn(a,kn.get('alternatives',[kn.get('answer')]))

    def test_view_and_graph(self):
        p=observe(controls())
        req=request(p,'correct')
        self.assertEqual(api('open',p)['projection'],p)
        self.assertEqual(api('why',req),api('project',req))
        g=ask(p,'complete')['basis']['graph']
        self.assertEqual(g['edges'][1]['site']['site_id'],'14579')
        v=api('view.save',dict(history=[req,request(p,'transfer',2)],cursor=0))
        output=subprocess.check_output([sys.executable,'-B','research.py','view.open'],
                                       cwd=HERE,input=json.dumps(v).encode())
        self.assertEqual(json.loads(output)['result'],api('project',req))
        v['view']['cursor']=1
        self.assertEqual(api('view.open',v)['status'],'MALFORMED')

    def test_open_output(self):
        p=observe(controls('stream',4))
        self.assertEqual(ask(p,'emitted')['answer'],[1])
        self.assertEqual(ask(p,'result')['answer'],'OPEN')
        self.assertTrue(ask(p,'sound')['answer'])
        self.assertEqual(ask(p,'complete')['alternatives'],[False,True])
        self.assertEqual(ask(p,'correct')['next'],dict(kind='at_close',id=2))
        self.assertTrue(ask(observe(controls('stream',5)),'complete')['answer'])

    def test_label_range(self):
        p=observe(controls(point=0))
        p['index']['visible_labels']=[1,9007199254740993]
        self.assertEqual(ask(p,'matches')['status'],'MALFORMED')

    def test_limits(self):
        p=observe(controls())
        self.assertEqual(ask(p,'plan')['reason'],'NO_RULE')
        self.assertEqual(ask(p,'unknown')['reason'],'NO_RULE')
        self.assertEqual(api('project',dict(request(p,'expected'),rule='old'))['status'],'UNAVAILABLE')
        p['index']['scope']['pending']=True
        self.assertEqual(ask(p,'matches')['reason'],'OUTSIDE_MODEL')
        p['index']['scope']['pending']=False
        p['index']['scope']['key_domain']+=['c','d']
        self.assertEqual(ask(p,'matches')['reason'],'ENUMERATION_LIMIT')

    def test_against_mw001a(self):
        # Same finite request, independent implementations. No archived result file.
        predict=runpy.run_path(str(HERE.parent/'MW-001a/predict.py'))['predict']
        p=observe(controls(point=0))
        question=dict(method='predict',question='sql_result',facts=[],allowed_measurement='visible_value',
                      cost='one_per_row_key')
        for focus in [None,1,2]:
            for a,b in itertools.product([None,'1','2'],repeat=2):
                cells=[dict(id=i,key='a',value=v) for i,v in enumerate([a,b],1) if v]
                q=dict(question,facts=cells)
                if focus:
                    q.update(question='row_match',focus=focus)
                old=json.loads(json.dumps(predict(dict(index=p["index"],request=q))))
                p['rows']=[dict(id=x['id'],coverage='partial',h={x['key']:x['value']}) for x in cells]
                new=ask(p,'row_match' if focus else 'matches',focus)
                for k in ('status','answer','alternatives','world_count'):
                    self.assertEqual(old.get(k),new.get(k))
                self.assertEqual(old.get('need',{}).get('min_cost',0),new['minimality']['cost'])


if __name__=='__main__':
    unittest.main(verbosity=2)
