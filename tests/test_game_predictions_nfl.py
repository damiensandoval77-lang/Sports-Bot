"""Behavioral checks for NFL team forecasting, source identity and chronology."""
import copy
import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest

from game_predictions import nfl

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 18, 23, tzinfo=UTC)


def fixtures():
    teams = ["BUF", "CHI", "SEA", "PHI", "BAL", "PIT", "KC", "NE"]
    strength = dict(zip(teams, [7, -4, 4, -2, 3, 1, 2, -3]))
    sites = {t: dict(latitude=30 + i, longitude=-75 - i, source="fixture venue", observed_at="2026-09-01T00:00:00+00:00") for i, t in enumerate(teams)}
    output = []
    for week in range(10):
        rotated = [teams[0]] + teams[1 + week % 7:] + teams[1:1 + week % 7]
        for match in range(4):
            home, away = rotated[match], rotated[-1 - match]
            if week % 2:
                home, away = away, home
            start = NOW - dt.timedelta(days=(10 - week) * 7 - 1)
            hscore = 23 + strength[home] - strength[away] // 3 + (week + match) % 5 - 2
            ascore = 21 + strength[away] - strength[home] // 3 - (week + match) % 5 + 2
            output.append(dict(sport="NFL", game_id=f"past-{week}-{match}", home=home, away=away,
                start=start.isoformat(), status="final", home_score=hscore, away_score=ascore,
                observed_at=(start + dt.timedelta(hours=4)).isoformat(), source="verified fixture final",
                completed_at=(start + dt.timedelta(hours=3, minutes=20)).isoformat(), neutral_site=False,
                venue=sites[home], season_type="REG", source_digest=f"fixture-{week}-{match}",
                home_stats=dict(plays=60 + week % 5, pass_plays=35 + week % 5, primary_qb=home + "-QB"),
                away_stats=dict(plays=62 + week % 3, pass_plays=36 + week % 3, primary_qb=away + "-QB")))
    game = dict(sport="NFL", game_id="2026_15_CHI_BUF", home="BUF", away="CHI",
        start=(NOW + dt.timedelta(days=2)).isoformat(), status="scheduled", season_type="REG", venue=sites["BUF"])
    return game, output


class NFLForecastTests(unittest.TestCase):
    def setUp(self):
        self.game, self.history = fixtures()

    def run_forecast(self, game=None, history=None, context=None, now=NOW):
        return nfl.forecast(game or self.game, self.history if history is None else history, context, now=now)

    def test_ready_scores_are_coherent_and_research_only(self):
        prior = copy.deepcopy(self.history)
        result = self.run_forecast()
        self.assertEqual(result["status"], "ready")
        self.assertGreater(result["projection"]["home_score"], result["projection"]["away_score"])
        p = result["projection"]
        self.assertAlmostEqual(p["home_score"] + p["away_score"], p["total"], places=3)
        self.assertAlmostEqual(p["home_score"] - p["away_score"], p["home_margin"], places=3)
        self.assertTrue(result["research_only"])
        self.assertFalse(result["calibrated"])
        self.assertEqual(result["features"]["tempo"]["status"], "observed_scrimmage_plays")
        self.assertEqual(self.history, prior)
        json.dumps(result, allow_nan=False)

    def test_no_market_line_enters_independent_score_forecast(self):
        result = self.run_forecast()
        priced = dict(self.game, line=-35.5, total=100.5, moneyline={"home": -5000}, sportsbook={"home_score": 60})
        self.assertEqual(result["projection"], self.run_forecast(priced)["projection"])

    def test_future_live_target_and_late_observations_cannot_change_forecast(self):
        result = self.run_forecast()
        rows = []
        for change in [dict(game_id=self.game["game_id"]), dict(status="live"),
                       dict(start=(NOW + dt.timedelta(days=1)).isoformat()),
                       dict(observed_at=(NOW + dt.timedelta(seconds=1)).isoformat()),
                       dict(sport="NBA"), dict(season_type="PRE")]:
            rows.append(dict(self.history[-1], home_score=99, away_score=0, **change))
        later = self.run_forecast(history=self.history + rows)
        self.assertEqual(result["projection"], later["projection"])
        self.assertEqual(result["uncertainty"], later["uncertainty"])
        self.assertEqual(later["training"]["games"], 40)

    def test_duplicate_rows_do_not_increase_support(self):
        result = self.run_forecast()
        duplicate = self.run_forecast(history=self.history + copy.deepcopy(self.history))
        self.assertEqual(duplicate["training"]["games"], 40)
        self.assertEqual(result["projection"], duplicate["projection"])
        self.assertEqual(duplicate["training"]["excluded"]["duplicate"], 40)

    def test_conflicting_final_quarantines_both_rows(self):
        conflicted = dict(self.history[-1], home_score=100)
        result = self.run_forecast(history=self.history + [conflicted])
        removed = self.run_forecast(history=self.history[:-1])
        self.assertEqual(result["projection"], removed["projection"])
        self.assertEqual(result["training"]["excluded"]["conflicting_fixture"], 1)

    def test_one_id_cannot_attest_to_two_games(self):
        conflicting = dict(self.history[-1], game_id=self.history[0]["game_id"])
        result = self.run_forecast(history=self.history[:-1] + [conflicting])
        removed = self.run_forecast(history=self.history[1:-1])
        self.assertEqual(result["projection"], removed["projection"])
        self.assertEqual(result["training"]["excluded"]["conflicting_game_id"], 2)

    def test_score_only_fallback_never_invents_plays(self):
        history = [{k: v for k, v in r.items() if k not in ("home_stats", "away_stats")} for r in self.history]
        result = self.run_forecast(history=history)
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["features"]["efficiency"]["unit"], "points_per_game")
        self.assertIsNone(result["features"]["tempo"]["home_projected_plays"])

    def test_small_stale_and_started_inputs_are_not_ready(self):
        self.assertEqual(self.run_forecast(history=self.history[:4])["status"], "insufficient_history")
        self.assertEqual(self.run_forecast(game=dict(self.game, status="live"))["status"], "unavailable")
        self.assertEqual(self.run_forecast(now=NOW + dt.timedelta(days=3))["status"], "unavailable")
        shifted = [{**r, "start": (nfl._stamp(r["start"]) - dt.timedelta(days=50)).isoformat()} for r in self.history]
        self.assertEqual(self.run_forecast(history=shifted)["status"], "insufficient_history")

    def test_neutral_venue_removes_home_bonus(self):
        result = self.run_forecast()
        neutral = self.run_forecast(game=dict(self.game, neutral_site=True))
        self.assertEqual(neutral["features"]["home_field"]["margin_points"], 0)
        self.assertAlmostEqual(result["projection"]["home_margin"] - neutral["projection"]["home_margin"],
            result["features"]["home_field"]["margin_points"], delta=.003)

    def test_neutral_swapped_fixture_swaps_scores(self):
        game = dict(self.game, neutral_site=True, venue=None)
        result = self.run_forecast(game=game)
        swapped = self.run_forecast(game=dict(game, home="CHI", away="BUF"))
        self.assertEqual(result["projection"]["home_score"], swapped["projection"]["away_score"])
        self.assertEqual(result["projection"]["away_score"], swapped["projection"]["home_score"])

    def test_rest_and_known_distance_are_reported_without_itinerary_claim(self):
        history = copy.deepcopy(self.history)
        for row in history:
            if row["game_id"] == next(r["game_id"] for r in reversed(history) if "BUF" in (r["home"], r["away"])):
                row["start"] = (nfl._stamp(row["start"]) - dt.timedelta(days=2)).isoformat()
        result = self.run_forecast(history=history)
        self.assertGreater(result["features"]["rest"]["home_days"], result["features"]["rest"]["away_days"])
        self.assertGreater(result["features"]["rest"]["margin_points"], 0)
        self.assertEqual(result["features"]["travel"]["home_km"], 0)
        self.assertGreater(result["features"]["travel"]["away_km"], 0)

    def test_unknown_travel_is_null_not_zero(self):
        result = self.run_forecast(game=dict(self.game, venue=None))
        self.assertIsNone(result["features"]["travel"]["away_km"])
        self.assertEqual(result["features"]["travel"]["status"], "unavailable_coordinates")

    def qb(self, pid="BUF-QB", **values):
        return dict(game_id=self.game["game_id"], team="BUF", player_id=pid, confirmed=True,
                    verified=True, source="https://www.buffalobills.com/", observed_at=NOW.isoformat(), **values)

    def test_unconfirmed_qb_is_not_marked_confirmed(self):
        result = self.run_forecast()
        q = result["features"]["quarterback"]["home"]
        self.assertEqual(q["status"], "unconfirmed")
        self.assertIsNone(q["confirmed_player_id"])

    def test_confirmed_qb_change_with_no_history_is_a_hold(self):
        result = self.run_forecast(context={"starting_qbs": [self.qb("NEW-QB")]})
        self.assertTrue(result["availability_hold"])
        self.assertIn("home_qb_change_unmodeled", result["hold_reasons"])
        self.assertEqual(result["features"]["quarterback"]["home"]["adjustment_points"], 0)

    def test_verified_primary_qb_inactive_is_a_hold(self):
        inactive = self.qb()
        inactive.update(status="out", confirmed=False)
        result = self.run_forecast(context={"injuries": [inactive]})
        self.assertTrue(result["availability_hold"])
        self.assertEqual(result["features"]["quarterback"]["home"]["status"], "recent_primary_inactive_replacement_unconfirmed")

    def test_non_qb_injury_has_no_fabricated_point_deduction(self):
        result = self.run_forecast()
        injured = self.run_forecast(context={"injuries": [dict(self.qb("BUF-WR"), status="out")]})
        self.assertEqual(result["projection"], injured["projection"])
        self.assertFalse(injured["features"]["injuries"]["home"]["numeric_non_qb_adjustment"])

    def test_untrusted_wrong_game_and_late_availability_are_ignored(self):
        base = self.run_forecast()
        for changes in ({"verified": False}, {"game_id": "different"}, {"observed_at": (NOW + dt.timedelta(hours=1)).isoformat()}):
            item = dict(self.qb("NEW-QB"), **changes)
            result = self.run_forecast(context={"starting_qbs": [item]})
            self.assertEqual(base["projection"], result["projection"])
            self.assertEqual(result["features"]["quarterback"]["home"]["status"], "unconfirmed")

    def test_same_team_qb_history_can_change_score_without_future_data(self):
        history = copy.deepcopy(self.history)
        for row in history[:24]:
            for side in ("home", "away"):
                if row[side] == "BUF":
                    row[side + "_stats"]["primary_qb"] = "BACKUP"
                    row[side + "_score"] = 10
        base = self.run_forecast(history=history)
        changed = self.run_forecast(history=history, context={"starting_qbs": [self.qb("BACKUP")]})
        self.assertLess(changed["projection"]["home_score"], base["projection"]["home_score"])
        self.assertEqual(changed["features"]["quarterback"]["home"]["status"], "confirmed_change_historical_adjustment")

    def weather_context(self):
        return dict(game_id=self.game["game_id"], venue=dict(self.game["venue"], roof="outdoors"),
            weather=dict(at=NOW.isoformat(), issued=NOW.isoformat(), start=self.game["start"],
                source="https://api.weather.gov/", wind=35, temp=10))

    def test_weather_changes_outdoor_score_only_with_exact_fresh_evidence(self):
        base = self.run_forecast()
        context = self.weather_context()
        result = self.run_forecast(context=context)
        self.assertLess(result["projection"]["total"], base["projection"]["total"])
        self.assertEqual(result["features"]["weather"]["score_multiplier"], .925)
        for changes in ({"at": (NOW - dt.timedelta(hours=9)).isoformat()}, {"start": "2026-12-24T00:00:00Z"}, {"wind": None}):
            changed = copy.deepcopy(context); changed["weather"].update(changes)
            self.assertEqual(self.run_forecast(context=changed)["projection"], base["projection"])
        covered = copy.deepcopy(context); covered["venue"]["roof"] = "dome"
        self.assertEqual(self.run_forecast(context=covered)["projection"], base["projection"])

    def test_future_or_wrong_game_venue_context_does_not_change_prediction(self):
        base = self.run_forecast()
        context = self.weather_context(); context["game_id"] = "wrong"
        self.assertEqual(self.run_forecast(context=context)["projection"], base["projection"])
        context = self.weather_context(); context["venue"]["observed_at"] = (NOW + dt.timedelta(hours=1)).isoformat()
        result = self.run_forecast(context=context)
        self.assertEqual(result["features"]["weather"]["status"], "unavailable_or_stale")

    def test_empirical_score_support_and_tie_rules(self):
        result = self.run_forecast()
        self.assertEqual(result["model"], "NFL_GAME_V2")
        support = result["uncertainty"]["score_support"]
        self.assertEqual(sum(support.values()), 80)
        self.assertTrue(all(str(int(k)) == k and v > 0 for k, v in support.items()))
        self.assertTrue(result["tie_allowed"])
        post = self.run_forecast(game=dict(self.game, season_type="POST"))
        self.assertFalse(post["tie_allowed"])
        unknown = self.run_forecast(game=dict(self.game, game_id="espn-123", season_type=""))
        self.assertIsNone(unknown["tie_allowed"])
        self.assertIn("season_type_unknown", unknown["hold_reasons"])

    def test_final_tie_prior_uses_eligible_observed_regular_finals(self):
        history = copy.deepcopy(self.history)
        history[0].update(home_score=21, away_score=21)
        # Postseason and unknown season rows may support score fitting, but not
        # a regular-season final-tie denominator. Invalid or late finals cannot
        # enter either the numerator or denominator.
        history[1]["season_type"] = "POST"
        history[2]["season_type"] = "unknown"
        excluded = [dict(history[3], game_id="late-tie", home_score=21, away_score=21,
            observed_at=(NOW + dt.timedelta(hours=1)).isoformat()),
            dict(history[3], game_id="invalid-post-tie", season_type="POST", home_score=21, away_score=21)]
        result = self.run_forecast(history=history + excluded)
        evidence = result['uncertainty']['tie_evidence']
        expected = [r for r in history if r['season_type'] == 'REG']
        tied = sum(r['home_score'] == r['away_score'] for r in expected)
        self.assertEqual(evidence['games'], 38)
        self.assertEqual(evidence['ties'], tied)
        self.assertAlmostEqual(result['uncertainty']['final_tie_probability'], (tied+.5)/39)
        self.assertFalse(evidence['calibrated'])
        post = self.run_forecast(game=dict(self.game, season_type='POST'), history=history)
        self.assertEqual(post['uncertainty']['final_tie_probability'], 0)

    def test_no_regular_history_cannot_supply_a_half_probability_tie_prior(self):
        history = [dict(r, season_type="unknown") for r in self.history]
        result = self.run_forecast(history=history)
        self.assertIsNone(result['uncertainty']['final_tie_probability'])
        self.assertTrue(result['availability_hold'])
        self.assertIn('insufficient_regular_season_final_tie_evidence', result['hold_reasons'])

    def test_conflicting_historical_season_type_cannot_change_tie_denominator_by_order(self):
        conflict = dict(self.history[0], season_type='POST')
        first = self.run_forecast(history=self.history + [conflict])
        second = self.run_forecast(history=[conflict] + self.history)
        self.assertEqual(first['uncertainty']['tie_evidence'], second['uncertainty']['tie_evidence'])
        self.assertEqual(first['training']['games'], 39)

    def test_confirmed_unmodeled_qb_change_widens_sampled_empirical_distribution(self):
        from game_predictions.common import simulate
        history = copy.deepcopy(self.history)
        for i, row in enumerate(history):
            row['home_score'] = max(0, row['home_score'] + (-9, 6, 12, -7, 0)[i % 5])
            row['away_score'] = max(0, row['away_score'] + (9, -5, 3, -8, 1)[i % 5])
        base = self.run_forecast(history=history)
        held = self.run_forecast(history=history, context={"starting_qbs": [self.qb("NEW-QB")]})
        self.assertTrue(held['availability_hold'])
        self.assertEqual(base['projection'], held['projection'])
        original, changed = simulate(self.game, base, 12000), simulate(self.game, held, 12000)
        self.assertGreater(changed['simulated_sds']['home_score'], original['simulated_sds']['home_score']+.5)

    def test_v2_capture_keeps_original_v1_forecast_immutable_and_separate(self):
        from game_predictions.common import simulate
        from game_predictions.evidence import advance
        forecast = self.run_forecast()
        earlier = dict(self.game, **forecast, captured_at=NOW.isoformat())
        earlier['model'] = 'NFL_GAME_V1'
        earlier.update(simulate(self.game, earlier, 1000))
        quote = {key: earlier[key] for key in ('sport','game_id','start','home','away')}
        quote.update(market='moneyline', line=None, sides={'home':1.8,'away':2.2}, book='fixture book',
            source='fixture source', observed_at=NOW.isoformat(), captured_at=NOW.isoformat(),
            period='full_game', includes_overtime=True, draw_rule='push')
        state, _ = advance(None, [earlier], [quote], [], NOW, active_models={'NFL':'NFL_GAME_V1'})
        uid = next(iter(state['entries']))
        frozen = copy.deepcopy(state['entries'][uid]['forecast'])
        later_time = NOW + dt.timedelta(minutes=1)
        later = dict(self.game, **forecast, captured_at=later_time.isoformat())
        later.update(simulate(self.game, later, 1000))
        updated, report = advance(state, [later], [quote], [], later_time, active_models={'NFL':nfl.MODEL})
        self.assertEqual(updated['entries'][uid]['forecast'], frozen)
        self.assertEqual(len(updated['entries']), 2)
        cohorts = report['validation']['cohorts']
        self.assertFalse(cohorts['NFL|moneyline|NFL_GAME_V1']['active'])
        self.assertTrue(cohorts['NFL|moneyline|NFL_GAME_V2']['active'])
        self.assertEqual(report['validation']['promotion_authorized'], 0)

    def test_canonical_aliases_do_not_change_team_identity(self):
        self.assertEqual(nfl.canonical_team("LAR"), "LA")
        self.assertEqual(nfl.canonical_team("JAC"), "JAX")
        self.assertEqual(nfl.canonical_team("WSH"), "WAS")
        self.assertIsNone(nfl.canonical_team("random"))

    def test_offset_clock_normalization_preserves_chronology(self):
        changed = copy.deepcopy(self.history)
        for row in changed:
            row["start"] = nfl._stamp(row["start"]).astimezone(dt.timezone(dt.timedelta(hours=-10))).isoformat()
            row["observed_at"] = nfl._stamp(row["observed_at"]).astimezone(dt.timezone(dt.timedelta(hours=12))).isoformat()
        self.assertEqual(self.run_forecast()["projection"], self.run_forecast(history=changed)["projection"])

    def test_malformed_inputs_cannot_authorize_forecast(self):
        self.assertEqual(nfl.forecast(None, [], now=NOW)["status"], "unavailable")
        self.assertEqual(self.run_forecast(history=None)["status"], "ready")
        self.assertEqual(nfl.forecast(self.game, None, now=NOW)["status"], "insufficient_history")
        self.assertEqual(self.run_forecast(game=dict(self.game, home_score=7))["status"], "unavailable")
        self.assertEqual(self.run_forecast()["projection"], self.run_forecast(context={"injuries": None, "starting_qbs": None})["projection"])


class NFLSourceTests(unittest.TestCase):
    def test_missing_sources_return_no_fake_history(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(nfl.history_from_sources(directory, NOW), [])

    def test_real_snapshot_replays_and_preserves_play_direction_and_neutral_venues(self):
        root = Path(__file__).resolve().parents[1]
        feeds = json.loads((root / 'data/model_lab/feeds.json').read_text())
        schedule = json.loads((root / 'docs/nfl/data/schedule_2026.json').read_text())
        now = max(nfl._stamp(feeds['football']['observed']), nfl._stamp(feeds['stadiums']['observed']), nfl._stamp(schedule['generated_at'])) + dt.timedelta(hours=1)
        history = nfl.history_from_sources(root, now)
        self.assertGreater(len(history), 100)
        by_id = {r["game_id"]: r for r in history}
        first = by_id["2026_01_ARI_LAC"]
        # ARI defense faced LAC's 51 plays; LAC defense faced ARI's 69.
        self.assertEqual(first["home_stats"]["plays"], 51)
        self.assertEqual(first["away_stats"]["plays"], 69)
        self.assertTrue(by_id["2026_01_SF_LA"]["neutral_site"])
        self.assertEqual(by_id["2026_01_SF_LA"]["venue"]["stadium_id"], "MEL00")
        self.assertTrue(all(r["verified_final"] and r["source_digest"] for r in history))

    def test_adapter_rejects_tampered_receipt_or_schedule_score(self):
        root = Path(__file__).resolve().parents[1]
        feeds = json.loads((root / 'data/model_lab/feeds.json').read_text())
        schedule = json.loads((root / 'docs/nfl/data/schedule_2026.json').read_text())
        game_id = '2026_01_ARI_LAC'
        schedule['games'] = [g for g in schedule['games'] if g['game_id'] == game_id]
        feeds['football']['data']['passing_finals']['games'] = {game_id: feeds['football']['data']['passing_finals']['games'][game_id]}
        now = max(nfl._stamp(feeds['football']['observed']), nfl._stamp(feeds['stadiums']['observed']), nfl._stamp(schedule['generated_at'])) + dt.timedelta(hours=1)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / 'docs/nfl/data').mkdir(parents=True)
            (path / 'data/model_lab').mkdir(parents=True)
            schedule_path, feed_path = path / 'docs/nfl/data/schedule_2026.json', path / 'data/model_lab/feeds.json'
            schedule_path.write_text(json.dumps(schedule)); feed_path.write_text(json.dumps(feeds))
            self.assertEqual(len(nfl.history_from_sources(path, now)), 1)
            schedule['games'][0]['home_score'] += 1
            schedule_path.write_text(json.dumps(schedule))
            self.assertEqual(nfl.history_from_sources(path, now), [])
            schedule['games'][0]['home_score'] -= 1
            schedule_path.write_text(json.dumps(schedule))
            feeds['football']['data']['passing_finals']['games'][game_id]['digest'] = '0' * 64
            feed_path.write_text(json.dumps(feeds))
            self.assertEqual(nfl.history_from_sources(path, now), [])


if __name__ == "__main__":
    unittest.main()
