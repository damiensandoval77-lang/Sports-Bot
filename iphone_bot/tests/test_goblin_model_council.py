"""Shared model council: synthetic research only, no network."""
import copy
import datetime as dt
import unittest
from learning import model_council as council
from learning import hit_rate_learning as learn
from iphone_bot.tests.test_goblin_hit_rate_learning import NOW, TIP, candidate, history


def offer(player,p,tier="standard",line=10.):
    r=candidate(player,p,tier)
    r["candidate"].update(sport="NBA",team="POR",line=line)
    return r


def vector(r,models):
    c,e=r["candidate"],r["model_evidence"]
    return dict(sport="NBA",game=c["game_id"],pid=c["player_id"],team=c["team"],stat=c["stat"],
        start=c["start"],capture=c["captured_at"],saved=NOW.isoformat(),revision="memory_1",
        source_forecast_reference=e["model_reference"],source_forecast_captured_at=e["forecast_captured_at"],
        models=dict(zip(council.MODELS,models)),context={"flags":[],"minutes":24},
        memory={"adjustment":0},shift=.1,line=c["line"],side=1,market_reference=None)


def report(*cards):
    return dict(schema="DAMES_LEARNING_V1",generated=NOW.isoformat(),cards=list(cards))


def schedule():
    return dict(coverage_complete=True,dates_eastern=["2026-12-19"],generated_at=NOW.isoformat(),
        games=[dict(id="401910145",start=TIP,game_state="pre",date_eastern="2026-12-19")])


class ModelCouncilTests(unittest.TestCase):
    def test_all_models_change_ordering_without_claiming_probability(self):
        a,b=offer(1,.90),offer(2,.80,"goblin",8.5)
        av,bv=vector(a,[12,8,8,8,8]),vector(b,[12,12,12,12,12])
        result=council.build({},[a,b],schedule(),NOW,{},report(av,bv),
            lambda r:dict(status="pending",actual=None))
        self.assertEqual(result["comparable"],2)
        self.assertEqual(result["eligible"],1)
        self.assertEqual(result["current"][0]["tier"],"goblin")
        self.assertEqual(result["current"][0]["votes"],5)
        self.assertIsNone(result["current"][1]["council_score"])
        self.assertFalse(result["validated"])
        self.assertFalse(result["applied_to_picks"])

    def test_exact_forecast_binding_and_stale_or_conflicting_cards_fail_closed(self):
        a=offer(1,.8)
        v=vector(a,[12]*5)
        for changed in (dict(source_forecast_reference="other"),dict(pid="2"),
                        dict(models={"A":12}),dict(models=dict(zip(council.MODELS,[13]*5))),
                        dict(saved=(NOW-dt.timedelta(hours=1)).isoformat())):
            r=council.build({},[a],schedule(),NOW,{},report({**v,**changed}),
                lambda r:dict(status="pending",actual=None))
            self.assertEqual(r["comparable"],0)
        bad={**v,"models":dict(zip(council.MODELS,[12,13,12,12,12]))}
        self.assertFalse(council.vectors(report(v,bad),NOW))

    def test_equivalent_prequote_source_publications_join_without_rewriting_original(self):
        a=offer(1,.85,"goblin",8.5)
        a["candidate"].update(player="Example Player",fixture="Away @ Home",
            source="prizepicks_partner",provider_projection_id="123",observed_at=NOW.isoformat())
        v=vector(a,[12]*5)
        old=(learn.moment(v["source_forecast_captured_at"])-dt.timedelta(hours=1)).isoformat()
        v["source_forecast_captured_at"]=old
        out=council.build({},[a],schedule(),NOW,{},report(v),lambda r:dict(status="pending"))
        self.assertEqual(out["comparable"],1)
        primary=out["prediction_view"]
        self.assertEqual(primary["mode"],"default_nba_predictions")
        self.assertFalse(primary["validated"])
        pred,=primary["predictions"]
        self.assertEqual(pred["vector_forecast_at"],old)
        self.assertEqual(pred["original_forecast_at"],a["model_evidence"]["forecast_captured_at"])
        self.assertEqual(pred["raw_estimate"],.85)
        self.assertEqual(pred["models_agree"],5)
        changed=copy.deepcopy(v)
        changed["models"]["A"]=12.01
        self.assertEqual(council.build({},[a],schedule(),NOW,{},report(changed),
            lambda r:dict(status="pending"))["comparable"],0)
        # Future-to-quote vector origins are never accepted even for equal A.
        stale=copy.deepcopy(a)
        stale["candidate"]["captured_at"]=(NOW-dt.timedelta(minutes=3)).isoformat()
        changed=copy.deepcopy(v)
        changed["source_forecast_captured_at"]=(NOW-dt.timedelta(minutes=1)).isoformat()
        self.assertEqual(council.build({},[stale],schedule(),NOW,{},report(changed),
            lambda r:dict(status="pending"))["comparable"],0)

    def test_memory_and_prices_only_when_exact_supported(self):
        a=offer(1,.85)
        v=vector(a,[12]*5)
        p=learn.fit(history(),"standard",NOW)
        market=dict(status="matched",exact_line=True,probability=.7,observed_at=NOW.isoformat(),
            books=[dict(observed_at=NOW.isoformat(),captured_at=NOW.isoformat(),probability=.7)])
        v["market_reference"]=market
        result=council.build({},[a],schedule(),NOW,{"standard":p},report(v),lambda r:dict(status="pending"))
        row=result["current"][0]
        self.assertIsNotNone(row["learned_win_mass"])
        self.assertEqual(row["sportsbook"]["probability"],.7)
        self.assertEqual(row["council_score"],min(.85,row["learned_win_mass"],.7))
        g=offer(1,.85,"goblin",8.5)
        result=council.build({},[g],schedule(),NOW,{"standard":p},report(v),lambda r:dict(status="pending"))
        row=result["current"][0]
        self.assertIsNone(row["learned_win_mass"])
        self.assertIsNone(row["sportsbook"])
        self.assertEqual(row["council_score"],.85)

    def test_rotation_or_availability_conflict_abstains(self):
        a=offer(1,.85)
        v=vector(a,[12]*5)
        for flag in ("rotation","availability"):
            v["context"]["flags"]=[flag]
            r=council.build({},[a],schedule(),NOW,{},report(v),lambda r:dict(status="pending"))
            self.assertEqual(r["eligible"],0)
            self.assertEqual(r["current"][0]["risk_flags"],[flag])

    def test_immutable_daily_comparison_grades_same_real_offers_only(self):
        a,b=offer(1,.9),offer(2,.8,"goblin",8.5)
        v,w=vector(a,[12,12,12,12,8]),vector(b,[12]*5)
        ledger={}
        r=council.build(ledger,[a,b],schedule(),NOW,{},report(v,w),
            lambda x:dict(status="pending",actual=None))
        saved=copy.deepcopy(ledger["council_daily_trials"][0])
        self.assertEqual(saved["ranks"]["raw"][0],a["id"])
        self.assertEqual(saved["ranks"]["council"][0],b["id"])
        later=NOW+dt.timedelta(hours=4)
        r=council.build(ledger,[],schedule(),later,{},None,lambda x:dict(
            status="win" if x["id"]==b["id"] else "loss",actual=12. if x["id"]==b["id"] else 8.))
        self.assertEqual(r["top"]["1"]["council"]["wins"],1)
        self.assertEqual(r["top"]["1"]["raw"]["losses"],1)
        self.assertEqual(ledger["council_daily_trials"][0],saved)
        ledger["council_daily_trials"][0]["pool"][0]["votes"]=0
        with self.assertRaises(ValueError):
            council.build(ledger,[],schedule(),later,{},None,lambda x:dict(status="pending"))

    def test_goblin_without_standard_comparator_can_enter_council_only(self):
        from iphone_bot.tests.test_goblin_candidates import GoblinTests
        from iphone_bot import publish_goblin_candidates as publisher
        f=GoblinTests()
        f.setUp()
        original,old=f.build()
        c=next(c for c in original["candidates"] if c["status"]=="eligible")
        # Build an exact synthetic current learning card from the original
        # verified fixture's frozen source model; no standard offer exists.
        models={k:c["projection"] for k in council.MODELS}
        card=dict(sport="NBA",game=c["game_id"],pid=c["player_id"],team=c["team"],stat=c["stat"],
            start=c["start"],capture=c["captured_at"],saved=f.now.isoformat(),revision="memory_1",
            source_forecast_reference=c["model_reference"],source_forecast_captured_at=c["forecast_captured_at"],
            models=models,context={"flags":[]},memory={"adjustment":0},line=None,side=0)
        d,_=publisher.build(f.board(),f.m.schedule,[f.m.report],f.m.injuries,[],
            [dict(date="2026-12-13",away="NOP",home="SAC",game_id="0022600413")],
            old,now=f.now,learning_report=dict(schema="DAMES_LEARNING_V1",
            generated=f.now.isoformat(),cards=[card]))
        self.assertEqual(d["hit_rate_selection"]["trials"],0)
        self.assertEqual(d["hit_rate_selection"]["model_council"]["comparable"],1)
