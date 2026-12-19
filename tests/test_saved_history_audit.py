"""History archive regression tests: synthetic evidence, no provider calls."""
import datetime as dt
import unittest
from scripts import publish_saved_history_audit as h


class HistoryAuditTests(unittest.TestCase):
    def primary(self, **change):
        row=dict(player="Test Player",player_id="123",team="POR",game="Away @ Home",
            start="2026-12-19T23:00:00Z",captured_at="2026-12-19T20:00:00Z",
            market_updated="2026-12-19T19:00:00Z",stat="PTS",line=20.5,projection=23,
            estimated_hit_chance={"modeled_direction":"More"},pickem_tier="standard",
            standard_line_two_sided_verified=True,research_only=True,grade="GRADED",
            actual=19,direction_hit=False,final_source="NBA_CDN_FINAL",source_game_id="0022601234")
        row.update(change)
        return h.nba_old("nba-primary",row,"original#1")

    def quote(self, **change):
        q=dict(id="old",player="Test Player",team="POR",game="Away @ Home",stat="PTS",
            starts_at="2026-12-19T23:00:00Z",observed_at="2026-12-19T18:00:00Z",
            source_generated_at="2026-12-19T18:10:00Z",tier="goblin",
            source="independent_prizepicksapi_com",is_demo=False,line=17.5)
        q.update(change)
        return q

    def test_historical_tier_is_not_verified_offer_and_outcome_is_not_overwritten(self):
        row=self.primary()
        self.assertEqual(row["evidence"],"verified_original_final")
        h.nba_replay([row],[self.quote()],[])
        self.assertEqual(row["result"],"loss")
        self.assertEqual(row["alt_result"],"win")
        self.assertEqual(row["replay"],"historical_tier_side_unverified")

    def test_future_mismatched_demo_or_no_source_quote_never_replays(self):
        for change in (dict(source_generated_at="2026-12-19T21:00:00Z"),
                       dict(team="LAL"),dict(player="Other Player"),
                       dict(is_demo=True),dict(line=22.5)):
            row=self.primary()
            h.nba_replay([row],[self.quote(**change)],[])
            self.assertIsNone(row["alt"])

    def test_inconsistent_result_or_unverified_original_does_not_replay(self):
        for change in (dict(final_source="unknown"),dict(direction_hit=True),
                       dict(captured_at="2026-12-20T00:00:00Z")):
            row=self.primary(**change)
            h.nba_replay([row],[self.quote()],[])
            self.assertIsNone(row["alt"])

    def test_verified_side_requires_earlier_freeze_and_matching_final(self):
        row=self.primary()
        g=dict(row,tier="goblin",line=17.5,result="win",captured="2026-12-19T18:30:00+00:00",
               evidence="verified_offered_side_and_final",reference="actual#offer")
        h.nba_replay([row],[],[g])
        self.assertEqual(row["replay"],"verified_side")
        self.assertEqual(row["alt_result"],"win")
        bad=self.primary()
        h.nba_replay([bad],[],[dict(g,final_ids=("different-game",))])
        self.assertEqual(bad["replay"],"conflicting_final_evidence")
        self.assertIsNone(bad["alt"])

    def test_pass_unknown_side_and_quarantine_are_not_inferred(self):
        row=self.primary(estimated_hit_chance={})
        h.nba_replay([row],[self.quote()],[])
        self.assertIsNone(row["side"])
        self.assertIsNone(row["alt"])
        self.assertEqual(len(h.compact(row)),len(h.FIELDS))
        self.assertEqual(h.stored_status("quarantined_team_conflict"),"excluded")
