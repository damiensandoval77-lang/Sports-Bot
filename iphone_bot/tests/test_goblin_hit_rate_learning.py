"""Regression tests for outcome-trained ranking (no real offers or network)."""
import copy
import datetime as dt
import unittest

from learning import hit_rate_learning as learn

NOW=dt.datetime(2026,12,19,22,tzinfo=dt.timezone.utc)
TIP="2026-12-19T23:00:00Z"


def evidence(player, p, start, *, stat="PTS", ref="ref"):
    return dict(player_id=str(player), stat=stat, model_reference="model", projection=12.,
        forecast_captured_at=(learn.moment(start)-dt.timedelta(hours=3)).isoformat(),
        probability=dict(more=p, less=1-p, push=0., method="test", model_reference="model",
                         reference_id=ref))


def row(i,j,*,tier="standard", p=None, outcome=None):
    start=NOW-dt.timedelta(days=45-i)
    chance=p if p is not None else (.85 if j<6 else .66)
    status=outcome or ("loss" if j<6 else "win")
    e=evidence(j+1,chance,start.isoformat())
    result=dict(status=status, actual=12. if status=="win" else 8. if status=="loss" else 10.,
                final_evidence=[dict(source="synthetic")])
    return learn.sample(tier, f"{tier}-{i}-{j}", str(i), start.isoformat(),"More",10.,e,
        (start-dt.timedelta(hours=1)).isoformat(),result,NOW)


def history(tier="standard"):
    return [row(i,j,tier=tier) for i in range(40) for j in range(12)]


def candidate(player,p,tier="standard",ref="ref"):
    e=evidence(player,p,TIP,ref=ref)
    return dict(id=f"{tier}-{player}",candidate=dict(tier=tier,player_id=str(player),stat="PTS",
        game_id="401910145",start=TIP,captured_at=NOW.isoformat(),side="More",line=10.,
        probability=dict(value=p)),model_evidence=e)


class HitRateLearningTests(unittest.TestCase):
    def test_earlier_losses_reorder_later_games_without_touching_baseline(self):
        rows=history()
        original=copy.deepcopy(rows)
        report=learn.analyze(rows,"standard",NOW)
        self.assertEqual(rows,original)
        self.assertTrue(learn.valid_profile(report["profile"],"standard",NOW))
        hold=report["historical_holdout"]
        self.assertTrue(hold["sufficient_test_evidence"])
        self.assertEqual(hold["top_per_game"]["1"]["raw"]["hit_rate"],0.)
        self.assertEqual(hold["top_per_game"]["1"]["learned"]["hit_rate"],1.)
        self.assertLess(hold["learned_brier"],hold["raw_brier"])
        self.assertFalse(report["validated"])
        self.assertFalse(report["applied_to_picks"])

    def test_expanding_fixture_replay_never_relaxes_earlier_training_gates(self):
        # With 27 games, the fixed 75% split may fail the 20-game
        # requirement. Expanding evidence supports later fixtures only.
        rows=[row(i,j) for i in range(27) for j in range(12)]
        result=learn.walk_forward(rows,"standard",NOW)
        self.assertFalse(result["validated"])
        self.assertFalse(result["applied_to_picks"])
        self.assertFalse(result["sufficient_test_evidence"])  # seven later games, not eight
        self.assertEqual(result["tested"]["games"],7)
        self.assertEqual(result["tested"]["records"],84)
        self.assertEqual(result["withheld"]["insufficient_earlier_training"],240)
        self.assertLess(result["learned_brier"],result["raw_brier"])
        self.assertEqual(len({f["game"] for f in result["folds"]}),27)
        for fold in result["folds"]:
            if fold["tested"]:
                self.assertGreaterEqual(fold["training_games"],learn.MIN_GAMES)
                self.assertLessEqual(learn.moment(fold["training_through"]),
                                     learn.moment(fold["cutoff"])-learn.EMBARGO)
        # Changing a later result cannot change an earlier fitted profile.
        changed=copy.deepcopy(rows)
        changed[-1].update(status="loss",actual=8.)
        second=learn.walk_forward(changed,"standard",NOW)
        self.assertEqual(result["folds"],second["folds"])
        self.assertNotEqual(result["learned_brier"],second["learned_brier"])
        self.assertEqual(learn.walk_forward(rows,"goblin",NOW)["tested"]["records"],0)

    def test_support_tier_and_model_family_are_not_transferred(self):
        p=learn.fit(history(),"standard",NOW)
        self.assertIsNone(learn.score(row(0,1,tier="goblin"),p))
        g=learn.fit(history()[:24],"standard",NOW)
        self.assertFalse(g["bins"])
        wrong=dict(row(0,1),family="standard|PTS|other|model|ref")
        self.assertIsNone(learn.score(wrong,p))
        self.assertFalse(learn.fit(history(),"goblin",NOW)["bins"])

    def test_repeated_thresholds_voids_pushes_and_pending(self):
        rows=[row(0,1),row(0,2,outcome="push"),row(0,3,outcome="void"),
              row(0,4,outcome="pending")]
        repeated=dict(rows[0],id="duplicate",frozen_at=(learn.moment(rows[0]["frozen_at"])+
            dt.timedelta(minutes=1)).isoformat(),status="win",actual=12.)
        distinct=learn.deduplicate(rows+[repeated])
        self.assertEqual(len(distinct),4)
        self.assertEqual(learn.summarize(distinct)["hit_rate"],0.)
        self.assertEqual(learn.summarize(distinct)["pushes"],1)
        self.assertEqual(learn.summarize(distinct)["voids"],1)
        self.assertEqual(learn.summarize(distinct)["pending"],1)
        self.assertEqual(learn.analyze(rows,"standard",NOW)["profile"]["training"]["records"],2)

    def test_daily_shadow_frozen_and_no_posttip_selection(self):
        p=learn.fit(history(),"standard",NOW)
        records=[candidate(1,.85),candidate(2,.66),candidate(3,.95,"goblin")]
        schedule=dict(coverage_complete=True,dates_eastern=["2026-12-19"],generated_at=NOW.isoformat(),
            games=[dict(id="401910145",start=TIP,game_state="pre",date_eastern="2026-12-19")])
        ledger={}
        result=learn.daily_shadow(ledger,records,schedule,NOW,{"standard":p},
                                  lambda r:dict(status="pending",actual=None))
        self.assertEqual(result["frozen_days"],1)
        trial=ledger["learned_daily_trials"][0]
        self.assertEqual(trial["ranks"]["raw"][0],"standard-1")
        self.assertEqual(trial["ranks"]["learned"][0],"standard-2")
        self.assertEqual(len(trial["pool"]),2)
        frozen=copy.deepcopy(trial)
        later=NOW+dt.timedelta(hours=4)
        result=learn.daily_shadow(ledger,[],schedule,later,{},lambda r:dict(
            status="win" if r["id"]=="standard-2" else "loss",
            actual=12. if r["id"]=="standard-2" else 8.))
        self.assertEqual(ledger["learned_daily_trials"][0],frozen)
        self.assertEqual(result["top"]["1"]["learned"]["wins"],1)
        self.assertEqual(result["top"]["1"]["raw"]["losses"],1)
        self.assertIsNone(learn.shadow_snapshot(records,schedule,later,{"standard":p}))
        ledger["learned_daily_trials"][0]["pool"][0]["raw"]=.1
        with self.assertRaises(ValueError):
            learn.daily_shadow(ledger,[],schedule,later,{},lambda r:dict(status="pending"))

    def test_stale_or_tampered_profile_cannot_rank(self):
        p=learn.fit(history(),"standard",NOW)
        report=dict(generated=NOW.isoformat(),nba_frozen_probability_review=dict(
            hit_rate_learning=dict(profile=p)))
        self.assertEqual(learn.standard_profile(report,NOW),p)
        self.assertIsNone(learn.standard_profile(report,NOW+dt.timedelta(hours=2)))
        p["training"]["records"]=9999
        self.assertIsNone(learn.standard_profile(report,NOW))

    def test_real_goblin_publisher_learns_from_verified_settlement_only(self):
        from iphone_bot.tests.test_goblin_candidates import GoblinTests
        f=GoblinTests()
        f.setUp()
        report,ledger=f.build()
        self.assertEqual(report["hit_rate_learning"]["profile"]["training"]["records"],0)
        later=f.now+dt.timedelta(hours=18)
        report,_=f.build(ledger,now=later,finals=[f.final(11)])
        learning=report["hit_rate_learning"]
        self.assertEqual(learning["outcomes"]["wins"],1)
        self.assertEqual(learning["profile"]["training"]["records"],1)
        self.assertFalse(learning["profile"]["bins"])
        self.assertFalse(learning["validated"])
