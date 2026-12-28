from datetime import datetime, timezone
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from iphone_bot.nba_top5_private_shadow import (
    ACTIVE_MODEL, METHOD, SCHEMA, plan, existing, lock_once, private_path,
)


NOW = datetime.fromisoformat("2026-12-12T21:30:00+00:00")
TIP = "2026-12-12T22:00:00Z"
Q = "2026-12-12T21:05:00Z"
PROVIDER = "2026-12-12T21:07:00Z"
CAPTURE = "2026-12-12T21:12:00Z"
DAY = "2026-12-12"
TITLE = "New York Knicks @ Boston Celtics"
FIXTURE = {"game": TITLE, "away_abbreviation": "NYK", "home_abbreviation": "BOS",
           "date_eastern": DAY, "start": TIP, "id": "1", "game_state": "pre"}


def row(pid, player, market, p):
    return {"player": player, "player_id": pid, "game": TITLE, "team": "BOS", "opponent": "NYK",
            "stat": market, "line": 10.5, "projection": 13.2, "start": TIP, "market_updated": Q,
            "captured_at": CAPTURE, "pickem_tier": "standard", "standard_line_two_sided_verified": True,
            "estimated_hit_chance": {"method": METHOD, "calibrated": False, "modeled_direction": "More",
                                     "modeled_selected_probability": p, "modeled_more_probability": p,
                                     "modeled_less_probability": 1 - p, "modeled_push_probability": 0.}}


def data():
    season = {"status": "VERIFIED_PUBLISHED_NBA_2026_27_SEASON_BASELINE",
              "generated_at": "2026-12-10T20:00:00Z", "total_games": 1, "games": [dict(FIXTURE)]}
    schedule = {"status": "THIRD_PARTY_NBA_SCHEDULE_ONLY", "generated_at": "2026-12-12T20:00:00Z",
                "dates_eastern": [DAY], "coverage_complete": True, "games": [dict(FIXTURE)], "total_games": 1}
    picks = [row("1", "Example Private Player", "PTS", .86), row("1", "Example Private Player", "AST", .80),
             row("2", "Second Private Player", "REB", .70), row("3", "Third Private Player", "PRA", .66)]
    offers = [{**r, "source": "native_prizepicks_public",
               "stat": {"PTS": "Points", "AST": "Assists", "REB": "Rebounds", "PRA": "Points Rebounds Assists"}[r["stat"]],
               "direction": side} for r in picks for side in ("More", "Less")]
    feed = {"source": "AUTHENTIC_PRIZEPICKS_PICKEM_NO_ODDS", "status": "FRESH_AUTHENTIC_PRIZEPICKS_LINES",
            "updated_at": PROVIDER, "source_generated_at": PROVIDER, "is_live": True, "picks": offers}
    model = {"status": "LIVE_ALL_MARKET_NEW_AI_UNCALIBRATED", "generated_at": CAPTURE,
             "source_model_input_generated_at": PROVIDER, "source_provider_generated_at": PROVIDER,
             "model": ACTIVE_MODEL, "probability_method": METHOD, "production_replaced": False, "calibrated": False,
             "market_line_policy": "STANDARD_ONLY_BOTH_SIDES_VERIFIED_NO_ALTERNATES",
             "predictions": picks, "published_projections": len(picks)}
    return season, schedule, feed, model


class PrivateShadowTests(unittest.TestCase):
    def test_exact_private_ranks_and_counts_only_public(self):
        summary, lock = plan(*data(), NOW, {"pin": "hash"})
        self.assertEqual(summary["counts"], {"full": 4, "original_top5": 4,
                                              "one_per_player_full": 3, "one_per_player_top5": 3})
        self.assertEqual([r["player_id"] for r in lock["candidate_receipts"]], ["1", "1", "2", "3"])
        self.assertEqual(lock["lists"]["one_per_player_full"], [lock["lists"]["full"][i] for i in (0, 2, 3)])
        self.assertNotIn("Private Player", json.dumps(summary))
        self.assertNotIn("10.5", json.dumps(summary))
        self.assertEqual(summary["provider_requests"], 0)

    def test_slate_cannot_lock_after_earlier_game_or_schedule_mismatch(self):
        s, sched, f, m = data()
        early = {**FIXTURE, "id": "2", "game": "Detroit Pistons @ Toronto Raptors",
                 "home_abbreviation": "TOR", "away_abbreviation": "DET", "start": "2026-12-12T21:25:00Z"}
        s["games"].append(early)
        s["total_games"] += 1
        self.assertEqual(plan(s, sched, f, m, NOW, {})[0]["reason"], "CURRENT_AND_SEASON_SCHEDULE_DISAGREE")
        sched["games"].append(early)
        sched["total_games"] += 1
        summary, value = plan(s, sched, f, m, NOW, {})
        self.assertEqual(summary["reason"], "FIRST_LEAGUE_GAME_ALREADY_STARTED")
        self.assertIsNone(value)

    def test_fresh_probability_must_bind_to_same_cached_provider(self):
        s, sched, f, m = data()
        m["source_model_input_generated_at"] = "2026-12-12T21:00:00Z"
        self.assertEqual(plan(s, sched, f, m, NOW, {})[0]["reason"], "NO_MATCHING_FRESH_NATIVE_PROBABILITY_CACHE")
        f["is_live"] = False
        self.assertEqual(plan(s, sched, f, m, NOW, {})[0]["reason"], "NO_FRESH_VERIFIED_STANDARD_QUOTE_CACHE")

    def test_exact_standard_both_sides_and_probability(self):
        s, sched, f, m = data()
        f["picks"][0]["pickem_tier"] = "demon"
        m["predictions"][1]["estimated_hit_chance"]["modeled_push_probability"] = .2
        f["picks"][4]["market_updated"] = "2026-12-12T21:03:00Z"
        raw, value = plan(s, sched, f, m, NOW, {})
        self.assertEqual(raw["counts"]["full"], 1)
        self.assertEqual(raw["rejected"], {"no_exact_two_sided_offer_in_current_cache": 2,
                                           "no_coherent_versioned_native_probability": 1})
        self.assertEqual(value["candidate_receipts"][0]["player_id"], "3")

    @patch.dict(os.environ, {"GITHUB_ACTIONS": "false"})
    def test_append_only_cutoff_public_runner_and_permissions(self):
        _, document = plan(*data(), NOW, {})
        with TemporaryDirectory(dir=Path.home()) as tmp:
            base = Path(tmp)
            (base / "repo").mkdir()
            directory = private_path(base / "meeting-private", base / "repo")
            target = directory / (DAY + ".json")
            self.assertEqual(lock_once(directory, target, document, wall=lambda: NOW), "LOCKED")
            old = target.read_bytes()
            self.assertEqual(target.stat().st_mode & 0o077, 0)
            self.assertEqual(lock_once(directory, target, {**document, "test_marker": 1}, wall=lambda: NOW), "ALREADY_LOCKED")
            self.assertEqual(target.read_bytes(), old)
            self.assertEqual(existing(target, DAY)["status"], "ALREADY_LOCKED")
            other = directory / "too-late.json"
            self.assertEqual(lock_once(directory, other, document, wall=lambda: datetime.fromisoformat(TIP)),
                             "FIRST_LEAGUE_GAME_ALREADY_STARTED")
            self.assertFalse(other.exists())
            with patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
                with self.assertRaises(PermissionError):
                    private_path(directory, base / "repo")

    @patch.dict(os.environ, {"GITHUB_ACTIONS": "false"})
    def test_no_writes_in_git_roots(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / ".git").mkdir()
            with self.assertRaises(PermissionError):
                private_path(base / "inside", base / "repo")
            self.assertFalse((base / "inside").exists())


if __name__ == "__main__":
    unittest.main()
