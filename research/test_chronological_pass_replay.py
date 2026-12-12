"""Offline regression tests for preserving provenance, time order, and grades."""
import copy
import unittest
from chronological_pass_replay import bin_outcome, explore, partition, row, split, time

def fixture(early,late):
    records=[]
    for split_name, start, low_out, high_out in (("train","2026-11-11", "LOSS", "WIN"),
                                                     ("holdout","2026-11-14", late, early)):
        kick=time(start+"T23:00:00Z")
        cap=time(start+"T20:00:00Z")
        for i in range(100):
            low=i%5==0
            records.append(row("AST",(split_name,i%9),kick,cap,3.1 if low else 4.5,3.0,
                               "MORE",low_out if low else high_out))
    return records

class PassReplayTests(unittest.TestCase):
    def test_only_training_outcomes_choose_threshold(self):
        high=explore("NBA",fixture("WIN","LOSS"),18)["market"]["AST"]
        low=explore("NBA",fixture("LOSS","WIN"),18)["market"]["AST"]
        self.assertEqual(high["threshold_frozen_before_holdout"],0.5)
        self.assertEqual(low["threshold_frozen_before_holdout"],0.5)
        self.assertEqual(high["fit"],low["fit"])
        self.assertGreater(high["holdout"]["delta"],0)
        self.assertLess(low["holdout"]["delta"],0)

    def test_earliest_holdout_capture_blocks_too_late_older_slates(self):
        base=fixture("WIN","LOSS")
        late=row("AST","older but unavailable",time("2026-11-12T22:00:00Z"),
                 time("2026-11-12T19:00:00Z"),4.0,3.0,"MORE","WIN")
        base.append(late)
        # A holdout forecast is frozen before the added training game settles.
        for r in base:
            if isinstance(r["game"],tuple) and r["game"][0]=="holdout":
                r["captured"]=time("2026-11-12T23:00:00Z")
        training,holdout,excluded,first=split("NBA",base)
        self.assertEqual(excluded,1)
        self.assertNotIn(late,training)
        self.assertEqual(len(holdout),100)

    def test_pass_remains_a_non_destructive_label_with_pushes_and_pending(self):
        raw=[{"outcome": outcome, "gap": gap, "game":"A", "date":"2026-11-12"}
             for outcome,gap in (("PUSH",.5),("VOID",.25),("PENDING",1.0),("WIN",1.0),("LOSS",.5))]
        original=copy.deepcopy(raw)
        result=partition(raw,.5)
        self.assertEqual(raw,original)
        self.assertEqual(result["all"]["decisions"],2)
        self.assertEqual(result["all"]["hit"],.5)
        self.assertEqual(result["passed"]["pushes"],1)
        self.assertEqual(result["passed"]["voids"],1)
        self.assertEqual(result["retained"]["pending"],1)
        self.assertEqual(result["retained"]["wins"],1)
        self.assertEqual(bin_outcome(5,5,"LESS"),"PUSH")

if __name__=="__main__":
    unittest.main()
