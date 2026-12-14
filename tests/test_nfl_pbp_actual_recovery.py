import copy
import sys
import unittest
from pathlib import Path
from datetime import datetime,timezone
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import recover_nfl_pbp_actuals as a
from nfl_reviewed_dnp import scope_key
from nfl_verified_participation import SCHEMA
from reconcile_nfl_picks import grade_finals

class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.g={"game_id":"2026_10_JAX_TEN","week":10,"home":"TEN","away":"JAX","home_score":17,"away_score":24,
                "kickoff_utc":"2026-11-15T18:00:00Z","status":"final"}
        self.gid=self.g["game_id"]; self.pid="00-0000001"; self.peer="00-0000002"
        self.scope=dict(game_id=self.gid,player_id=self.pid,player="Test Candidate",position="WR",
                        team="JAX",target="REC_YDS",line="1.5",pick="Less",captured_at="2026-11-15T17:00:00Z",
                        odds_type="standard",grade_status="player_not_in_verified_boxscore")
        self.peer_row={"team":"JAX","player_id":self.peer,"targets":1,"receptions":1,"receiving_yards":10,"receiving_tds":0}
        self.hashes={url:"a"*64 for url in a.SOURCES}
        self.snap={"schema":SCHEMA,"season":2026,"week":10,"game_id":self.gid,"player_id":self.pid,
                   "pfr_player_id":"TestCa00","team":"JAX","opponent":"TEN","offense_snaps":12,
                   "identity_source":a.REGISTRY_SOURCE,"identity_sha256":"a"*64,"snap_source":a.SNAP_SOURCE,"snap_sha256":"a"*64}
        self.now=datetime(2026,12,14,12,tzinfo=timezone.utc)
        base={"game_id":self.gid,"home_team":"TEN","away_team":"JAX","season_type":"REG","week":"10",
              "total_home_score":"17","total_away_score":"24","play_type":"no_play","posteam":"JAX","two_point_attempt":"0"}
        self.plays=[{**base,"play_id":str(i)} for i in range(1,81)]
        self.plays.append({**base,"play_id":"81","play_type":"pass","pass_attempt":"1","rush_attempt":"0",
             "sack":"0","complete_pass":"1","interception":"0","pass_touchdown":"0","receiver_player_id":self.peer,
             "passer_player_id":"00-0000003","receiving_yards":"10","passing_yards":"10","lateral_reception":"0"})
        self.team={"game_id":self.gid,"team":"JAX","opponent_team":"TEN","season":"2026","week":"10","season_type":"REG",
                   "targets":"1","receptions":"1","receiving_yards":"10","receiving_tds":"0"}
        self.previous={"schema":a.SCHEMA,"season":2026,"records":[]}
    def build(self,**kwargs):
        args=dict(pending=[self.scope],schedule={self.gid:self.g},boxes={self.gid:{self.peer:self.peer_row}},
                  invalid=set(),pbp=self.plays,teams=[self.team],participation={(self.gid,self.pid):self.snap},
                  hashes=self.hashes,previous=self.previous,now=self.now)
        args.update(kwargs);return a.build(**args)
    def test_missing_row_can_be_zero_only_after_all_sources_reconcile(self):
        doc,report=self.build()
        self.assertEqual(report["new_scoped_actuals"],1)
        recovered=a.validate_document(doc,{self.gid:self.g})
        self.assertEqual(recovered,{scope_key(self.scope):0.})
        grades,pending,_=grade_finals([self.scope],{self.gid:self.g},{self.gid:{self.peer:self.peer_row}},set(),pbp_actuals=recovered)
        self.assertEqual(grades[0]["actual"],"0");self.assertEqual(grades[0]["won"],"1");self.assertFalse(pending)
        self.assertEqual(self.build(previous=doc)[0],doc)
    def test_positive_explicit_events_require_exact_total_reconciliation(self):
        event={**self.plays[-1],"play_id":"82","receiver_player_id":self.pid,"receiving_yards":"5","passing_yards":"5"}
        team={**self.team,"targets":"2","receptions":"2","receiving_yards":"15"}
        doc,report=self.build(pbp=self.plays+[event],teams=[team])
        self.assertEqual(a.validate_document(doc,{self.gid:self.g})[scope_key(self.scope)],5.)
        self.assertFalse(self.build(pbp=self.plays+[event])[0]["records"])
    def test_existing_partial_player_row_recovers_only_missing_component(self):
        scope={**self.scope,"target":"TGT","line":"1.5"}
        candidate={"team":"JAX","player_id":self.pid,"receptions":0,"receiving_yards":0,"receiving_tds":0}
        box={self.gid:{self.peer:self.peer_row,self.pid:candidate}}
        doc,report=self.build(pending=[scope],boxes=box)
        actual=a.validate_document(doc,{self.gid:self.g})
        self.assertEqual(actual,{scope_key(scope):0.})
        grades,pending,_=grade_finals([scope],{self.gid:self.g},box,set(),pbp_actuals=actual)
        self.assertEqual(grades[0]["actual"],"0")
        self.assertFalse(pending)
        conflict={self.gid:{self.peer:self.peer_row,self.pid:{**candidate,"receptions":1}}}
        self.assertFalse(self.build(pending=[scope],boxes=conflict)[0]["records"])
    def test_reviewed_unverified_target_placeholder_can_be_recovered(self):
        scope={**self.scope,"target":"TGT","line":"1.5"}
        candidate={"team":"JAX","player_id":self.pid,"targets":0,"receptions":0,"receiving_yards":0,"receiving_tds":0,
                   "standard_recovery_only":True,"excluded_recovery_targets":["TGT"]}
        event={**self.plays[-1],"play_id":"82","receiver_player_id":self.pid,"receiving_yards":"0","passing_yards":"0","complete_pass":"0"}
        box={self.gid:{self.peer:self.peer_row,self.pid:candidate}}
        doc,_=self.build(pending=[scope],boxes=box,pbp=self.plays+[event],teams=[{**self.team,"targets":"2"}])
        actual=a.validate_document(doc,{self.gid:self.g})
        self.assertEqual(actual,{scope_key(scope):1.})
        grades,pending,_=grade_finals([scope],{self.gid:self.g},box,set(),pbp_actuals=actual)
        self.assertEqual(grades[0]["actual"],"1")
        self.assertFalse(pending)
    def test_no_absence_inference_missing_flags_laterals_or_wrong_final(self):
        cases=[{"participation":{}},{"invalid":{self.gid}},{"pbp":self.plays[:5]},
               {"teams":[{**self.team,"targets":"2"}]},
               {"pbp":self.plays[:-1]+[{**self.plays[-1],"lateral_reception":"1"}]},
               {"pbp":self.plays[:-1]+[{**self.plays[-1],"receiver_player_id":""}]},
               {"pbp":self.plays[:-1]+[{**self.plays[-1],"total_home_score":"10"}]},
               {"pbp":self.plays+[self.plays[-1]]},
               {"boxes":{self.gid:{self.peer:{**self.peer_row,"receiving_yards":11}}}}]
        for kwargs in cases:
            with self.subTest(kwargs=list(kwargs)):
                self.assertFalse(self.build(**kwargs)[0]["records"])
    def test_no_fantasy_alts_late_or_altered_scope(self):
        for key,value in (("target","FPTS"),("odds_type","demon"),("captured_at","2026-11-16T00:00:00Z")):
            self.assertFalse(self.build(pending=[{**self.scope,key:value}])[0]["records"])
        doc,_=self.build();proof=copy.deepcopy(doc);proof["records"][0]["standard_markets"][0]["actual"]=7
        with self.assertRaises(ValueError):a.validate_document(proof,{self.gid:self.g})
        recovered=a.validate_document(doc,{self.gid:self.g})
        changed={**self.scope,"line":"2.5"}
        self.assertFalse(grade_finals([changed],{self.gid:self.g},{self.gid:{self.peer:self.peer_row}},set(),pbp_actuals=recovered)[0])


class FantasyExtraRecoveryTests(unittest.TestCase):
    def setUp(self):
        import nfl_pbp_fantasy_extras as f
        self.f=f
        self.game={"game_id":"2026_10_JAX_TEN","week":10}
        self.base={k:0 for k in f.BASE_FIELDS}
        self.base.update(receptions=2,receiving_yards=17)
        self.rows=[{"game_id":self.game["game_id"],"team":"JAX","season":"2026","season_type":"REG","week":"10",
                    "player_id":f"00-{i:07d}",**{k:"0" for k in f.FANTASY_EXTRA_FIELDS}} for i in range(20)]
        self.rows[0]["fumbles_lost_total"]="1"
        self.team={k:"0" for k in f.FANTASY_EXTRA_FIELDS}
        self.team["fumbles_lost_total"]="1"
    def prove(self,rows=None,team=None):
        return self.f.prove_zero_extras(self.rows if rows is None else rows,self.team if team is None else team,
                                        self.game,"JAX","00-9999999",self.base,"a"*64)
    def test_nonnegative_team_totals_exhausted_by_other_players(self):
        proof=self.prove()
        self.assertIsNotNone(proof)
        self.assertEqual(self.f.verified_zero_extra_score(proof,self.base,"00-9999999"),3.7)
    def test_unallocated_extra_duplicate_unknown_identity_and_partial_source_are_not_zero(self):
        self.assertIsNone(self.prove(team={**self.team,"special_teams_tds":"1"}))
        self.assertIsNone(self.prove(rows=self.rows+[self.rows[0]]))
        self.assertIsNone(self.prove(rows=self.rows[1:]))
        bad=[{**self.rows[0],"player_id":""}]+self.rows[1:]
        self.assertIsNone(self.prove(rows=bad))
        self.assertIsNone(self.prove(team={k:v for k,v in self.team.items() if k!="fumbles_lost_total"}))
    def test_candidate_nonzero_extras_and_missing_base_not_admitted(self):
        self.assertIsNone(self.f.verified_zero_extra_score(self.prove(),self.base,"00-0000000"))
        self.assertIsNone(self.f.verified_zero_extra_score(self.prove(),{}, "00-9999999"))

if __name__=="__main__":unittest.main()
