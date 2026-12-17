import unittest
from datetime import datetime,timedelta,timezone
from learning import shadow,policy


class ShadowTests(unittest.TestCase):
    def panel(self):
        now=datetime(2026,9,1,tzinfo=timezone.utc)
        return [{"game":str(i),"start":(now+timedelta(days=i)).isoformat(),
            "p":.85,"win":int(j%2==0),"line":11,"actual":10,
            "models":{"A":14,"B":10,"C":15,"D":12,"E":11},"chosen":"A",
            "side":1,"reasons":["model disagreement","calibration pending"]}
            for i in range(80) for j in range(10)]
    def test_support_and_chronology(self):
        rows=self.panel()
        r=shadow.calibration_challenger(rows,policy.calibration(rows)[0])
        train,test=policy.chronological(rows)
        p,f=shadow.shrinkage(train)
        self.assertIsNone(f(.25))
        self.assertEqual(r["parameters"],p)
        for x in test:x["win"]=1
        changed=shadow.calibration_challenger(rows,policy.calibration(rows)[0])
        self.assertEqual(changed["parameters"],p)
        self.assertFalse(changed["applied_to_picks"])
    def test_disagreement_review_does_not_train_on_holdout(self):
        rows=self.panel()
        r=shadow.disagreement_review(rows)
        self.assertEqual(r["candidate"],"B")
        self.assertTrue(r["candidate_passed"])
        self.assertEqual(r["reason_outcomes"]["calibration pending"]["rows"],800)
        _,test=policy.chronological(rows)
        for x in test:x["actual"]=14
        changed=shadow.disagreement_review(rows)
        self.assertEqual(changed["candidate"],"B")
        self.assertFalse(changed["candidate_passed"])
        self.assertFalse(changed["applied_to_picks"])
    def test_sparse_evidence_stays_held(self):
        rows=self.panel()[:30]
        r=shadow.calibration_challenger(rows,policy.calibration(rows)[0])
        self.assertFalse(r["candidate_passed"])
        self.assertGreater(r["train_games_needed"],0)
        self.assertFalse(shadow.disagreement_review(rows)["candidate_passed"])
