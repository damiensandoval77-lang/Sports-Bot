"""Meaningful eligibility, prospective freeze and settlement integration tests."""

import copy
import datetime as dt
import json
import unittest

from learning import slip_learning as slips


NOW = dt.datetime(2026, 12, 18, 3, 30, tzinfo=dt.timezone.utc)


def card(index, validated=False, **changes):
    q = dict(sport="NBA", game=str(1000+index), team="T"+str(index), pid=str(index),
        player="Player "+str(index), stat="PTS", line=20.5, side=1,
        is_standard=True, bookmaker="prizepicks", source="the_odds_api", quote_id="quote-"+str(index),
        period="full_game", observed=(NOW-dt.timedelta(minutes=2)).isoformat(),
        capture=(NOW-dt.timedelta(minutes=1)).isoformat(), start=(NOW+dt.timedelta(hours=2)).isoformat(),
        chosen="A", models={"A":25.0}, revision="memory_1", cohort="v1|NBA PTS|A",
        probability_cohort="v1|NBA PTS|A", probability_side=1, probability_line=20.5,
        probability_model="A", p=0.62, push_probability=0.0,
        calibrated=0.62 if validated else None, reasons=[] if validated else ["calibration pending"],
        context={"flags":[]})
    q.update(changes)
    return q


def report(cards, validated=False):
    return dict(schema="DAMES_LEARNING_V1", generated=NOW.isoformat(), cards=cards,
                calibration={"v1|NBA PTS|A":{"validated":validated}})


def finals(cards, value):
    return {(q["sport"], q.get("fixture",q["game"]), slips.moment(q["start"]), q["team"], q["pid"], q["stat"]):value for q in cards}


class PaperSlipTests(unittest.TestCase):
    def test_raw_comparisons_never_recommend_and_are_persistable(self):
        state, public = slips.build(NOW,report([card(i) for i in range(6)]))
        self.assertEqual(len(public["comparisons"]),10)
        self.assertTrue(all(x["status"]=="research" for x in public["comparisons"]))
        self.assertTrue(all(not x["calibration_verified"] and not x["payout_verified"] for x in public["comparisons"]))
        self.assertIsNone(public["recommendation"]["NBA"])
        self.assertEqual(len(state["records"]),10)
        json.dumps((state,public),allow_nan=False)

    def test_existing_calibration_gate_and_exact_source_must_both_pass(self):
        cards=[card(i,True) for i in range(2)]
        _, public=slips.build(NOW,report(cards,False))
        self.assertEqual(public["coverage"]["NBA"]["qualified"],0)
        self.assertFalse(public["comparisons"][0]["calibration_verified"])
        cards[0]["probability_cohort"]="v1|NBA REB|A"
        _, public=slips.build(NOW,report(cards,True))
        self.assertEqual(public["coverage"]["NBA"]["eligible"],1)
        self.assertIn("probability_identity_mismatch",public["candidates"][0]["reasons"])

    def test_stale_missing_source_and_started_quotes_are_not_paper_candidates(self):
        cards=[card(1,observed=(NOW-dt.timedelta(minutes=31)).isoformat()),
               card(2,source=""), card(3,start=NOW.isoformat())]
        _, public=slips.build(NOW,report(cards))
        self.assertEqual(public["coverage"]["NBA"]["eligible"],0)
        self.assertFalse(public["comparisons"])
        self.assertTrue(all(not x["eligible"] for x in public["candidates"]))

    def test_integer_line_requires_push_mass_and_push_is_not_a_loss(self):
        cards=[card(0,line=20.0,probability_line=20.0,push_probability=None),card(1)]
        _,public=slips.build(NOW,report(cards))
        self.assertFalse(public["comparisons"])
        cards[0]["push_probability"]=0.10
        state,public=slips.build(NOW,report(cards))
        two=next(x for x in public["comparisons"] if x["format"]=="2_power")
        self.assertGreater(two["expected_return"],3*0.62**2-1)
        data=finals(cards,21)
        first=next(iter(data));data[first]=20
        state,public=slips.build(NOW+dt.timedelta(hours=4),report([]),state,data)
        record=next(x for x in state["records"] if x["format"]=="2_power")
        self.assertEqual(record["settlement_history"][-1]["result"]["gross_return"],1.5)

    def test_unsupported_multiple_tie_mass_is_withheld_not_renormalized(self):
        cards=[card(i,line=20.0,probability_line=20.0,push_probability=.1) for i in range(2)]
        _,p=slips.build(NOW,report(cards))
        self.assertFalse(p["comparisons"])
        self.assertTrue(any(x["code"]=="unresolved_settlement_probabilities" for x in p["pass_reasons"]))

    def test_candidate_cap_keeps_different_games_available(self):
        cards=[card(i,game="crowded",p=.8) for i in range(14)]+[card(20),card(21)]
        _,p=slips.build(NOW,report(cards))
        self.assertIn("3_flex",[x["format"] for x in p["comparisons"]])

    def test_same_game_and_duplicate_player_combinations_are_withheld(self):
        _,p=slips.build(NOW,report([card(1,game="one"),card(2,game="one")]))
        self.assertEqual(p["comparisons"],[])
        _,p=slips.build(NOW,report([card(1),card(2,pid="1")]))
        self.assertEqual(p["comparisons"],[])

    def test_duplicate_observations_do_not_multiply_candidates(self):
        cards=[card(1),card(2),card(1)]
        _,p=slips.build(NOW,report(cards))
        self.assertEqual(p["coverage"]["NBA"]["eligible"],2)
        self.assertEqual(p["repeated_observations"],1)
        cards[-1]["line"]=21.5;cards[-1]["probability_line"]=21.5
        _,p=slips.build(NOW,report(cards))
        self.assertEqual(p["coverage"]["NBA"]["eligible"],1)
        self.assertEqual(p["conflicting_observations"],2)

    def test_first_daily_selection_does_not_change_after_line_or_probability_change(self):
        cards=[card(i) for i in range(3)]
        state,_=slips.build(NOW,report(cards))
        frozen=copy.deepcopy(state)
        for q in cards:
            q.update(p=.95,line=19.5,probability_line=19.5,observed=NOW.isoformat(),capture=NOW.isoformat())
        state,_=slips.build(NOW+dt.timedelta(minutes=1),report(cards),state)
        self.assertEqual(state,frozen)
        broken=copy.deepcopy(state);broken["records"][0]["legs"][0]["p"]=.99
        with self.assertRaises(ValueError):slips.build(NOW,report(cards),broken)

    def test_same_future_contracts_are_not_recounted_on_later_dates(self):
        cards=[card(i,start=(NOW+dt.timedelta(days=3)).isoformat()) for i in range(2)]
        state,_=slips.build(NOW,report(cards))
        original=copy.deepcopy(state)
        later=NOW+dt.timedelta(days=1)
        for q in cards:
            q.update(observed=later.isoformat(),capture=later.isoformat(),p=.65)
        r=report(cards);r["generated"]=later.isoformat()
        state,_=slips.build(later,r,state)
        self.assertEqual(state,original)

    def test_provider_game_alias_change_does_not_recount_same_future_fixture(self):
        cards=[card(i,fixture="Fixture "+str(i),start=(NOW+dt.timedelta(days=3)).isoformat()) for i in range(2)]
        state,_=slips.build(NOW,report(cards))
        original=copy.deepcopy(state)
        later=NOW+dt.timedelta(days=1)
        for q in cards:
            q.update(game="new-alias-"+q["game"],observed=later.isoformat(),capture=later.isoformat())
        r=report(cards);r["generated"]=later.isoformat()
        state,_=slips.build(later,r,state)
        self.assertEqual(state,original)

    def test_no_historical_backfill_and_missing_final_remains_pending(self):
        cards=[card(i) for i in range(2)]
        state,_=slips.build(NOW,report(cards))
        later=NOW+dt.timedelta(hours=4)
        advanced=report(cards);advanced["generated"]=later.isoformat()
        state,p=slips.build(later,advanced,state,{})
        self.assertEqual(len(state["records"]),2)
        self.assertEqual(p["performance"]["NBA"]["settled"],0)
        self.assertTrue(all(not x["settlement_history"] for x in state["records"]))
        fresh,_=slips.build(later,advanced,None,finals(cards,25))
        self.assertFalse(fresh["records"])

    def test_settlement_revisions_preserve_original_prediction_and_are_idempotent(self):
        cards=[card(i) for i in range(2)]
        state,_=slips.build(NOW,report(cards))
        digest=state["records"][0]["selection_digest"]
        later=NOW+dt.timedelta(hours=4)
        state,p=slips.build(later,report([]),state,finals(cards,25))
        self.assertEqual(p["performance"]["NBA"]["settled"],2)
        self.assertEqual(p["probability_quality"]["distinct_first_predictions"],2)
        unchanged=copy.deepcopy(state)
        state,_=slips.build(later+dt.timedelta(minutes=1),report([]),state,finals(cards,25))
        self.assertEqual(state,unchanged)
        state,_=slips.build(later+dt.timedelta(minutes=2),report([]),state,finals(cards,10))
        self.assertEqual(len(state["records"][0]["settlement_history"]),2)
        self.assertEqual(state["records"][0]["selection_digest"],digest)

    def test_restored_settlements_cannot_leak_from_the_future_or_skip_evidence_checks(self):
        cards=[card(i) for i in range(2)]
        state,_=slips.build(NOW,report(cards))
        later=NOW+dt.timedelta(hours=4)
        state,_=slips.build(later,report([]),state,finals(cards,25))
        # The forecast existed at NOW, but its later result did not.
        with self.assertRaises(ValueError):
            slips.build(NOW,report([]),state,{})
        for change in ("digest", "payout", "actual", "revision", "not_mapping"):
            bad=copy.deepcopy(state)
            history=bad["records"][0]["settlement_history"]
            if change=="not_mapping":
                history[0]=[]
            else:
                entry=history[0]
                if change=="digest":entry["evidence_digest"]="changed"
                elif change=="payout":entry["result"]["gross_return"]=999
                elif change=="actual":entry["evidence"][0]["actual"]=0
                else:entry["revision"]=2
                if change in ("payout","actual"):
                    entry["evidence_digest"]=slips.digest({k:entry[k] for k in ("outcomes","evidence","result")})
            with self.subTest(change=change),self.assertRaises(ValueError):
                slips.build(later+dt.timedelta(minutes=1),report([]),bad,{})

    def test_restored_settlement_revisions_require_chronological_original_receipts(self):
        cards=[card(i) for i in range(2)]
        state,_=slips.build(NOW,report(cards))
        later=NOW+dt.timedelta(hours=4)
        state,_=slips.build(later,report([]),state,finals(cards,25))
        state,_=slips.build(later+dt.timedelta(minutes=2),report([]),state,finals(cards,10))
        # Preserve legitimate verified corrections on the same frozen picks.
        restored,_=slips.build(later+dt.timedelta(minutes=3),report([]),state,{})
        self.assertEqual(restored,state)
        bad=copy.deepcopy(state)
        bad["records"][0]["settlement_history"][1]["observed_at"]=(later-dt.timedelta(minutes=1)).isoformat()
        with self.assertRaises(ValueError):
            slips.build(later+dt.timedelta(minutes=3),report([]),bad,{})

    def test_verified_dnp_refunds_two_pick_but_never_becomes_win(self):
        cards=[card(i) for i in range(2)]
        state,_=slips.build(NOW,report(cards))
        data=finals(cards,25);data[next(iter(data))]="excluded"
        state,p=slips.build(NOW+dt.timedelta(hours=4),report([]),state,data)
        self.assertTrue(all(x["settlement_history"][-1]["result"]["gross_return"]==1 for x in state["records"]))
        self.assertEqual(p["performance"]["NBA"]["profit_rate"],0)
        self.assertEqual(p["probability_quality"]["exclusions"]["dnp"],1)

    def test_nontext_provider_source_cannot_poison_saved_settlements(self):
        cards = [card(i) for i in range(2)]
        now = NOW + dt.timedelta(hours=4)
        for outcome in ("dnp", "reboot"):
            with self.subTest(outcome=outcome):
                state, _ = slips.build(NOW, report(cards))
                data = finals(cards, 25)
                key = next(iter(data))
                data[key] = dict(verified=True, source=["official"], outcome=outcome)
                state, public = slips.build(now, report([]), state, data)
                self.assertTrue(all(not r["settlement_history"] for r in state["records"]))
                self.assertEqual(public["performance"]["NBA"]["settled"], 0)
                restored, _ = slips.build(now + dt.timedelta(minutes=1), report([]), state, data)
                self.assertEqual(restored, state)

                data[key]["source"] = "official"
                settled, _ = slips.build(now + dt.timedelta(minutes=2), report([]), restored, data)
                self.assertTrue(all(len(r["settlement_history"]) == 1 for r in settled["records"]))
                reloaded, _ = slips.build(now + dt.timedelta(minutes=3), report([]), settled, data)
                self.assertEqual(reloaded, settled)

    def test_only_exact_fresh_offered_payout_can_qualify(self):
        cards=[card(i,True,p=.64,calibrated=.64) for i in range(2)]
        r=report(cards,True)
        _,p=slips.build(NOW,r)
        base=next(x for x in p["comparisons"] if x["format"]=="2_power")
        self.assertIsNone(p["recommendation"]["NBA"])
        quote=dict(id="offered-1",source="PrizePicks entry detail receipt",observed_at=NOW.isoformat(),
            verified=True,offered=True,format="2_power",leg_ids=[x["leg_id"] for x in base["legs"]],payout_vector=[0,0,3])
        _,p=slips.build(NOW,r,payout_quotes=[quote])
        self.assertEqual(p["recommendation"]["NBA"]["format"],"2_power")
        self.assertTrue(p["recommendation"]["NBA"]["payout_verified"])
        self.assertFalse(p["recommendation"]["NBA"]["research_only"])
        quote["leg_ids"][0]="wrong"
        _,p=slips.build(NOW,r,payout_quotes=[quote])
        self.assertIsNone(p["recommendation"]["NBA"])

    def test_probability_stress_can_withhold_positive_point_ev(self):
        cards=[card(i,True,p=.58,calibrated=.58) for i in range(2)]
        r=report(cards,True)
        _,p=slips.build(NOW,r)
        base=next(x for x in p["comparisons"] if x["format"]=="2_power")
        quote=dict(id="offered-1",source="PrizePicks receipt",observed_at=NOW.isoformat(),verified=True,offered=True,
            format="2_power",leg_ids=[x["leg_id"] for x in base["legs"]],payout_vector=[0,0,3])
        _,p=slips.build(NOW,r,payout_quotes=[quote])
        self.assertIsNone(p["recommendation"]["NBA"])
        c=next(x for x in p["comparisons"] if x["format"]=="2_power")
        self.assertGreater(c["expected_return"],0)
        self.assertLess(c["stress"]["expected_return"],0)

    def test_latest_exact_payout_receipt_supersedes_an_older_better_offer(self):
        cards=[card(i,True,p=.64,calibrated=.64) for i in range(2)]
        r=report(cards,True)
        _,p=slips.build(NOW,r)
        base=next(x for x in p["comparisons"] if x["format"]=="2_power")
        old=dict(id="old",source="PrizePicks entry detail",observed_at=NOW.isoformat(),
                 verified=True,offered=True,format="2_power",leg_ids=[x["leg_id"] for x in base["legs"]],payout_vector=[0,0,3])
        new=dict(old,id="new",observed_at=(NOW+dt.timedelta(minutes=1)).isoformat(),payout_vector=[0,0,2])
        for quotes in ([old,new],[new,old]):
            _,p=slips.build(NOW+dt.timedelta(minutes=2),r,payout_quotes=quotes)
            row=next(x for x in p["comparisons"] if x["format"]=="2_power")
            self.assertEqual(row["payout_quote"]["id"],"new")
            self.assertLess(row["expected_return"],0)
            self.assertIsNone(p["recommendation"]["NBA"])

    def test_conflicting_simultaneous_payout_schedules_do_not_select_the_better_one(self):
        cards=[card(i,True,p=.64,calibrated=.64) for i in range(2)]
        r=report(cards,True)
        _,p=slips.build(NOW,r)
        base=next(x for x in p["comparisons"] if x["format"]=="2_power")
        a=dict(id="a",source="PrizePicks entry detail",observed_at=NOW.isoformat(),
               verified=True,offered=True,format="2_power",leg_ids=[x["leg_id"] for x in base["legs"]],payout_vector=[0,0,3])
        b=dict(a,id="b",payout_vector=[0,0,2])
        _,p=slips.build(NOW,r,payout_quotes=[a,b])
        row=next(x for x in p["comparisons"] if x["format"]=="2_power")
        self.assertFalse(row["payout_verified"])
        self.assertIsNone(p["recommendation"]["NBA"])
        self.assertTrue(any(x["code"]=="conflicting_payout_receipts" for x in p["pass_reasons"]))

    def test_corrupt_or_stale_report_fails_closed(self):
        r=report([card(1),card(2)]);r["generated"]=(NOW-dt.timedelta(hours=2)).isoformat()
        _,p=slips.build(NOW,r)
        self.assertFalse(p["comparisons"])

    def test_envelope_payout_quotes_match_and_invalid_envelope_is_audited(self):
        cards=[card(i,True,p=.64,calibrated=.64) for i in range(2)]
        r=report(cards,True)
        _,p=slips.build(NOW,r)
        base=next(x for x in p["comparisons"] if x["format"]=="2_power")
        quote=dict(id="receipt",source="PrizePicks entry detail",observed_at=NOW.isoformat(),
            verified=True,offered=True,format="2_power",leg_ids=[x["leg_id"] for x in base["legs"]],payout_vector=[0,0,3])
        _,p=slips.build(NOW,r,payout_quotes={"schema":"DAMES_PAYOUT_QUOTES_V1","quotes":[quote]})
        self.assertIsNotNone(p["recommendation"]["NBA"])
        _,p=slips.build(NOW,r,payout_quotes={"schema":"WRONG","quotes":[quote]})
        self.assertIsNone(p["recommendation"]["NBA"])
        self.assertTrue(any(x["code"]=="invalid_payout_quote_envelope" for x in p["pass_reasons"]))

    def test_all_eligible_candidates_freeze_even_when_no_slip_can_be_selected(self):
        cards=[card(i,game="same-game") for i in range(3)]
        state,p=slips.build(NOW,report(cards))
        self.assertFalse(state["records"])
        self.assertEqual(len(state["candidate_records"]),3)
        self.assertTrue(all(not x["selected_at_freeze"] for x in state["candidate_records"]))
        self.assertTrue(all(not x["qualified_at_freeze"] for x in state["candidate_records"]))
        later=NOW+dt.timedelta(hours=4)
        state,p=slips.build(later,report([]),state,finals(cards,25))
        q=p["probability_quality"]
        self.assertEqual(q["candidate_pool"]["distinct_first_predictions"],3)
        self.assertEqual(q["selected_pool"]["distinct_first_predictions"],0)
        self.assertEqual(sum(v["examples"] for v in q["candidate_pool"]["groups"].values()),3)
        self.assertEqual(q["candidate_pool"]["decision_groups"]["held_at_freeze"]["examples"],3)

    def test_candidate_first_observation_is_immutable_and_never_backfilled(self):
        cards=[card(1)]
        state,_=slips.build(NOW,report(cards))
        original=copy.deepcopy(state["candidate_records"])
        cards[0].update(line=19.5,probability_line=19.5,p=.9,observed=NOW.isoformat(),capture=NOW.isoformat())
        state,_=slips.build(NOW+dt.timedelta(minutes=1),report(cards),state)
        self.assertEqual(state["candidate_records"],original)
        bad=copy.deepcopy(state);bad["candidate_records"][0]["leg"]["p"]=.95
        with self.assertRaises(ValueError):slips.build(NOW,report(cards),bad)
        later=NOW+dt.timedelta(hours=4);r=report(cards);r["generated"]=later.isoformat()
        empty,_=slips.build(later,r,finals=finals(cards,25))
        self.assertEqual(empty["candidate_records"],[])

    def test_frozen_market_benchmark_scores_identical_verified_cases(self):
        ref=dict(status="matched",exact_line=True,probability=.55,observed_at=(NOW-dt.timedelta(minutes=2)).isoformat(),
                 books=[{"bookmaker":"licensed-book"}])
        cards=[card(1,market_reference=ref),card(2)]
        state,p=slips.build(NOW,report(cards))
        self.assertEqual(p["probability_quality"]["market_comparison"]["status"],"insufficient_matched_final_pairs")
        state,p=slips.build(NOW+dt.timedelta(hours=4),report([]),state,finals(cards,25))
        b=p["probability_quality"]["candidate_pool"]["market_comparison"]
        self.assertEqual(b["samples"],1)
        self.assertEqual(b["status"],"diagnostic_only")
        cohort=next(iter(b["by_cohort"].values()))
        self.assertAlmostEqual(cohort["model"]["brier"],(.62-1)**2)
        self.assertAlmostEqual(cohort["market"]["brier"],(.55-1)**2)
        self.assertFalse(cohort["automatically_promoted"])
        # Today's price cannot be attached retroactively to yesterday's candidate.
        old=state["candidate_records"][1]["leg"].get("market_reference")
        self.assertEqual(len(state["candidate_records"]),2)

    def test_same_fixture_with_different_provider_game_ids_is_blocked(self):
        _,p=slips.build(NOW,report([card(1,fixture="Same actual fixture"),card(2,fixture="Same actual fixture")]))
        self.assertEqual(p["comparisons"],[])

    def test_under_reboot_is_not_accepted_as_void_without_actual_stat(self):
        cards=[card(i,side=-1,probability_side=-1,models={"A":15}) for i in range(2)]
        state,_=slips.build(NOW,report(cards))
        data=finals(cards,10);data[next(iter(data))] = {"verified":True,"source":"official","outcome":"reboot"}
        state,p=slips.build(NOW+dt.timedelta(hours=4),report([]),state,data)
        self.assertEqual(p["performance"]["NBA"]["settled"],0)

    def test_three_flex_break_even_is_not_refund(self):
        cards=[card(i) for i in range(3)]
        state,_=slips.build(NOW,report(cards))
        data=finals(cards,25);data[next(iter(data))]=10
        _,p=slips.build(NOW+dt.timedelta(hours=4),report([]),state,data)
        row=next(x for x in p["performance"]["NBA"]["by_format"] if x["format"]=="3_flex")
        self.assertEqual(row["refunds"],0)
        self.assertEqual(row["break_even_returns"],1)

    def test_custom_reversion_indices_follow_offered_leg_order(self):
        cards=[card(1,line=20,probability_line=20,push_probability=.1),card(2)]
        r=report(cards)
        _,p=slips.build(NOW,r)
        base=next(x for x in p["comparisons"] if x["format"]=="2_power")
        ordered=list(reversed(base["legs"]))
        reversion={"2_power:tie@0":[0,1.1],"2_power:tie@1":[0,1.9]}
        quote=dict(id="ordered-receipt",source="PrizePicks receipt",observed_at=NOW.isoformat(),verified=True,offered=True,
                   format="2_power",leg_ids=[x["leg_id"] for x in ordered],payout_vector=[0,0,2.8],reverted_payouts=reversion)
        expected=slips._evaluate(ordered,"2_power",[0,0,2.8],reversion)
        state,p=slips.build(NOW,r,payout_quotes=[quote])
        row=next(x for x in p["comparisons"] if x["format"]=="2_power")
        self.assertTrue(row["payout_verified"])
        self.assertEqual([x["leg_id"] for x in row["legs"]],quote["leg_ids"])
        self.assertAlmostEqual(row["expected_return"],expected["expected_net_return"])
        frozen=next(x for x in state["records"] if x["format"]=="2_power")
        self.assertEqual([x["leg_id"] for x in frozen["legs"]],quote["leg_ids"])

    def test_malformed_nested_inputs_are_withheld_without_aborting(self):
        invalid=[card(1,chosen=[]),card(2,models=[]),card(3,side=1.0),card(4,probability_side=True),
                 card(5,reasons=[{}]),card(6,context=None),card(7,context={"flags":[{}]}),card(8,sport=[]),
                 card(9,stat={},push_probability=None)]
        _,p=slips.build(NOW,report(invalid))
        self.assertEqual(p["coverage"]["NBA"]["eligible"],0)
        r=report([card(1,True),card(2,True)],True);r["calibration"]=[]
        _,p=slips.build(NOW,r)
        self.assertIsNone(p["recommendation"]["NBA"])
        for r in (None,{"schema":"DAMES_LEARNING_V1","generated":NOW.isoformat(),"cards":None}):
            _,p=slips.build(NOW,r)
            self.assertFalse(p["comparisons"])
            self.assertTrue(p["pass_reasons"])
        _,p=slips.build(NOW,report([]),payout_quotes=[{"format":[],"leg_ids":[]}])
        self.assertEqual(p["payout_receipts"]["rejected"],1)

    def test_revised_probability_grid_has_separate_cohort_and_evidence(self):
        cohort="v1|NFL FPTS|A|grid_0p02_v1"
        q=card(1,sport="NFL",stat="FPTS",probability_revision="grid_0p02_v1",
               cohort=cohort,probability_cohort=cohort,push_probability=.01)
        r=report([q]);r["calibration"]={cohort:{"validated":False}}
        state,p=slips.build(NOW,r)
        self.assertEqual(p["coverage"]["NFL"]["eligible"],1)
        self.assertEqual(state["candidate_records"][0]["leg"]["probability_revision"],"grid_0p02_v1")
        q["cohort"]="v1|NFL FPTS|A";q["probability_cohort"]=q["cohort"]
        _,p=slips.build(NOW,report([q]))
        self.assertEqual(p["coverage"]["NFL"]["eligible"],0)
        r=report([card(1,side="OVER",reasons=None),card(2,cohort=123)])
        _,p=slips.build(NOW,r)
        self.assertFalse(p["comparisons"])


if __name__=="__main__":
    unittest.main()
