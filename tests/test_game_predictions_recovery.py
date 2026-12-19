"""Recovery never turns a publication race into overwritten evidence."""
from copy import deepcopy
import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest

from game_predictions.recovery import PATH, SCHEMA, merge_observations, recover

NOW = dt.datetime(2026, 12, 19, tzinfo=dt.timezone.utc)
EARLY = "2026-12-18T10:00:00+00:00"
LATE = "2026-12-18T11:00:00+00:00"


def state(when=EARLY, game_id="game-1", score=20):
    return {"schema": SCHEMA, "generated": when, "paid_requests": 0,
            "games": {"NFL:" + game_id: {"sport": "NFL", "game_id": game_id,
                "observed_at": when, "status": "final", "home_score": score, "away_score": 17}},
            "quotes": [{"sport": "NFL", "game_id": game_id, "market": "total", "line": 43.5,
                        "observed_at": when}],
            "requests": {"NFL:2026-12-18": {"at": when, "status": "observed", "games": 1, "quotes": 1}},
            "request_count": 1, "errors": [], "rejected": []}


class ObservationRecovery(unittest.TestCase):
    def test_newer_main_game_and_request_survive_but_original_quotes_are_retained(self):
        original, current = state(), state(LATE, score=24)
        before = deepcopy((current, original))
        merged = merge_observations(current, original, now=NOW)
        self.assertEqual(merged["games"], current["games"])
        self.assertEqual(merged["requests"], current["requests"])
        self.assertEqual(merged["generated"], LATE)
        self.assertCountEqual(merged["quotes"], current["quotes"] + original["quotes"])
        self.assertEqual((current, original), before)

    def test_original_receipt_newer_than_main_is_recovered_without_restamping(self):
        current, original = state(), state(LATE, "game-2")
        merged = merge_observations(current, original, now=NOW)
        self.assertEqual(set(merged["games"]), {"NFL:game-1", "NFL:game-2"})
        self.assertEqual(merged["games"]["NFL:game-2"], original["games"]["NFL:game-2"])
        self.assertEqual(merged["requests"], original["requests"])
        self.assertEqual(merged["generated"], LATE)

    def test_repeat_recovery_is_idempotent_and_deduplicates_exact_quotes(self):
        original = state()
        original["quotes"].append(deepcopy(original["quotes"][0]))
        merged = merge_observations(state(LATE), original, now=NOW)
        self.assertEqual(len(merged["quotes"]), 2)
        self.assertEqual(merge_observations(merged, original, now=NOW), merged)

    def test_equal_time_conflicting_final_is_rejected_instead_of_selecting_a_winner(self):
        with self.assertRaisesRegex(ValueError, "Conflicting equal-time observation"):
            merge_observations(state(score=20), state(score=21), now=NOW)

    def test_equal_time_conflicting_request_is_rejected(self):
        original = state()
        original["requests"]["NFL:2026-12-18"]["status"] = "error"
        with self.assertRaisesRegex(ValueError, "Conflicting equal-time observation"):
            merge_observations(state(), original, now=NOW)

    def test_unknown_schema_invalid_identity_and_future_receipts_fail_closed(self):
        bad = []
        invalid = state(); invalid["schema"] = "UNKNOWN"; bad.append(invalid)
        invalid = state(); invalid["games"]["NFL:game-1"]["game_id"] = "other"; bad.append(invalid)
        invalid = state(); invalid["requests"] = []; bad.append(invalid)
        invalid = state(); invalid["quotes"] = {}; bad.append(invalid)
        invalid = state(); invalid["paid_requests"] = 1; bad.append(invalid)
        invalid = state(); invalid["quotes"][0]["observed_at"] = "2099-01-01T00:00:00Z"; bad.append(invalid)
        invalid = state(); invalid["games"]["NFL:game-1"]["observed_at"] = "bad"; bad.append(invalid)
        invalid = state(); invalid["quotes"][0]["observed_at"] = "2026-12-18T10:00:00"; bad.append(invalid)
        invalid = state(); invalid["quotes"][0]["line"] = float("nan"); bad.append(invalid)
        for original in bad:
            with self.subTest(original=original), self.assertRaises(ValueError):
                merge_observations(state(), original, now=NOW)

    def test_disk_recovery_preserves_evidence_bytes_and_original_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            observations, evidence = root / PATH, root / "data/game_predictions/evidence.json"
            observations.parent.mkdir(parents=True)
            observations.write_text(json.dumps(state(LATE, score=24)))
            evidence.write_text('{"entries":{"frozen":{"original_probability":0.6}}}\n')
            expected_evidence = evidence.read_bytes()
            original = root / "captured.json"
            original.write_text(json.dumps(state()))
            original_bytes = original.read_bytes()
            merged = recover(original, root, now=NOW)
            self.assertEqual(json.loads(observations.read_text()), merged)
            self.assertEqual(evidence.read_bytes(), expected_evidence)
            self.assertEqual(original.read_bytes(), original_bytes)
            self.assertFalse(list(observations.parent.glob("*.tmp")))

    def test_conflict_leaves_original_current_file_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            observations = root / PATH
            observations.parent.mkdir(parents=True)
            observations.write_text(json.dumps(state()))
            original = root / "captured.json"
            original.write_text(json.dumps(state(score=21)))
            before = observations.read_bytes()
            with self.assertRaises(ValueError):
                recover(original, root, now=NOW)
            self.assertEqual(observations.read_bytes(), before)

    def test_bootstrap_recovers_when_main_has_no_observation_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = root / "captured.json"
            original.write_text(json.dumps(state()))
            self.assertEqual(recover(original, root, now=NOW), state())


if __name__ == "__main__":
    unittest.main()
