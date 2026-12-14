import copy
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from iphone_bot import nba_standard_quote_archive as archive


def quote():
    return {"league": "NBA", "source": "the_odds_api", "bookmaker": "prizepicks",
        "is_standard": True, "event_id": "a" * 32, "canonical_game_id": "401910103",
        "event_start": "2026-12-14T02:00:00Z", "observed_at": "2026-12-13T21:00:00Z",
        "captured_at": "2026-12-13T21:01:00Z", "matchup": "Away @ Home",
        "player": "Source Player", "market_key": "player_points", "line": 23.5,
        "player_identity_verified": False, "model_projection": None, "hit_estimate": None, "grade": None}


NOW = archive.moment("2026-12-13T21:02:00Z")
DAY = "2026-12-13"


class StandardQuoteArchiveTests(unittest.TestCase):
    def test_quote_without_model_is_saved_exactly_before_tip(self):
        q = quote(); before = copy.deepcopy(q)
        result = archive.freeze([q], DAY, NOW)
        record = result["records"][0]
        self.assertEqual(record["quote"], before)
        self.assertEqual(q, before)
        self.assertEqual(record["archived_at"], NOW.isoformat())
        self.assertEqual(record["source_sha256"], archive.digest(before))
        self.assertFalse(result["provider_board_complete"])
        self.assertIsNone(record["quote"]["grade"])

    def test_first_source_record_is_immutable_and_posttip_load_does_not_create_history(self):
        q = quote()
        saved = archive.freeze([q], DAY, NOW)
        changed = {**q, "model_attachment": {"projection": 30}}
        self.assertIs(archive.freeze([changed], DAY, NOW + dt.timedelta(minutes=1), saved), saved)
        after = archive.moment(q["event_start"]) + dt.timedelta(minutes=1)
        self.assertIs(archive.freeze([], DAY, after, saved), saved)
        self.assertEqual(archive.freeze([q], DAY, after)["records"], [])

    def test_demon_ambiguous_source_future_capture_and_stale_at_capture_are_rejected(self):
        bad = [{**quote(), "is_standard": False}, {**quote(), "bookmaker": "other"},
               {**quote(), "canonical_game_id": "wrong"}, {**quote(), "line": float("nan")},
               {**quote(), "line": True}, {**quote(), "captured_at": "2026-12-14T02:00:00Z"},
               {**quote(), "observed_at": "2026-12-13T20:00:00Z"},
               {**quote(), "captured_at": "2026-12-13T21:03:00Z"}]
        self.assertEqual(archive.freeze(bad, DAY, NOW)["records"], [])

    def test_hash_mismatch_is_not_overwritten(self):
        saved = archive.freeze([quote()], DAY, NOW)
        saved["records"][0]["quote"]["line"] = 99
        with self.assertRaises(ValueError):
            archive.freeze([quote()], DAY, NOW, saved)

    def test_public_shards_use_eastern_date_and_survive_later_board_rollover(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with patch("urllib.request.urlopen", side_effect=AssertionError("No source requests")):
                paths = archive.archive_quotes([quote()], NOW, root)
                self.assertEqual(paths, [root / archive.FOLDER / (DAY + ".json")])
                raw = paths[0].read_bytes()
                self.assertEqual(archive.archive_quotes([], NOW + dt.timedelta(days=1), root), [])
                self.assertEqual(archive.archive_quotes([quote()], NOW + dt.timedelta(days=1), root), [])
                self.assertEqual(paths[0].read_bytes(), raw)
                self.assertEqual(len(json.loads(raw)["records"]), 1)

    def test_today_and_yesterday_quotes_stay_on_board_after_tip_and_freshness_ttl(self):
        today = quote()
        yesterday = {**quote(), "event_id": "b" * 32, "canonical_game_id": "401910102",
            "event_start": "2026-12-13T02:00:00Z", "observed_at": "2026-12-13T01:00:00Z",
            "captured_at": "2026-12-13T01:01:00Z"}
        older = {**yesterday, "event_start": "2026-12-12T02:00:00Z",
                 "observed_at": "2026-12-12T01:00:00Z", "captured_at": "2026-12-12T01:01:00Z"}
        now = archive.moment("2026-12-14T03:00:00Z")  # Still Dec 13 Eastern.
        self.assertEqual(archive.retain_for_public_board([today, yesterday, older], now), [today, yesterday])


if __name__ == "__main__":
    unittest.main()
