import copy
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from game_predictions import pipeline
from game_predictions.common import UTC, read, save

NOW = dt.datetime(2026, 12, 18, 18, tzinfo=UTC)

class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.game = dict(sport="NFL", game_id="2026_15_SEA_PHI", home="PHI", away="SEA", start=(NOW + dt.timedelta(hours=1)).isoformat(), status="scheduled", game_type="REG")
        self.prediction = dict(status="ready", model="NFL_GAME_TEST", tie_allowed=True, projection=dict(home_score=24., away_score=20., total=44., home_margin=4.), uncertainty=dict(home_sd=8., away_sd=8., score_correlation=.1, final_tie_probability=.01), features={}, training={}, availability_hold=False)
        self.engines = {"NFL": SimpleNamespace(MODEL="NFL_GAME_TEST", history_from_sources=lambda *_: [], context_from_sources=lambda *_: {}, forecast=lambda *_args, **_kwargs: copy.deepcopy(self.prediction))}
        self.schedule()
        self.observations()

    def schedule(self, generated=NOW):
        save(self.root / "docs/nfl/data/schedule_2026.json", dict(generated_at=generated.isoformat(), source="nflverse", games=[dict(game_id=self.game["game_id"], home="PHI", away="SEA", kickoff_utc=self.game["start"], status="scheduled")]))

    def observations(self, games=None, quotes=None):
        save(self.root / "data/game_predictions/observations.json", dict(schema="DAMES_GAME_OBSERVATIONS_V1", generated=NOW.isoformat(), games=games or {}, quotes=quotes or [], errors=[], paid_requests=0))

    def build(self, now=NOW):
        with patch.object(pipeline, "ENGINES", self.engines):
            return pipeline.build(self.root, now, draws=1000)

    def quote(self):
        return dict(self.game, market="spread", book="DraftKings", source="https://example.test/observed", observed_at=NOW.isoformat(), captured_at=NOW.isoformat(), period="full_game", includes_overtime=True, draw_rule="push", line=-2.5, sides={"home": 1.91, "away": 1.91})

    def test_original_forecast_is_preserved_and_only_observed_final_is_graded(self):
        self.observations(quotes=[self.quote()])
        first = self.build()
        self.assertEqual(first["evidence"]["counts"]["frozen_forecasts"], 1)
        frozen = copy.deepcopy(next(iter(read(self.root / pipeline.STATE_PATH)["entries"].values()))["forecast"])
        self.prediction["projection"] = dict(home_score=29., away_score=14., total=43., home_margin=15.)
        refreshed = self.build(NOW + dt.timedelta(minutes=10))
        self.assertEqual(refreshed["games"][0]["projection"]["home_score"], 29.)
        self.assertEqual(refreshed["games"][0]["original_forecast"]["projection"]["home_score"], 24.)
        self.assertEqual(refreshed["games"][0]["original_forecast"]["forecast_kind"], "saved_pregame")
        self.assertEqual(next(iter(read(self.root / pipeline.STATE_PATH)["entries"].values()))["forecast"], frozen)
        after = NOW + dt.timedelta(hours=5)
        pending = self.build(after)
        self.assertEqual(pending["games"][0]["forecast_kind"], "saved_pregame")
        self.assertEqual(pending["games"][0]["projection"]["home_score"], 24.)
        self.assertEqual(pending["evidence"]["counts"].get("settled", 0), 0)
        final = dict(self.game, status="final", home_score=27, away_score=17, observed_at=after.isoformat(), source="https://example.test/final")
        self.observations(games={"NFL:" + self.game["game_id"]: final})
        report = self.build(after)
        self.assertEqual(report["evidence"]["counts"]["settled"], 1)
        accuracy = report["evidence"]["projection_accuracy"]["NFL|NFL_GAME_TEST"]
        self.assertEqual(accuracy["score_mae"], 3.)
        self.assertEqual(accuracy["total_mae"], 0.)
        self.assertFalse(report["evidence"]["validation"]["validated"])

    def test_unquoted_score_forecast_still_has_future_accuracy(self):
        self.build()
        after = NOW + dt.timedelta(hours=5)
        final = dict(self.game, status="final", home_score=21, away_score=20, observed_at=after.isoformat(), source="https://example.test/final")
        self.observations(games={"NFL:" + self.game["game_id"]: final})
        report = self.build(after)
        self.assertEqual(report["evidence"]["projection_accuracy"]["NFL|NFL_GAME_TEST"]["games"], 1)
        self.assertEqual(report["evidence"]["markets"], {})

    def test_held_forecast_is_visible_but_never_qualifies(self):
        self.prediction.update(availability_hold=True, hold_reasons=["qb_change_unmodeled"])
        report = self.build()
        self.assertEqual(report["coverage"]["NFL"]["ready"], 1)
        self.assertTrue(report["games"][0]["availability_hold"])
        self.assertFalse(report["games"][0]["evidence_eligible"])
        self.assertEqual(report["evidence"]["counts"]["frozen_forecasts"], 0)

    def test_stale_fixture_cannot_enter_evidence(self):
        self.schedule(NOW - dt.timedelta(days=4))
        report = self.build()
        self.assertIn("fixture_schedule_stale", report["games"][0]["hold_reasons"])
        self.assertEqual(report["evidence"]["counts"]["frozen_forecasts"], 0)

    def test_capture_window_does_not_inflate_future_study(self):
        self.game["start"] = (NOW + dt.timedelta(days=5)).isoformat()
        self.schedule()
        report = self.build()
        self.assertEqual(report["coverage"]["NFL"]["ready"], 1)
        self.assertFalse(report["games"][0]["evidence_eligible"])
        self.assertEqual(report["evidence"]["counts"]["frozen_forecasts"], 0)

    def test_ambiguous_prices_and_future_receipts_are_withheld(self):
        quote = self.quote()
        self.observations(quotes=[quote, dict(quote, line=-3.5)])
        report = self.build()
        self.assertEqual(report["games"][0]["comparisons"], [])
        self.assertEqual(report["evidence"]["current"][0]["markets"], {})
        future = dict(quote, observed_at=(NOW + dt.timedelta(minutes=1)).isoformat(), captured_at=(NOW + dt.timedelta(minutes=1)).isoformat())
        self.observations(quotes=[future])
        self.assertEqual(self.build()["games"][0]["comparisons"], [])

    def test_unknown_nfl_tie_rules_fail_closed(self):
        self.prediction["tie_allowed"] = None
        report = self.build()
        self.assertEqual(report["games"][0]["status"], "unavailable")
        self.assertEqual(report["evidence"]["counts"]["frozen_forecasts"], 0)

    def test_corrupt_ledger_does_not_replace_public_report(self):
        self.build()
        previous = (self.root / pipeline.REPORT_PATH).read_bytes()
        save(self.root / pipeline.STATE_PATH, {"schema": "corrupt"})
        with self.assertRaises(ValueError):
            self.build(NOW + dt.timedelta(minutes=1))
        self.assertEqual((self.root / pipeline.REPORT_PATH).read_bytes(), previous)

    def test_changed_model_preserves_both_receipts_and_displays_only_active_saved_version(self):
        self.build()
        self.prediction['model']='NFL_GAME_TEST_V2'
        self.prediction['projection']=dict(home_score=26.,away_score=20.,total=46.,home_margin=6.)
        self.engines['NFL'].MODEL='NFL_GAME_TEST_V2'
        self.build(NOW+dt.timedelta(minutes=1))
        self.assertEqual(len(read(self.root/pipeline.STATE_PATH)['entries']),2)
        report=self.build(NOW+dt.timedelta(hours=2))
        self.assertEqual(len(report['games']),1)
        self.assertEqual(report['games'][0]['model'],'NFL_GAME_TEST_V2')
        self.assertEqual(report['games'][0]['projection']['home_score'],26.)

    def test_production_capture_uses_completion_and_rejects_game_started_during_fit(self):
        class Clock(dt.datetime):
            current=NOW
            @classmethod
            def now(cls,tz=None):return cls.current
        def delayed(*_args,**_kwargs):
            Clock.current=NOW+dt.timedelta(hours=2)
            return copy.deepcopy(self.prediction)
        self.engines['NFL'].forecast=delayed
        with patch.object(pipeline,'ENGINES',self.engines),patch('game_predictions.pipeline.dt.datetime',Clock):
            report=pipeline.build(self.root,draws=1000)
        self.assertFalse(report['games'])
        self.assertEqual(report['evidence']['counts']['frozen_forecasts'],0)
        self.assertEqual(report['generated_at'],Clock.current.isoformat())

if __name__ == "__main__":
    unittest.main()
