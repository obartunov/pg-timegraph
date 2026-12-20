import json
import unittest
from unittest.mock import patch
from itertools import combinations
import memory as m
import partitions as p
from research import api, CASES
from derive import derive


def wire(value):
    return json.loads(json.dumps(value))


class Minimum(unittest.TestCase):
    def test_yoda(self):
        hs="YRI YRIXR YRIXIR YRIXCG YRIX YRIXI YRIXC YRIXCI".split()
        states=[m.run("123",h) for h in hs]
        self.assertEqual(len(set(x[0] for x in states)),1)
        self.assertEqual([x[1] for x in states],list(range(8)))
        self.assertEqual({m.separator("123",x,y)["U"] for x,y in combinations(states,2)},
                         {"D","RD","GD"})

    def test_negative(self):
        self.assertEqual(m.run("123","FX"),m.run("123","FXR"))
        self.assertNotEqual(m.run("4","FX"),m.run("4","FXR"))
        self.assertFalse(m.decide("2",m.run("2","XFF"))["2"])

    def test_width(self):
        for q,b in [("3",0),("13",1),("2",3),("123",3),("4",None),("5",None),
                    ("O",3),("123O",5),("123E",6)]:
            self.assertEqual(p.width(q),b)
        self.assertEqual(p.stats("123")["peak"],6)
        self.assertEqual(p.stats("12345")["peak"],28)

    def test_three(self):
        self.assertEqual(m.run("1234","CN"),m.run("1234","YCN"))
        test=m.separator("5",m.run("5","CN"),m.run("5","YCN"))
        self.assertEqual(test["U"],"YRD")
        self.assertEqual([v["5"][-1] for v in test["answers"]],[1,2])

    def test_identities(self):
        for q in ["L","123E","1234L"]:
            self.assertEqual(m.run(q,"XC"),m.run(q,"XXC"))
            self.assertNotEqual(m.run(q,"XCX"),m.run(q,"XXC"))
            self.assertEqual(m.run(q,"XCXC"),m.run(q,"XXC"))
        self.assertNotEqual(m.run("5","XC"),m.run("5","XXC"))

    def test_serialization(self):
        for q in m.SETS+m.EXTRAS:
            for h in ["X","XYIGCG","VXYRC","FXYIX"]:
                state=m.run(q,h)
                self.assertEqual(m.decide(q,state),m.decide(q,wire(state)))
                for e in m.ALPHABET:
                    self.assertEqual(m.step(q,wire(state),e),m.run(q,h+e))

    def test_every_deletion(self):
        edges=0
        for q in m.SETS:
            for i in q:
                sub=q.replace(i,"")
                for b,block in p.groups(q).items():
                    for mem,hs in block.items():
                        packet=wire(dict(q=q,state=(b,mem)))
                        reduced=api("forget",dict(cut=packet,q=sub))
                        self.assertEqual(reduced["state"],m.run(sub,hs[0]))
                        edges+=1
        self.assertGreater(edges,10000)

    def test_no_history(self):
        packet=wire(api("cut",dict(H="XYIGCG",q="12345")))
        with patch("research.read",side_effect=AssertionError), patch("memory.run",wraps=m.run) as called:
            reduced=api("forget",dict(cut=packet,q="123"))
            self.assertFalse(called.called)
            self.assertTrue(api("resume",dict(cut=wire(reduced),U="RD"))["2"])
            self.assertEqual(called.call_args.args[1],"R")

    def test_removal_api(self):
        for _,h,k,u in CASES:
            full=api("project",dict(q="12345",H=[h,k],U=u))
            for q in m.SETS:
                req=dict(q=q,H=[h,k],U=u)
                self.assertEqual(api("project",req),api("project",{**req,"from":wire(full["cuts"])}))

    def test_invalid(self):
        for delta in [dict(q="32"),dict(q="6"),dict(U="DD"),dict(H=["X","Y"])]:
            with self.assertRaises(ValueError):
                api("project",dict(dict(q="123",H=["X","XX"],U="D"),**delta))
        with self.assertRaises(ValueError):
            api("forget",dict(cut=api("cut",dict(H="",q="1")),q="12"))

    def test_refine(self):
        d=derive()
        self.assertEqual(d["sets"]["123"]["peak"],8)
        self.assertEqual(d["sets"]["123"]["trace"],[34,44,44])


if __name__=="__main__":
    unittest.main(verbosity=2)
