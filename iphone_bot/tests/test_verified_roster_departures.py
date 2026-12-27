import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import unittest

from iphone_bot.daily_projection_fallback import build, retain_verified_upcoming
from iphone_bot.preserve_no_line_forecasts import merge
from iphone_bot.verified_roster_departures import apply_departures, departed_before, valid_departure


EVIDENCE = json.loads((Path(__file__).resolve().parents[2]/"docs/verified_nba_roster_departures.json").read_text())


class Model:
    def predict(self, frame):
        return [12.5] * len(frame)


class RosterDepartureTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 14, 1, 0, tzinfo=timezone.utc)
        self.tip = self.now + timedelta(hours=1)
        self.row = {"player_id":"1630530", "player":"Trey Murphy III", "team":"NOP",
            "game":"New Orleans Pelicans @ Sacramento Kings", "start":self.tip.isoformat(),
            "stat":"PTS", "projection":20.0, "is_pregame_prediction":True,
            "line":None, "direction":None, "calibrated_probability":None,
            "captured_at":(self.now-timedelta(hours=1)).isoformat()}

    def test_verified_numeric_identity_and_effective_time_only(self):
        reviewed = max(datetime.fromisoformat(r["observed_at"]) for r in EVIDENCE["roster_departures"])
        self.assertTrue({"1630530","1629673","1629008","1629611","1630224"}
                        <= {r["player_id"] for r in EVIDENCE["roster_departures"]})
        self.assertFalse(departed_before("1630224", "PHX", "2026-12-06T20:30:00Z", [EVIDENCE], self.now))
        self.assertTrue(departed_before("1630224", "PHX", "2026-12-06T20:30:00Z", [EVIDENCE], reviewed))
        self.assertTrue(all(valid_departure(row, reviewed) for row in EVIDENCE["roster_departures"]))
        self.assertTrue(departed_before("1630530", "NOP", self.tip.isoformat(), [EVIDENCE], self.now))
        self.assertFalse(departed_before("1630530", "BKN", self.tip.isoformat(), [EVIDENCE], self.now))
        self.assertFalse(departed_before("999", "NOP", self.tip.isoformat(), [EVIDENCE], self.now))
        self.assertFalse(departed_before("1630530", "NOP", "2026-12-10T23:00:00Z", [EVIDENCE], self.now))
        self.assertFalse(departed_before("1630530", "NOP", self.tip.isoformat(), [EVIDENCE],
                                        datetime(2026, 12, 13, 1, tzinfo=timezone.utc)))

    def test_new_review_does_not_backdate_trade_knowledge_or_move_old_forecasts(self):
        observed=datetime(2026,12,18,5,28,38,tzinfo=timezone.utc)
        tip="2026-12-18T02:00:00+00:00"
        for player_id in ("203932","1630192"):
            self.assertFalse(departed_before(player_id,"DEN",tip,[EVIDENCE],self.now))
            self.assertTrue(departed_before(player_id,"DEN",tip,[EVIDENCE],observed))
            self.assertFalse(departed_before(player_id,"LAC",tip,[EVIDENCE],observed))
            self.assertFalse(departed_before(player_id,"DEN","2026-12-16T02:00:00Z",[EVIDENCE],observed))

    def test_future_or_unverified_receipts_cannot_exclude_a_player(self):
        source = EVIDENCE["roster_departures"][0]
        for change in [{"observed_at":(self.now+timedelta(minutes=1)).isoformat()},
                       {"effective_at":(self.now+timedelta(days=1)).isoformat()},
                       {"status":"TRADE_RUMOR"}, {"player_id":"123"},
                       {"sources":["https://example.com/rumor"]},
                       {"sources":[source["sources"][0], source["sources"][0], source["sources"][-1]]}]:
            self.assertFalse(valid_departure({**source, **change}, self.now))

    def test_later_verified_return_allows_original_team_and_conflicts_do_not(self):
        source = next(row for row in EVIDENCE["roster_departures"] if row["player_id"] == "1630530")
        # Synthetic later transactions test semantics; they are not published evidence.
        returned = {**source, "departed_team":"BKN", "destination_team":"NOP",
                    "effective_at":"2027-01-10T18:30:00Z", "observed_at":"2027-01-10T19:00:00Z"}
        evidence = {"roster_departures":[source, returned]}
        now = datetime(2027, 1, 11, 1, tzinfo=timezone.utc)
        tip = "2027-01-12T02:00:00Z"
        self.assertFalse(departed_before("1630530", "NOP", tip, [evidence], now))
        self.assertTrue(departed_before("1630530", "BKN", tip, [evidence], now))
        self.assertTrue(departed_before("1630530", "NOP", "2027-01-09T02:00:00Z", [evidence], now))
        conflict = {"roster_departures":[source, returned, {**returned, "destination_team":"PHX"}]}
        for team in ("NOP", "BKN", "PHX"):
            self.assertTrue(departed_before("1630530", team, tip, [conflict], now))
        self.assertFalse(departed_before("1630530", "SAC", tip, [conflict], now))

    def test_retention_cannot_restore_former_team_and_original_archive_stays_immutable(self):
        original = {"status":"PREGAME_PROJECTIONS_NO_LINES", "generated_at":self.row["captured_at"],
                    "predictions":[self.row]}
        retained = retain_verified_upcoming(original, {"status":"MODEL_OR_INPUT_UNAVAILABLE", "predictions":[]}, self.now)
        self.assertEqual(len(retained["predictions"]), 1)
        filtered = apply_departures(retained, EVIDENCE, self.now)
        self.assertEqual(filtered["predictions"], [])
        self.assertEqual(filtered["roster_departure_rows_withheld"], 1)
        self.assertEqual(filtered["status"], "NO_ELIGIBLE_PLAYER_PROJECTIONS")
        archive = {"status":"IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE", "predictions":[self.row]}
        before = copy.deepcopy(archive)
        merged = merge(archive, filtered, self.now)
        self.assertEqual(archive, before)
        self.assertEqual(merged["predictions"], [self.row])
        self.assertEqual(len(merged["roster_departures"]), 4)
        self.assertTrue(departed_before(self.row["player_id"], self.row["team"], self.row["start"], [merged], self.now))

    def test_waiver_signing_requires_register_team_release_and_identity(self):
        now = datetime(2026, 12, 27, 7, tzinfo=timezone.utc)
        receipt = next(row for row in EVIDENCE["roster_departures"] if row["player_id"] == "1629018")
        self.assertTrue(valid_departure(receipt, now))
        for source in receipt["sources"]:
            self.assertFalse(valid_departure({**receipt, "sources":[s for s in receipt["sources"] if s != source]}, now))
        self.assertFalse(valid_departure({**receipt, "status":"OFFICIAL_TRADE_VERIFIED"}, now))
        self.assertFalse(valid_departure(receipt, datetime(2026, 12, 27, 6, tzinfo=timezone.utc)))
        tip = "2026-12-27T23:00:00+00:00"
        self.assertTrue(departed_before("1629018", "MIL", tip, [EVIDENCE], now))
        self.assertFalse(departed_before("1629018", "POR", tip, [EVIDENCE], now))
        self.assertFalse(departed_before("1629018", "MIL", "2026-12-25T23:00:00Z", [EVIDENCE], now))
        rows = [{"player_id":"1629018", "team":team, "start":tip, "stat":stat,
                 "game":team+" game", "captured_at":"2026-12-27T04:38:11.879242+00:00"}
                for team in ("MIL", "POR") for stat in ("PTS", "REB", "AST", "PRA")]
        original = {"predictions":rows, "status":"PREGAME_PROJECTIONS_NO_LINES"}
        snapshot = copy.deepcopy(original)
        filtered = apply_departures(original, EVIDENCE, now)
        self.assertEqual(filtered["roster_departure_rows_withheld"], 4)
        self.assertEqual({row["team"] for row in filtered["predictions"]}, {"POR"})
        self.assertEqual(original, snapshot)

    def test_new_team_still_requires_five_actual_same_team_games(self):
        now = datetime(2026, 12, 20, 20, tzinfo=timezone.utc)
        form = {"season":"2026-27", "updated_at":now.isoformat(),
                "players":[{"player_id":"1630530", "player":"Trey Murphy III", "team":"BKN"}]}
        schedule = {"generated_at":now.isoformat(), "games":[{"game":"Brooklyn Nets @ Detroit Pistons",
                    "start":(now+timedelta(hours=3)).isoformat(), "game_state":"pre"}]}
        models = {stat:{"features":["PTS_L5"], "fill_values":{}, "model":Model()}
                  for stat in ("PTS", "REB", "AST", "PRA")}
        history = [{"id":"1630530", "team":"BKN" if day<=4 else "NOP",
            "date":(now.date()-timedelta(days=day)).isoformat(), "PTS":20, "REB":5,
            "AST":3, "MIN":30, "FGA":15, "FG3A":6, "TOV":2} for day in range(1, 10)]
        report = build(schedule, form, history, models, now)
        self.assertEqual(apply_departures(report, EVIDENCE, now)["predictions"], [])
        history[4]["team"] = "BKN"
        eligible = apply_departures(build(schedule, form, history, models, now), EVIDENCE, now)
        self.assertEqual(len(eligible["predictions"]), 4)
        self.assertEqual({row["team"] for row in eligible["predictions"]}, {"BKN"})


if __name__ == "__main__":
    unittest.main()
