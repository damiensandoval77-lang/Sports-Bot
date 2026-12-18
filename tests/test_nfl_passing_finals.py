"""Longest completion needs a complete passing play, never receiver maxima."""
import copy
import datetime as dt
import unittest
from collections import defaultdict
from unittest.mock import patch

from learning import nfl_passing_finals as p

NOW = dt.datetime(2026, 12, 18, 7, tzinfo=dt.timezone.utc)
GAME = dict(game_id="2026_15_SF_LAC", season=2026, week=15, home="LAC", away="SF",
            home_score=21, away_score=31, status="final", kickoff_utc="2026-12-18T01:15:00Z")


def fixture():
    base = dict(game_id=GAME["game_id"], season="2026", week="15", game_date="2026-12-17",
                home_team="LAC", away_team="SF", home_score="21", away_score="31")
    start = dict(base, play_id="1", qtr="1", game_seconds_remaining="3600", desc="GAME")
    end = dict(base, play_id="90", qtr="4", game_seconds_remaining="0", desc="END GAME",
               total_home_score="21", total_away_score="31")
    plays = []
    for play_id, yards in ((10, 60), (20, -3)):
        plays.append(dict(base, play_id=str(play_id), qtr="1", game_seconds_remaining=str(3600 - play_id),
                          posteam="SF", defteam="LAC", play_type="pass", pass_attempt="1", complete_pass="1",
                          incomplete_pass="0", interception="0", pass_touchdown="0", passing_yards=str(yards),
                          sack="0", two_point_attempt="0", passer_player_id="00-0037834", receiving_yards="40"))
    weekly = [dict(game_id=GAME["game_id"], season="2026", week="15", team="SF", opponent_team="LAC",
                   player_id="00-0037834", attempts="2", completions="2", passing_yards="57",
                   passing_tds="0", passing_interceptions="0", sacks_suffered="0")]
    return weekly, [start, *plays, end]


def build(weekly=None, plays=None):
    w, rows = fixture()
    return p.build(w if weekly is None else weekly, rows if plays is None else plays,
                   {GAME["game_id"]: GAME}, "a" * 64, "b" * 64)


def state(receipt=None):
    return {"football": {"observed": NOW.isoformat(), "data": {
        "passing_finals": receipt or build()}}}


class PassingFinalTests(unittest.TestCase):
    def test_lateral_uses_whole_pass_and_signed_completions_reconcile(self):
        receipt = build()["games"][GAME["game_id"]]
        self.assertEqual(p.verified(receipt, GAME), [{"team": "SF", "player_id": "00-0037834", "actual": 60}])
        weekly, plays = fixture()
        plays[1]["passing_yards"] = "-5"; plays[2]["passing_yards"] = "-3"
        weekly[0]["passing_yards"] = "-8"
        self.assertEqual(build(weekly, plays)["games"][GAME["game_id"]]["actuals"][0]["actual"], -3)

    def test_missing_or_nonfinite_direct_yards_never_borrow_receiving_value(self):
        for missing in ("", None, "NaN", True):
            weekly, plays = fixture(); plays[1]["passing_yards"] = missing
            self.assertEqual(build(weekly, plays)["games"], {})

    def test_incomplete_duplicate_and_mismatched_game_cannot_settle(self):
        for change in ("missing_play", "duplicate", "wrong_score", "wrong_team", "no_final", "wrong_date"):
            weekly, plays = fixture()
            if change == "missing_play": plays.pop(1)
            elif change == "duplicate": plays.insert(2, copy.deepcopy(plays[1]))
            elif change == "wrong_score": plays[-1]["total_home_score"] = "20"
            elif change == "wrong_team": plays[1]["home_team"] = "SF"
            elif change == "no_final": plays[-1]["desc"] = "END QUARTER 4"
            elif change == "wrong_date": plays[1]["game_date"] = "2026-12-18"
            with self.subTest(change=change): self.assertEqual(build(weekly, plays)["games"], {})

    def test_sacks_and_two_point_tries_do_not_change_passing_longest(self):
        weekly, plays = fixture()
        sack = dict(plays[1], play_id="30", complete_pass="0", sack="1", passing_yards="")
        two = dict(plays[1], play_id="40", two_point_attempt="1", passing_yards="2")
        weekly[0]["sacks_suffered"] = "1"
        result = build(weekly, [*plays[:-1], sack, two, plays[-1]])
        self.assertEqual(result["games"][GAME["game_id"]]["actuals"][0]["actual"], 60)
        weekly[0]["sacks_suffered"] = "0"
        self.assertEqual(build(weekly, [*plays[:-1], sack, two, plays[-1]])["games"], {})

    def test_box_duplicates_and_unrepresented_passer_fail_closed(self):
        weekly, plays = fixture()
        self.assertEqual(build(weekly + weekly, plays)["games"], {})
        other = dict(weekly[0], player_id="00-0036355", team="LAC", opponent_team="SF")
        self.assertEqual(build(weekly + [other], plays)["games"], {})

    def test_explicit_overtime_final_may_end_before_clock_zero(self):
        weekly, plays = fixture()
        plays[-1].update(qtr="5", game_seconds_remaining="180")
        self.assertEqual(build(weekly, plays)["games"][GAME["game_id"]]["actuals"][0]["actual"], 60)
        plays[-1]["desc"] = "END QUARTER 4"
        self.assertEqual(build(weekly, plays)["games"], {})

    def test_tied_regulation_and_same_gsis_on_both_teams_are_rejected(self):
        weekly, plays = fixture(); game = dict(GAME, home_score=31)
        for row in plays: row["home_score"] = "31"
        plays[-1]["total_home_score"] = "31"
        self.assertEqual(p.build(weekly, plays, {GAME["game_id"]: game}, "a" * 64, "b" * 64)["games"], {})
        weekly, plays = fixture()
        other = dict(weekly[0], team="LAC", opponent_team="SF")
        other_plays = [dict(row, play_id=str(30 + index * 10), posteam="LAC", defteam="SF")
                       for index, row in enumerate(plays[1:-1])]
        self.assertEqual(build(weekly + [other], [*plays[:-1], *other_plays, plays[-1]])["games"], {})

    def test_verified_just_completed_final_can_settle_before_six_hours(self):
        now = dt.datetime(2026, 12, 18, 5, tzinfo=dt.timezone.utc)
        snapshot = state(); snapshot["football"]["observed"] = now.isoformat()
        actuals = p.final_actuals(snapshot, {GAME["game_id"]: GAME}, now)
        self.assertEqual(list(actuals.values()), [60])
        snapshot["football"]["observed"] = (now + dt.timedelta(seconds=1)).isoformat()
        self.assertEqual(p.final_actuals(snapshot, {GAME["game_id"]: GAME}, now), {})
        changed = state(); changed["football"]["data"]["passing_finals"]["games"][GAME["game_id"]]["actuals"][0]["actual"] = 40
        self.assertEqual(p.final_actuals(changed, {GAME["game_id"]: GAME}, NOW), {})

    def test_refresh_requires_verified_final_and_honors_bounded_cooldown(self):
        held = [dict(sport="NFL", stat="Longest Completion", game=GAME["game_id"],
                     team="SF", pid="00-0037834", start=GAME["kickoff_utc"])]
        refs = [{"game_id": GAME["game_id"]}]
        snapshot = {"football": {"observed": (NOW - dt.timedelta(hours=2)).isoformat(), "data": {}}}
        with patch("learning.nfl_final_markets.reference_valid", side_effect=ValueError("not final")):
            self.assertFalse(p.refresh_needed(snapshot, {GAME["game_id"]: GAME}, NOW, held, refs))
        with patch("learning.nfl_final_markets.reference_valid", return_value="exact-event"):
            self.assertTrue(p.refresh_needed(snapshot, {GAME["game_id"]: GAME}, NOW, held, refs))
            self.assertFalse(p.refresh_needed(snapshot, {GAME["game_id"]: GAME}, NOW, held, refs))
            snapshot["football_passing_attempt_at"] = (NOW + dt.timedelta(days=3)).isoformat()
            self.assertTrue(p.refresh_needed(snapshot, {GAME["game_id"]: GAME}, NOW, held, refs))
            snapshot.pop("football_passing_attempt_at")
            self.assertFalse(p.refresh_needed(snapshot, {GAME["game_id"]: GAME}, NOW, held, refs * 2))

    def test_history_discards_old_receiver_derived_value_without_mutating_cache(self):
        from learning import nfl
        row = dict(game=GAME["game_id"], team="SF", id="00-0037834", kick=GAME["kickoff_utc"],
                   player="Brock Purdy", pos="QB", fg_made=0, pat_made=0, long_cmp=40)
        later = NOW + dt.timedelta(hours=1)
        old = {"football": {"observed": NOW.isoformat(), "data": {"weeks": [row], "defense": {}}}}
        with patch.object(nfl, "routes", return_value={}):
            groups, _, _ = nfl.history(old, {GAME["game_id"]: GAME}, later)
            self.assertNotIn("long_cmp", groups["SF", "00-0037834"][0])
            self.assertEqual(row["long_cmp"], 40)
            old["football"]["data"]["passing_finals"] = build()
            groups, _, _ = nfl.history(old, {GAME["game_id"]: GAME}, later)
            self.assertEqual(groups["SF", "00-0037834"][0]["long_cmp"], 60)
            self.assertEqual(row["long_cmp"], 40)

    def test_corrected_final_recomputes_scores_without_rewriting_frozen_forecasts(self):
        from learning import pipeline
        first = dict(game=GAME["game_id"], start=GAME["kickoff_utc"], sport="NFL", team="SF", pid="00-0037834",
                     stat="Longest Completion", capture="2026-12-17T22:00:00Z", saved="2026-12-17T22:01:00Z",
                     models=dict(A=42., B=43., C=44., D=45., E=46.), line=45.5, side=1,
                     p=.55, cohort="v1|NFL Longest Completion|A", reasons=[])
        store = {pipeline.identity(first): dict(first=first, quotes=[copy.deepcopy(first)])}
        original = copy.deepcopy(store); key = pipeline.key(first)
        before, _, _ = pipeline.settle(store, {key: 40}, defaultdict(list), NOW)
        after, _, _ = pipeline.settle(store, p.final_actuals(state(), {GAME["game_id"]: GAME}, NOW), defaultdict(list), NOW)
        self.assertEqual(before["NFL Longest Completion"][0]["actual"], 40)
        self.assertEqual(after["NFL Longest Completion"][0]["actual"], 60)
        self.assertEqual(store, original)


if __name__ == "__main__":
    unittest.main()
