from copy import deepcopy
import unittest
from unittest.mock import patch

from iphone_bot import nba_joint_opportunity as n
from iphone_bot.tests import test_nba_joint_opportunity as x


def cohort():
    selected=x.forecasts()
    # Report both the genuine archived PRA and a recomposed control.
    selected[-1]["projection"]=28
    report=deepcopy(x.REPORT)
    report["players"][0]["status"]="OUT"
    saved=n.build([x.EVENT],selected,report,x.bundle(),x.NOW,x.PUBLISHED,x.PUB_REPORT,freeze_ablations=True)
    facts=[{"player":"Test"+str(i),"nba_person_id":str(i+777+100*j),
            "team":own,"opponent":opp,"date":"2026-12-12","source":"ESPN_FINAL",
            "source_game_id":"123","final_confirmed":True,"PTS":15,"REB":6,"AST":5,"PRA":26,"MIN":28}
           for j,(own,opp) in enumerate((("LAL","DEN"),("DEN","LAL"))) for i in range(8)]
    actual=[{**r,"status":"GRADED","actual":y,"final_source":"ESPN_FINAL","source_game_id":"123"}
            for r,y in zip(selected,(15,6,5,26))]
    return saved,facts,actual


class LockedAblationTests(unittest.TestCase):
    def test_isolated_changes_and_coherent_baseline_control(self):
        b={"PTS":15.,"REB":6.,"AST":5.,"PRA":28.}
        w={"PTS":13.,"REB":7.,"AST":5.}
        o={"PTS":14.,"REB":8.,"AST":6.}
        r=n.freeze_arms(b,w,o,20,22)
        self.assertEqual(r["unchanged_baseline"],b)
        self.assertEqual(r["recomposed_baseline_control"]["PRA"],26)
        self.assertEqual(r["minutes_only"],{"PTS":16.5,"REB":6.6,"AST":5.5,"PRA":28.6})
        self.assertEqual(r["opportunity_only"],{**o,"PRA":28})
        self.assertEqual(r["combined"]["PRA"],30.8)
        self.assertEqual(r["workload_only_control"]["PRA"],25)

    def test_all_arms_use_identical_exact_rows_and_no_posttip_reconstruction(self):
        saved,facts,actual=cohort()
        with patch.object(n,"freeze_arms",side_effect=AssertionError("must not recontruct")):
            result=n.evaluate_ablations(saved,[x.EVENT],facts,actual)
        self.assertEqual(result["paired"],1)
        self.assertEqual(result["verified_games"],1)
        self.assertIsNone(result["hit_rate"])
        self.assertEqual(set(result["by_market"]),set(n.MARKETS))
        self.assertTrue(all(m["pairs"]==1 for v in result["by_market"].values() for m in v.values()))
        self.assertEqual(result["by_market"]["PRA"]["unchanged_baseline"]["mae"],2.)
        self.assertEqual(result["by_market"]["PRA"]["recomposed_baseline_control"]["mae"],0.)
        missing=n.evaluate_ablations(saved,[x.EVENT],facts,actual[:-1])
        self.assertTrue(all(m["pairs"]==0 for v in missing["by_market"].values() for m in v.values()))

    def test_original_freeze_cannot_be_scored_as_full_ablations(self):
        saved,facts,actual=cohort()
        saved.pop("locked_ablation_version")
        with self.assertRaisesRegex(ValueError,"No frozen independent"):
            n.evaluate_ablations(saved,[x.EVENT],facts,actual)
        self.assertEqual(n.evaluate(saved,[x.EVENT],facts,actual)["paired"],1)
        saved["locked_ablation_version"]=n.ABLATION_VERSION
        saved["candidates"][0]["locked_ablation_forecasts"].pop("minutes_only")
        with self.assertRaisesRegex(ValueError,"Incomplete or inconsistent"):
            n.evaluate_ablations(saved,[x.EVENT],facts,actual)

    def test_rejects_post_tip_freeze_and_changed_combined(self):
        saved,facts,actual=cohort()
        later=deepcopy(saved);later["captured_at"]=x.TIP
        with self.assertRaisesRegex(ValueError,"non-pregame"):
            n.evaluate_ablations(later,[x.EVENT],facts,actual)
        saved["candidates"][0]["locked_ablation_forecasts"]["combined"]["PTS"]+=1
        saved["candidates"][0]["locked_ablation_forecasts"]["combined"]["PRA"]+=1
        with self.assertRaisesRegex(ValueError,"Incomplete or inconsistent"):
            n.evaluate_ablations(saved,[x.EVENT],facts,actual)


if __name__=="__main__":
    unittest.main()
