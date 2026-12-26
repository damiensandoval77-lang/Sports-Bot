"""Shadow-only five-review integration and adversarial frozen evidence fixtures."""
import copy
import datetime as dt
import unittest
from learning import slip_learning as baseline, slip_review as review
from test_slip_learning import card, report, finals, NOW

H = "a" * 64

def fixture():
    cards = [card(i, True, source="prizepicks_partner", p=.9, calibrated=.9,
                  models={"A":25.0,"B":24.0}, source_forecast_reference=H,
                  source_forecast_captured_at=(NOW-dt.timedelta(minutes=3)).isoformat())
             for i in range(2)]
    cohort = dict(validated=True,status="passed",assessment_status="passed",stability_guard_passed=True,
                  protocol="frozen_prospective_calibration_v1",train=200,train_games=20,tested=50,tested_games=8,
                  frozen_at=(NOW-dt.timedelta(days=7)).isoformat(),
                  plan_frozen_at=(NOW-dt.timedelta(days=6)).isoformat(),
                  evaluated_at=(NOW-dt.timedelta(days=1)).isoformat(),
                  training_evidence={"verified":True},training_digest=H,outcome_digest=H,
                  mapping_digest=H,assessment_digest=H)
    r=report(cards,True)
    r["calibration"]["v1|NBA PTS|A"]=cohort
    legs=[]
    for q in cards:
        q["context"] = {"flags":[], "lineup":"confirmed", "minutes":28,
                        "availability_receipt":dict(verified=True,status="available",source="fixture",
                            source_reference=H,observed_at=NOW.isoformat(),sport=q["sport"],
                            pid=q["pid"],team=q["team"],game=q["game"],start=q["start"])}
        q["market_reference"]={"status":"matched","exact_line":True,"probability":.65,"observed_at":NOW.isoformat()}
        leg, _=baseline._candidate(q,r,NOW)
        leg.update(p=.9,probability_kind="calibrated",
                   line_currentness={"status":"current","observed_at":q["observed"]})
        legs.append(leg)
    ids=[x["leg_id"] for x in legs]
    quote=dict(verified=True,offered=True,id="fixture-quote",source="fixture",format="2_power",
               observed_at=NOW.isoformat(),leg_ids=ids,payout_vector=[0,0,3])
    slip=dict(sport="NBA",format="2_power",strategy="calibrated_probability_offered_payout",
              legs=legs,payout_verified=True,payout_quote=quote,payout_vector=[0,0,3])
    return slip, {x["leg_id"]:q for x,q in zip(legs,cards)}, r

class ReviewTests(unittest.TestCase):
    def get(self, slip, cards, report):
        result=review.review(slip,cards,report,NOW)
        self.assertEqual(len(result["reviewers"]),5)
        self.assertTrue(result["research_only"])
        self.assertFalse(result["modifies_baseline"])
        return result

    def test_independent_all_pass_has_no_production_promotion(self):
        slip,cards,r=fixture()
        old=copy.deepcopy((slip,cards,r))
        result=self.get(slip,cards,r)
        self.assertEqual(result["status"],"all_reviews_passed")
        self.assertTrue(all(x["status"]=="pass" for x in result["reviewers"]))
        self.assertEqual((slip,cards,r),old)

    def test_wrong_source_contract_and_future_forecast(self):
        slip,cards,r=fixture()
        q=next(iter(cards.values()))
        q["is_standard"]=False
        q["source_forecast_captured_at"]=(NOW+dt.timedelta(seconds=1)).isoformat()
        result=self.get(slip,cards,r)
        codes={f["code"] for f in result["reviewers"][0]["findings"]}
        self.assertIn("not_identical_standard_contract",codes)
        self.assertIn("missing_original_pregame_forecast_proof",codes)
        self.assertEqual(result["status"],"abstain")
        self.assertEqual(result["reviewers"][1]["status"],"pass")

    def test_fake_validation_without_independent_holdout_or_future_assessment(self):
        slip,cards,r=fixture()
        r["calibration"]["v1|NBA PTS|A"].update(tested_games=1,evaluated_at=(NOW+dt.timedelta(hours=1)).isoformat())
        result=self.get(slip,cards,r)
        self.assertEqual(result["reviewers"][0]["status"],"pass")
        self.assertEqual(result["reviewers"][1]["status"],"abstain")
        self.assertEqual(result["reviewers"][2]["status"],"pass")

    def test_current_team_mismatch_estimated_rotation_and_availability(self):
        slip,cards,r=fixture()
        q=next(iter(cards.values()))
        q["context"]["availability_receipt"]["team"]="OTHER"
        q["context"]["lineup"]="estimated"
        q["context"]["flags"]=["availability"]
        codes={x["code"] for x in self.get(slip,cards,r)["reviewers"][2]["findings"]}
        self.assertEqual(codes,{"current_team_and_availability_receipt_missing","playing_time_or_lineup_not_confirmed","injury_or_role_uncertainty"})

    def test_payout_scenario_and_dependence_are_not_actual_return(self):
        slip,cards,r=fixture()
        slip["legs"][1]["game"]=slip["legs"][0]["game"]
        slip["payout_quote"]["observed_at"]=(NOW-dt.timedelta(hours=3)).isoformat()
        codes={x["code"] for x in self.get(slip,cards,r)["reviewers"][3]["findings"]}
        self.assertEqual(codes,{"shared_player_team_or_game_dependence","exact_current_offered_payout_missing","positive_value_not_robust_to_unknown_dependence"})
        slip,cards,r=fixture()
        for l in slip["legs"]: l["p"]=.61
        result=self.get(slip,cards,r)["reviewers"][3]
        self.assertLess(result["evidence"]["stressed_all_win_gross_floor_minus_unit"],0)
        self.assertEqual(result["status"],"abstain")

    def test_skeptic_requires_current_market_and_detects_disagreement(self):
        slip,cards,r=fixture()
        q=next(iter(cards.values()))
        q["models"]["B"]=15
        q["movement"]={"delta":1}
        slip["legs"][0]["market_reference"]["probability"]=.4
        codes={x["code"] for x in self.get(slip,cards,r)["reviewers"][4]["findings"]}
        self.assertIn("model_direction_contradiction",codes)
        self.assertIn("adverse_line_movement",codes)
        self.assertIn("market_disagrees_with_model_direction",codes)

    def test_freeze_and_settlement_never_rewrite_review_or_baseline(self):
        cards=[card(i) for i in range(2)]
        state, public=baseline.build(NOW, report(cards))
        self.assertEqual(public["five_review"]["current_all_pass"],0)
        self.assertEqual(public["five_review"]["current_abstentions"],2)
        self.assertTrue(all(x["research_only"] for x in public["comparisons"]))
        snapshots={x["id"]:copy.deepcopy(x["five_review"]) for x in state["records"]}
        final=finals(cards,21)
        state2,p2=baseline.build(NOW+dt.timedelta(hours=4),report([]),state,final)
        self.assertEqual({x["id"]:x["five_review"] for x in state2["records"]},snapshots)
        by=p2["five_review"]["prospective_by_sport"]["NBA"]
        self.assertEqual(by["baseline_same_reviewed_cohort"]["settled"],2)
        self.assertEqual(by["all_pass_shadow_subset"]["settled"],0)
        self.assertEqual(by["abstained_shadow_subset"]["settled"],2)
        tampered=copy.deepcopy(state2)
        tampered["records"][0]["five_review"]["status"]="all_reviews_passed"
        with self.assertRaises(ValueError):
            baseline.build(NOW+dt.timedelta(hours=4),report([]),tampered,final)

    def test_old_records_are_not_backfilled_from_final_or_current_context(self):
        state,_=baseline.build(NOW,report([card(0),card(1)]))
        for row in state["records"]:
            del row["five_review"]
            row["selection_digest"]=baseline.digest(baseline._selection(row))
        state2, public=baseline.build(NOW+dt.timedelta(hours=4), report([]), state, finals([card(0),card(1)],21))
        self.assertTrue(all("five_review" not in x for x in state2["records"]))
        by=public["five_review"]["prospective_by_sport"]["NBA"]
        self.assertEqual(by["preexisting_or_unreviewed"],2)
        self.assertEqual(by["reviewed"],0)

if __name__ == "__main__": unittest.main()
