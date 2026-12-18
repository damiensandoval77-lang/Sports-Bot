import copy
import datetime as dt
import unittest

from iphone_bot import nba_prospective_comparisons as pc
from iphone_bot.tests.test_nba_prospective_comparisons import AFTER, PRETIP, INDEX, final, quote, transfer_evidence, complete_absence
from learning import pipeline, policy


class OriginalProbabilityTests(unittest.TestCase):
    def review(self, records, rows, now=AFTER):
        return pipeline.review_frozen_probabilities(records, rows, INDEX, now)

    def test_first_frozen_price_only_with_verified_final(self):
        q = quote()
        source = pc.freeze([q], now=PRETIP)
        changed = copy.deepcopy(q)
        changed["line"] = changed["model_attachment"]["line"] = 11
        both = pc.freeze([changed], source, PRETIP + dt.timedelta(minutes=1))
        before = copy.deepcopy(both)
        report = self.review(both, [final()])
        self.assertEqual(report["counts"], {"GRADED_RESEARCH":1})
        self.assertEqual(report["repeated_observations"],1)
        self.assertFalse(report["applied_to_picks"])
        group, = report["groups"].values()
        self.assertEqual(group["train_games"],1)
        self.assertFalse(group["validated"])
        self.assertEqual(self.review(both, [])["counts"], {"PENDING_VERIFIED_FINAL":1})
        self.assertEqual(self.review(both,[final()],PRETIP+dt.timedelta(minutes=2))["counts"],
                         {"PENDING_VERIFIED_FINAL":1})
        self.assertEqual(before,both)
        both["records"][0]["quote"]["line"]=50
        with self.assertRaises(ValueError):
            self.review(both,[final()])

    def test_no_estimate_or_pass_cannot_enter_selected_sample(self):
        for field,value,reason in (("projection",10.1,"no_selected_side"),
                                   ("probability",None,"no_original_probability")):
            q=quote()
            q["model_attachment"][field]=value
            report=self.review(pc.freeze([q],now=PRETIP),[final()])
            self.assertEqual(report["counts"],{reason:1})
            self.assertEqual(report["groups"],{})

    def test_transfer_exclusion_is_separate_and_never_a_calibration_sample(self):
        frozen=pc.freeze([quote()],now=PRETIP)
        report=pipeline.review_frozen_probabilities(frozen,complete_absence(),INDEX,AFTER,transfer_evidence())
        self.assertEqual(report["counts"],{"EXCLUDED_VERIFIED_TRANSFER":1})
        self.assertTrue(all(group["train_games"]==0 for group in report["groups"].values()))

    def test_research_is_never_promoted_by_calibration_or_a_later_refresh(self):
        q=dict(sport="NBA",stat="PTS",line=10,capture=PRETIP.isoformat(),research_only=True,
               observed=(PRETIP-dt.timedelta(minutes=30)).isoformat())
        verdict=policy.assess(q,PRETIP,dict(flags=[]),dict.fromkeys("ABCDE",12.0),
                              "A",[0]*100,1,lambda p:0.87)
        self.assertIsNone(verdict["calibrated"])
        self.assertIn("old line",verdict["reasons"])
        self.assertIn("research only",verdict["reasons"])
