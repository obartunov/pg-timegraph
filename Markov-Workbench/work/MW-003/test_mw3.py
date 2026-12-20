import json
import unittest
from pathlib import Path
from unittest.mock import patch

from audit import canonical, SUFFIXES
from research import api, CASES
from isolation import resume
import machine as m
import oracle


def request(n=0,mode="M2"):
    _,a,b,u,q = CASES[n]
    return dict(H=[a,b],U=u,mode=mode,k=2,question=q)


class Memory(unittest.TestCase):
    def test_present_and_future(self):
        for mode in ("M0","M1","M2"):
            r = api("project",request(mode=mode))
            self.assertTrue(r["witness"])
            self.assertEqual(r["firstDifferentNow"],1)
            self.assertEqual(r["shortest"]["U"],"RD")
            self.assertEqual(r["frames"][0]["truth"],[True,True])
            self.assertEqual(r["frames"][-1]["truth"],[True,False])
            for world in r["frames"][-1]["judge"]:
                self.assertTrue(world["answers"]["correct"])
            self.assertEqual(r["closureBreak"],2 if mode=="M2" else None)

    def test_immediate_parent_not_enough(self):
        x,y = [oracle.project(h,"M3") for h in request(1)["H"]]
        self.assertNotEqual(x["live"]["s"].pop("root"),y["live"]["s"].pop("root"))
        self.assertEqual(x,y)
        self.assertFalse(api("project",request(2))["witness"])

    def test_transfer_and_recompute(self):
        r=api("project",request(5,"M3"))
        self.assertEqual([a[-1] for a in r["frames"][-1]["predicted"]],[1,2])
        for z in r["frames"][-1]["worker"]:
            self.assertTrue(z["answers"]["allowed"])
            self.assertEqual(z["state"]["live"]["r"]["via"],"T")
            self.assertEqual(z["state"]["read"],["D","A",1,"r",3])

    def test_version(self):
        r=api("project",request(4,"M3"))
        self.assertEqual(r["frames"][-1]["predicted"],[True,False])

    def test_negative_satisfies(self):
        r=api("project",request(7,"M3"))["frames"][-1]
        self.assertEqual(r["truth"],[True,False])
        self.assertEqual(r["judge"][0]["duties"],dict(check="SATISFIED",use="CEASED"))

    def test_dead_value(self):
        self.assertTrue(api("project",request(3,"P"))["witness"])
        for mode in ["P+","M2","M3"]:
            f=api("project",request(3,mode))["frames"][-1]
            self.assertEqual(f["predicted"],[True,False])

    def test_longer_separator(self):
        r=api("project",request(8,"M1"))
        self.assertTrue(r["witness"])
        self.assertEqual(len(r["shortest"]["U"]),3)
        for u in SUFFIXES:
            self.assertEqual(*[oracle.inspect(h+u)["answers"] for h in r["request"]["H"]])

    def test_window(self):
        for k in (0,1,3,11,257,4096):
            a,b = [h+"N"*k for h in request(1)["H"]]
            self.assertEqual(oracle.project(a,"M1",k),oracle.project(b,"M1",k))
            self.assertNotEqual(*[oracle.inspect(h+"RD")["answers"] for h in (a,b)])

    def test_decoder_is_not_proof(self):
        result=api("project",request(9,"P"))
        self.assertFalse(result["witness"])
        self.assertEqual(result["frames"][-1]["predicted"],[m.UNKNOWN]*2)

    def test_new_process_each_event(self):
        for mode in m.MODES:
            h="XYIGCG"
            s=oracle.project(h,mode)
            for e in "RFXCITGRVD":
                s=resume(s,e)[1]["state"]
                h+=e
                self.assertEqual(s,oracle.project(h,mode))

    def test_packet_only(self):
        cut=api("cut",dict(H="XYIRCG",mode="M3",k=2))
        with patch("oracle.inspect",side_effect=AssertionError):
            frames=api("resume",dict(capsule=cut,U="RD"))["frames"]
        self.assertFalse(frames[-1]["answers"]["allowed"])
        self.assertNotIn("XYIRCG",canonical(cut))
        self.assertNotIn("history",canonical(cut))
        cut["state"]["hidden"]="XYIRCG"
        with self.assertRaises(ValueError):
            api("resume",dict(capsule=cut,U="RD"))

    def test_equal_packets(self):
        two=[api("cut",dict(H=h,mode="M3",k=0)) for h in ("XNY","NXY")]
        self.assertEqual(*two)
        self.assertEqual(*[api("resume",dict(capsule=c,U="TD")) for c in two])

    def test_view(self):
        v=api("view.save",dict(request=request(),cursor=1))
        self.assertEqual(api("view.open",json.loads(canonical(v))),api("project",request()))
        v["request"]["k"]=3
        with self.assertRaises(ValueError):
            api("view.open",v)

    def test_bad_request(self):
        for delta in [dict(k=-1),dict(U="R"),dict(U="DD"),dict(H=["D",""]),
                      dict(mode="oracle"),dict(question="future"),dict(H=[""]),dict(k=True)]:
            with self.assertRaises(ValueError):
                api("project",dict(request(),**delta))


if __name__=="__main__":
    unittest.main(verbosity=2)
