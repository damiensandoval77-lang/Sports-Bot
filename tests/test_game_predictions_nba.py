import copy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest

from game_predictions import nba


UTC = timezone.utc
NOW = datetime(2026, 12, 18, 20, tzinfo=UTC)


def fixture_history():
    rows = []
    pairs = [("BOS", "NYK"), ("GSW", "MIA"), ("DEN", "DET")]
    for day in range(18):
        for index, (home, away) in enumerate(pairs):
            start = NOW - timedelta(days=36-day*2, hours=2-index)
            hs = 115 + (8 if day % 2 == 0 else 0) + index + day % 3
            aws = 106 + index + day % 4
            players = {str(200+i): dict(PTS=5, m=40, s=1) for i in range(5)}
            if day % 2 == 0:
                players["100"] = dict(PTS=hs-25, m=40, s=1)
            else:
                players["101"] = dict(PTS=hs-25, m=40, s=1)
            away_players = {str(300+i): dict(PTS=aws if i == 0 else 0, m=48, s=1) for i in range(5)}
            rows.append(dict(sport="NBA", game_id=str(401900000+day*3+index), home=home, away=away,
                             start=start.isoformat(), observed_at=(start+timedelta(hours=7)).isoformat(),
                             completed_at=(start+timedelta(hours=3)).isoformat(), status="final",
                             home_score=hs, away_score=aws, game_minutes=48, neutral_site=False,
                             home_stats=dict(possessions=99+day % 3, players=players, complete_player_boxscore=True),
                             away_stats=dict(possessions=101+day % 3, players=away_players, complete_player_boxscore=True),
                             venue=dict(latitude=42.3-index, longitude=-71.1-index, source="fixture"),
                             source="verified-fixture"))
    return rows


def game():
    return dict(sport="NBA", game_id="401999999", home="BOS", away="NYK", status="scheduled",
                start=(NOW+timedelta(hours=4)).isoformat(), neutral_site=False,
                venue=dict(latitude=42.3, longitude=-71.1, source="fixture"))


def report(players):
    return dict(injury_report=dict(status="OFFICIAL_NBA_REPORT_VERIFIED", injury_data_verified=True,
                generated_at=(NOW-timedelta(minutes=20)).isoformat(), report_issued_at=(NOW-timedelta(minutes=30)).isoformat(),
                source_pdf="https://ak-static.cms.nba.com/referee/injury/test.pdf", players=players))


class NBAGameForecastTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.history = fixture_history()

    def predict(self, g=None, history=None, context=None, now=NOW):
        return nba.forecast(g or game(), self.history if history is None else history, context, now=now)

    def test_scores_total_margin_and_uncertainty_are_coherent(self):
        r = self.predict()
        self.assertEqual(r["status"], "ready")
        p = r["projection"]
        self.assertAlmostEqual(p["home_score"] + p["away_score"], p["total"], places=3)
        self.assertAlmostEqual(p["home_score"] - p["away_score"], p["home_margin"], places=3)
        self.assertFalse(r["calibrated"])
        self.assertTrue(r["research_only"])
        self.assertGreater(r["uncertainty"]["home_sd"], 0)
        self.assertEqual(r["training"]["games"], 54)

    def test_future_target_live_and_unobserved_results_do_not_leak(self):
        baseline = self.predict()
        extras = []
        for index, kind in enumerate(("target", "live", "future", "future_observation", "future_completion")):
            row = copy.deepcopy(self.history[0])
            row["game_id"] = str(401999900+index)
            row["home_score"] = 210
            if kind == "target":
                row["game_id"] = game()["game_id"]
            elif kind == "live":
                row["status"] = "live"
            elif kind == "future":
                row["start"] = (NOW+timedelta(days=1)).isoformat()
            elif kind == "future_observation":
                row["observed_at"] = (NOW+timedelta(hours=1)).isoformat()
            else:
                row["completed_at"] = (NOW+timedelta(hours=1)).isoformat()
            extras.append(row)
        self.assertEqual(self.predict(history=self.history+extras), baseline)

    def test_bookmaker_values_cannot_change_the_score_model(self):
        g = dict(game(), moneyline={"home": -9999}, spread=-45, total=375, model_projection=200)
        self.assertEqual(self.predict(g)["projection"], self.predict()["projection"])

    def test_neutral_fixture_swaps_symmetrically(self):
        original = dict(game(), neutral_site=True)
        swapped = dict(original, home=original["away"], away=original["home"])
        a, b = self.predict(original)["projection"], self.predict(swapped)["projection"]
        self.assertEqual(a["home_score"], b["away_score"])
        self.assertEqual(a["away_score"], b["home_score"])
        self.assertEqual(a["home_margin"], -b["home_margin"])

    def test_no_forecast_after_tip_or_for_non_nba(self):
        for patch in ({"start": NOW.isoformat()}, {"sport": "NFL"}, {"status": "live"}, {"home": "NYK"}):
            r = self.predict(dict(game(), **patch))
            self.assertEqual(r["status"], "unavailable")
            self.assertIsNone(r["projection"])

    def test_low_history_withheld(self):
        r = self.predict(history=self.history[:8])
        self.assertEqual(r["status"], "insufficient_history")
        self.assertIsNone(r["projection"])

    def test_duplicate_and_conflicting_finals(self):
        self.assertEqual(self.predict(history=self.history+[self.history[0]]), self.predict())
        conflict = dict(self.history[0], home_score=self.history[0]["home_score"]+1)
        rows = nba._history(self.history+[conflict], NOW)
        self.assertNotIn(conflict["game_id"], {r["game_id"] for r in rows})
        self.assertEqual(len(rows), 53)

    def test_score_only_history_cannot_invent_pace(self):
        rows = [dict(r, home_stats={}, away_stats={}) for r in self.history]
        self.assertEqual(self.predict(history=rows)["status"], "insufficient_history")

    def test_rest_and_travel_use_observed_schedule(self):
        r = self.predict()
        f = r["features"]["teams"]["BOS"]
        self.assertEqual(f["rest"]["status"], "available")
        self.assertGreater(f["rest"]["hours"], 0)
        self.assertEqual(f["travel"]["kilometers"], 0)
        missing = self.predict({k:v for k,v in game().items() if k != "venue"})
        f = missing["features"]["teams"]["BOS"]["travel"]
        self.assertEqual(f["status"], "venue_coordinates_unavailable")
        self.assertIsNone(f["kilometers"])
        self.assertEqual(f["rating_change"], 0)

    def test_verified_out_uses_prior_presence_association(self):
        context = report([dict(player_id="100", team="BOS", game_date="2026-12-18", status="Out")])
        r = self.predict(context=context)
        a = r["features"]["teams"]["BOS"]["availability"]
        self.assertEqual(a["out_player_ids"], ["100"])
        self.assertEqual(len(a["effects"]), 1)
        self.assertLess(a["rating_change"], 0)
        self.assertLess(r["projection"]["home_score"], self.predict()["projection"]["home_score"])
        self.assertFalse(a["causal_effect_established"])

    def test_wrong_day_stale_future_or_unverified_injuries_do_not_apply(self):
        base = self.predict()["projection"]
        for mode in ("wrong_day", "stale", "future", "unverified"):
            context = report([dict(player_id="100", team="BOS", game_date="2026-12-18", status="Out")])
            r = context["injury_report"]
            if mode == "wrong_day":
                r["players"][0]["game_date"] = "2026-12-19"
            elif mode == "stale":
                r["report_issued_at"] = (NOW-timedelta(hours=12)).isoformat()
            elif mode == "future":
                r["generated_at"] = (NOW+timedelta(minutes=1)).isoformat()
            else:
                r["injury_data_verified"] = False
            self.assertEqual(self.predict(context=context)["projection"], base)

    def test_questionable_is_uncertainty_not_assumed_out(self):
        context = report([dict(player_id="100", team="BOS", game_date="2026-12-18", status="Questionable")])
        r = self.predict(context=context)
        self.assertEqual(r["projection"], self.predict()["projection"])
        self.assertGreater(r["uncertainty"]["home_sd"], self.predict()["uncertainty"]["home_sd"])

    def test_long_absent_player_not_subtracted_without_presence_support(self):
        context = report([dict(player_id="999", team="BOS", game_date="2026-12-18", status="Out")])
        r = self.predict(context=context)
        self.assertEqual(r["projection"], self.predict()["projection"])
        self.assertIn("999", r["features"]["teams"]["BOS"]["availability"]["unsupported_impact_player_ids"])

    def test_lineup_requires_five_exact_ids_time_and_no_out_conflict(self):
        row = dict(team="BOS", player_ids=["100", "200", "201", "202", "203"],
                   start=game()["start"], observed_at=(NOW-timedelta(minutes=10)).isoformat(), confirmed=True, source="fixture")
        r = self.predict(context={"lineups":[row]})
        a = r["features"]["teams"]["BOS"]["availability"]
        self.assertEqual(a["lineup"]["status"], "confirmed")
        context = report([dict(player_id="100", team="BOS", game_date="2026-12-18", status="Out")])
        context["lineups"] = [row]
        self.assertEqual(self.predict(context=context)["features"]["teams"]["BOS"]["availability"]["lineup"]["status"], "conflicting")
        for invalid in (dict(row, start=(NOW+timedelta(days=1)).isoformat()), dict(row, player_ids=[{}]*5), dict(row, confirmed=False)):
            a = self.predict(context={"lineups":[invalid]})["features"]["teams"]["BOS"]["availability"]
            self.assertEqual(a["lineup"]["status"], "unconfirmed")

    def test_malformed_context_and_history_are_withheld(self):
        bad = dict(self.history[0], home_stats={"possessions":float("nan")})
        self.assertEqual(self.predict(history=self.history+[bad])["status"], "ready")
        self.assertEqual(self.predict(context={"injury_report":None,"lineups":None,"roster_departures":None})["status"], "ready")

    def test_source_adapter_preserves_source_clock_and_rejects_partial_boxscore(self):
        first = self.history[0]
        teams = {}
        for side in ("home", "away"):
            s = first[side+"_stats"]
            teams[first[side]] = dict(score=first[side+"_score"], poss=s["possessions"], players=s["players"])
        raw = dict(home=first["home"], away=first["away"], start=first["start"], teams=teams)
        source = {"hoops":{"observed":NOW.isoformat(), "data":{first["game_id"]:raw}}}
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"data/model_lab/feeds.json";path.parent.mkdir(parents=True)
            path.write_text(json.dumps(source))
            r=nba.history_from_sources(d,NOW)
            self.assertEqual(len(r),1)
            self.assertEqual(r[0]["observed_at"],NOW.isoformat())
            self.assertIsNone(r[0]["completed_at"])
            source["hoops"]["data"][first["game_id"]]["teams"][first["home"]]["score"]+=1
            path.write_text(json.dumps(source))
            self.assertEqual(nba.history_from_sources(d,NOW),[])


if __name__ == "__main__":
    unittest.main()
