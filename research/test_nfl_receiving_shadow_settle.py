"""Focused redacted NFL shadow settlement tests."""
from datetime import datetime,timezone
import unittest

import nfl_receiving_shadow_settle as settle


class Settlement(unittest.TestCase):
    def rows(self):
        q=dict(game_id="g",player_id="p",team="A",opponent="B",target="REC",odds_type="standard",
                captured_at="2026-12-12T14:00:00Z",kickoff="2026-12-13T18:00:00Z",line="6",
                baseline_pick="More",baseline_proj=7,
                arms={a:dict(side="Less",projected=5,more_count=3,less_count=6,push_count=1) for a in settle.ARMS})
        s=dict(scope="NFL_RECEIVING_SHADOW_RESEARCH_ONLY",quote_scope="ARCHIVED_STANDARD_NOT_CURRENT_ODDS",
               captured_at="2026-12-12T16:00:00Z",forecast_draws=10,forecasts=[q])
        g=dict(season=2026,games=[dict(game_id="g",home="A",away="B",week=14,status="final",
                        kickoff_utc=q["kickoff"],home_score=31,away_score=17)])
        r=dict(q,grade_status="graded",season="2026",week="14",pick="Less",line="7",
               actual="7",won="",result="Push")
        d=datetime(2026,12,14,18,tzinfo=timezone.utc)
        return s,g,r,d

    def test_uses_immutable_line_not_current_settlement_line(self):
        s,g,r,d=self.rows()
        o=settle.report(s,g,[r],d)
        self.assertEqual(o["counts"],{"decision":1})
        self.assertEqual(o["markets"]["REC"]["models"]["baseline"]["wins"],1)
        self.assertEqual(o["markets"]["REC"]["models"]["long_chain"]["losses"],1)

    def test_immutable_push_separate(self):
        s,g,r,d=self.rows()
        r.update(actual="6",won="1",result="Less")
        o=settle.report(s,g,[r],d)
        self.assertEqual(o["counts"],{"push":1})
        self.assertIsNone(o["markets"]["REC"]["models"]["baseline"]["hit_rate"])

    def test_verified_void_separate(self):
        s,g,r,d=self.rows()
        r["grade_status"]="void_verified_inactive"
        self.assertEqual(settle.report(s,g,[r],d)["counts"],{"void":1})

    def test_alternative_even_if_exact_is_not_used(self):
        s,g,r,d=self.rows()
        r["odds_type"]="demon"
        self.assertEqual(settle.report(s,g,[r],d)["counts"],{"pending_no_verified_actual":1})

    def test_unfinalized_never_uses_outcome(self):
        s,g,r,d=self.rows()
        g["games"][0]["status"]="scheduled"
        o=settle.report(s,g,[r],d)
        self.assertEqual(o["counts"],{"pending_not_final":1})
        self.assertEqual(o["games_with_verified_actuals"],0)

    def test_conflicting_final_never_settles(self):
        s,g,r,d=self.rows()
        alt=dict(r,actual="5",won="1",result="Less")
        self.assertEqual(settle.report(s,g,[r,alt],d)["counts"],{"pending_conflicting_final":1})


if __name__=="__main__":
    unittest.main()
