"""Positive snaps retain observed zeroes; they never fill an absent stat row."""
import copy
import csv
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import nfl_verified_participation as v
from export_nfl_boxscores import build, NUMERIC
from nfl_fantasy_scoring import exact_score


def csv_bytes(rows):
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=rows[0])
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode()


class TestVerifiedParticipation(unittest.TestCase):
    def sources(self):
        registry = [{"gsis_id": "gsis-1", "pfr_id": "Stable01", "display_name": "Registry Name"}]
        snaps = [{"game_id": "2026_01_MIA_BUF", "pfr_player_id": "Stable01", "season": "2026",
                  "game_type": "REG", "week": "1", "team": "BUF", "opponent": "MIA",
                  "offense_snaps": "21", "player": "Different display spelling"}]
        return registry, snaps

    def receipts(self):
        registry, snaps = self.sources()
        return v.build_receipts(csv_bytes(registry), csv_bytes(snaps))

    def fixtures(self):
        schedule = {"season": 2026, "game_count": 272, "games": [dict(
            game_id="2026_01_MIA_BUF" if i == 0 else f"future-{i}", week=1,
            home="BUF", away="MIA", home_score=20 if i == 0 else None,
            away_score=17 if i == 0 else None, status="final" if i == 0 else "scheduled") for i in range(272)]}
        player = dict.fromkeys(NUMERIC, 0)
        player.update(game_id="2026_01_MIA_BUF", player_id="gsis-1", player_display_name="Actual Stat Name",
                      season=2026, season_type="REG", week=1, team="BUF", position="TE")
        active = {**player, "player_id": "active-2", "player_display_name": "Other Active Player", "targets": 1}
        return schedule, pd.DataFrame([player, active])

    def test_stable_ids_join_without_display_name_matching(self):
        receipts = self.receipts()
        self.assertEqual(len(receipts), 1)
        proof = receipts[("2026_01_MIA_BUF", "gsis-1")]
        self.assertEqual(proof["offense_snaps"], 21)
        self.assertTrue(v.verified_offensive_snaps({"player_id": "gsis-1", "team": "BUF",
                                                  "offensive_participation": proof}, "2026_01_MIA_BUF"))

    def test_missing_or_ambiguous_identity_is_not_guessed(self):
        registry, snaps = self.sources()
        registry[0]["pfr_id"] = "Unrelated01"
        self.assertEqual(v.build_receipts(csv_bytes(registry), csv_bytes(snaps)), {})
        registry, snaps = self.sources()
        registry.append({**registry[0], "gsis_id": "another-gsis"})
        self.assertEqual(v.build_receipts(csv_bytes(registry), csv_bytes(snaps)), {})

    def test_special_teams_only_and_invalid_counts_are_excluded(self):
        for count in ("0", "", "nan", "-1", "1.5"):
            with self.subTest(count=count):
                registry, snaps = self.sources()
                snaps[0]["offense_snaps"] = count
                self.assertEqual(v.build_receipts(csv_bytes(registry), csv_bytes(snaps)), {})

    def test_wrong_season_or_preseason_excluded(self):
        for field, value in (("season", "2025"), ("game_type", "PRE")):
            registry, snaps = self.sources()
            snaps[0][field] = value
            self.assertEqual(v.build_receipts(csv_bytes(registry), csv_bytes(snaps)), {})

    def test_exact_game_week_team_and_opponent_required(self):
        for field, value in (("week", "2"), ("team", "NYJ"), ("opponent", "NYJ"), ("game_id", "2026_02_MIA_BUF")):
            with self.subTest(field=field):
                registry, snaps = self.sources()
                snaps[0][field] = value
                with self.assertRaisesRegex(ValueError, "exact-game"):
                    v.build_receipts(csv_bytes(registry), csv_bytes(snaps))

    def test_duplicate_player_game_fails_closed(self):
        registry, snaps = self.sources()
        snaps.append(dict(snaps[0]))
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            v.build_receipts(csv_bytes(registry), csv_bytes(snaps))

    def test_receipt_cannot_move_between_players_or_games(self):
        proof = next(iter(self.receipts().values()))
        player = {"player_id": "gsis-1", "team": "BUF", "offensive_participation": proof}
        self.assertFalse(v.verified_offensive_snaps(player, "2026_02_MIA_BUF"))
        self.assertFalse(v.verified_offensive_snaps({**player, "player_id": "other"}, "2026_01_MIA_BUF"))
        for field, value in (("snap_source", "https://example.com"), ("identity_sha256", ""), ("offense_snaps", True)):
            changed = copy.deepcopy(player)
            changed["offensive_participation"][field] = value
            self.assertFalse(v.verified_offensive_snaps(changed, "2026_01_MIA_BUF"))

    def test_explicit_zero_row_and_positive_snap_survive_export(self):
        schedule, frame = self.fixtures()
        weeks, _ = build(schedule, frame, self.receipts())
        zero = next(p for p in weeks[1][0]["players"] if p["player_id"] == "gsis-1")
        self.assertEqual(zero["targets"], 0)
        self.assertEqual(zero["receptions"], 0)
        self.assertEqual(zero["offensive_participation"]["offense_snaps"], 21)
        self.assertEqual(exact_score(zero, "2026_01_MIA_BUF"), 0)

    def test_return_touchdown_satisfies_specific_fantasy_eligibility_rule(self):
        schedule, frame = self.fixtures()
        frame.loc[0, "special_teams_tds"] = 1
        weeks, _ = build(schedule, frame)
        returner = next(p for p in weeks[1][0]["players"] if p["player_id"] == "gsis-1")
        self.assertEqual(exact_score(returner, "2026_01_MIA_BUF"), 6)
        weeks, _ = build(schedule, frame, self.receipts())
        participating = next(p for p in weeks[1][0]["players"] if p["player_id"] == "gsis-1")
        self.assertEqual(exact_score(participating, "2026_01_MIA_BUF"), 6)

    def test_absent_stat_row_is_never_created_from_positive_snaps(self):
        schedule, frame = self.fixtures()
        weeks, _ = build(schedule, frame[frame.player_id.ne("gsis-1")], self.receipts())
        self.assertEqual([p["player_id"] for p in weeks[1][0]["players"]], ["active-2"])

    def test_incomplete_zero_stat_row_is_not_filled(self):
        schedule, frame = self.fixtures()
        frame.loc[0, "receiving_yards"] = None
        weeks, _ = build(schedule, frame, self.receipts())
        self.assertEqual([p["player_id"] for p in weeks[1][0]["players"]], ["active-2"])

    def test_zero_row_without_verified_offensive_snap_stays_absent(self):
        schedule, frame = self.fixtures()
        weeks, _ = build(schedule, frame)
        self.assertEqual([p["player_id"] for p in weeks[1][0]["players"]], ["active-2"])

    def test_snap_source_outage_preserves_all_published_boxscore_bytes(self):
        import export_nfl_boxscores as exporter
        schedule, frame = self.fixtures()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            out = root / "boxscores"
            out.mkdir()
            saved_schedule = root / "schedule.json"
            saved_schedule.write_text(json.dumps(schedule))
            (out / "manifest.json").write_text('{"game_ids":["2026_01_MIA_BUF"]}')
            (out / "week_01.json").write_text('{"verified":"unchanged"}')
            before = {p.name: p.read_bytes() for p in out.iterdir()}
            with patch.object(exporter, "SCHEDULE", saved_schedule), patch.object(exporter, "OUT", out), \
                    patch.object(exporter, "fetch_stats", return_value=frame), \
                    patch.object(v, "fetch_receipts", side_effect=OSError("source unavailable")):
                with self.assertRaisesRegex(OSError, "source unavailable"):
                    exporter.run()
            self.assertEqual({p.name: p.read_bytes() for p in out.iterdir()}, before)


if __name__ == "__main__":
    unittest.main()
