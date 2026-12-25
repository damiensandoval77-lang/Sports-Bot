"""Synthetic NFL exact offered-side enrollment and final grading checks."""
import copy
import datetime as dt
import json
import unittest
from pathlib import Path

from iphone_bot import nfl_goblin_evaluation as e
from iphone_bot.tests.test_nfl_goblin_source import fixture,NOW,CAP


def ready():
    row,game=fixture()
    row.update(player="Example Player",position="WR",season="2026",week="15",pick="More",
        proj="5",p_more=".8",p_less=".15",p_push=".05",model_pct="80",injury="")
    game["week"]=15
    ev=json.loads(row["matchup_evidence"])
    ev.update(schema="NFL_OPPONENT_FEATURES_V2",calibrated=False,research_only=True,
        provider_team=row["team"],
        direction="MORE",method="NFL_MATCHUP_RESIDUAL_V2",model_id="NFL_XGB_LGBM_V1",
        artifact_sha256="a"*64,observed_at=CAP,modeled_more_probability=.8,
        modeled_less_probability=.15,modeled_push_probability=.05,selected_probability=.8,
        opponent_features={"OPP_ALLOW_FPTS_L6":12.0},model_feature_names=["OPP_ALLOW_FPTS_L6"],
        training_support=dict(verified=True,source="NFL_TRAINING_RULES_V1",target="REC",
            position="WR",position_allowed=True,history_games=12,current_season_history_games=10,
            rules={"TGT_L5":{"value":4,"minimum":2}}),
        pregame_roster_guard=dict(schema="NFL_PREGAME_ROSTER_GUARD_V1",allowed=True,
            game_id=row["game_id"],player_id=row["player_id"],team=row["team"],
            roster_team=row["team"],roster_status="ACT",observed_at=CAP,target_week=15,season=2026,
            source_sha256="b"*64,source_url="https://github.com/nflverse/nflverse-data/releases/download/weekly_rosters/roster_weekly_2026.csv"))
    row["matchup_evidence"]=json.dumps(ev)
    offer,why=e.source.validate(row,game,NOW)
    assert why is None
    return offer,row,game


class NFLEvaluationTests(unittest.TestCase):
    def test_actual_model_validator_accepts_complete_original_evidence(self):
        offer,row,game=ready()
        p,why=e.qualify(row,game,NOW)
        self.assertIsNone(why)
        self.assertEqual(p["raw_estimate"],.8)
        current,holds,saved=e.enroll({},[(offer,row,game)],NOW)
        self.assertEqual(len(current),1)
        self.assertEqual(len(saved),1)

    def test_original_direction_distribution_freshness_and_role_must_match(self):
        offer,row,game=ready()
        for changed in (dict(pick="Less"),dict(p_more=".9"),dict(model_pct="90"),dict(injury="Questionable")):
            self.assertIsNone(e.qualify({**row,**changed},game,NOW)[0])
        self.assertIsNone(e.qualify(row,game,NOW+dt.timedelta(hours=1))[0])
        ev=json.loads(row["matchup_evidence"])
        ev["training_support"]["rules"]["TGT_L5"]["value"]=1
        row["matchup_evidence"]=json.dumps(ev)
        current,holds,saved=e.enroll({},[(offer,row,game)],NOW)
        self.assertFalse(current)
        self.assertEqual(holds["production_model_validator_rejected"],1)

    def test_first_valid_contract_immutable_and_no_posttip_enrollment(self):
        offer,row,game=ready()
        ledger={}
        checker=lambda rows:[True]*len(rows)
        e.enroll(ledger,[(offer,row,game)],NOW,checker)
        first=copy.deepcopy(ledger)
        later=NOW+dt.timedelta(minutes=2)
        e.enroll(ledger,[(offer,row,game)],later,checker)
        self.assertEqual(ledger,first)
        e.enroll(ledger,[],NOW+dt.timedelta(hours=3),checker)
        self.assertEqual(ledger,first)
        ledger[e.LEDGER_KEY][0]["prediction"]["raw_estimate"]=.99
        with self.assertRaises(ValueError):e.enroll(ledger,[],later,checker)

    def test_exact_verified_final_and_no_absent_player_zero(self):
        offer,row,game=ready()
        _,_,saved=e.enroll({},[(offer,row,game)],NOW,lambda rows:[True]*len(rows))
        record=next(iter(saved.values()))
        final={**game,"status":"final","away_score":20,"home_score":17}
        now=NOW+dt.timedelta(hours=5)
        from scripts import reconcile_nfl_picks as grade
        gid,pid=row["game_id"],row["player_id"]
        boxes={gid:{pid:dict(player_id=pid,team=row["team"],receptions=5)}}
        got=e.settle(record,{gid:final},now,(grade,boxes,set(),set(),{}))
        self.assertEqual(got["status"],"win")
        self.assertEqual(got["actual"],5)
        self.assertEqual(e.summarize([got])["hit_rate"],1.)
        boxes[gid][pid]["team"]="PHI"
        self.assertEqual(e.settle(record,{gid:final},now,(grade,boxes,set(),set(),{}))["status"],"conflicting")
        self.assertEqual(e.settle(record,{gid:final},now,(grade,{gid:{}},set(),set(),{}))["status"],"pending")
        self.assertEqual(e.settle(record,{gid:final},now,(grade,{gid:{}},set(),{(gid,pid)},{}))["status"],"void")

    def test_original_goblins_get_separate_verified_lineup_voids(self):
        fixture=json.loads((Path(__file__).parent/"fixtures/nfl_goblin_final_lineup_void.json").read_text())
        game=fixture["game"]
        now=e.moment(fixture["now"])
        gid=game["game_id"]
        proof=fixture["lineup_receipt"]
        pid=proof["player_id"]
        records=fixture["records"]
        frozen=copy.deepcopy(records)
        original=copy.deepcopy(proof)
        from scripts import reconcile_nfl_picks as grade
        inputs=(grade,{gid:{}},set(),set(),{})
        candidates={(gid,pid):[proof]}
        self.assertEqual(len(records),3)
        for record in records:
            with self.subTest(stat=record["prediction"]["stat"],line=record["prediction"]["line"]):
                self.assertEqual(e.settle(record,{gid:game},now,inputs)["status"],"pending")
                got=e.settle(record,{gid:game},now,inputs,candidates)
                self.assertEqual((got["status"],got["actual"],got["reason"]),
                                 ("void",None,"verified_final_lineup_nonparticipation"))
                self.assertEqual(got["final_evidence"]["source_receipt_sha256"],proof["receipt_sha256"])
                self.assertEqual(got["final_evidence"]["original_frozen_sha256"],record["sha256"])
                self.assertEqual(got["final_evidence"]["original_offer"]["id"],record["prediction"]["id"])
                self.assertEqual(got["final_evidence_sha256"],e.source.digest(got["final_evidence"]))
                self.assertEqual(e.summarize([got])["voids"],1)
                self.assertIsNone(e.summarize([got])["hit_rate"])
        self.assertEqual(frozen,records)
        self.assertEqual(original,proof)

    def test_lineup_void_fails_closed_on_wrong_identity_scope_or_unverified_final(self):
        fixture=json.loads((Path(__file__).parent/"fixtures/nfl_goblin_final_lineup_void.json").read_text())
        game=fixture["game"]
        now=e.moment(fixture["now"])
        proof=fixture["lineup_receipt"]
        gid,pid=proof["game_id"],proof["player_id"]
        record=fixture["records"][0]
        from scripts import reconcile_nfl_picks as grade
        inputs=(grade,{gid:{}},set(),set(),{})
        def settle(candidate,current=record,box=inputs):
            return e.settle(current,{gid:game},now,box,{(gid,pid):candidate})
        def reseal(r):
            r["receipt_sha256"]=e.source.digest({k:v for k,v in r.items() if k!="receipt_sha256"})
            return r
        changed=copy.deepcopy(record)
        changed["prediction"]["line"]+=1
        for candidate in ([],[dict(proof,player="Wrong Player")],
                          [dict(proof,receipt_sha256="0"*64)],
                          [dict(proof,team=game["home"])],
                          [reseal(dict(proof,observed_at=(now+dt.timedelta(minutes=1)).isoformat()))],
                          [reseal(dict(proof,standard_markets=[m for m in proof["standard_markets"]
                              if m["target"]!=record["prediction"]["stat"]]))],
                          [proof,copy.deepcopy(proof)]):
            self.assertEqual(settle(candidate)["status"],"pending")
        self.assertEqual(settle([proof],changed)["status"],"pending")
        self.assertEqual(settle([proof],box=(grade,{gid:{}},{gid},set(),{}))["status"],"pending")
        # A scoped supplemental player row is not independent evidence of
        # absence and must not lead to this additional void.
        supplemental={gid:{pid:{"standard_recovery_only":True}}}
        self.assertEqual(settle([proof],box=(grade,supplemental,set(),set(),{}))["status"],"pending")
        fantasy=copy.deepcopy(record)
        fantasy["prediction"]["stat"]="FPTS"
        self.assertIsNone(e.lineup_void_proof(fantasy,game,now,[proof]))
