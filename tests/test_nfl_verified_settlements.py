"""Verified final facts retain source and original quote boundaries."""
import copy
import csv
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import export_nfl_verified_settlements as bridge

PUBLIC = Path(__file__).resolve().parents[1] / "docs/nfl/data"
SCHEDULE = {g["game_id"]: g for g in bridge.read(PUBLIC / "schedule_2026.json")["games"]}
INACTIVES = bridge.read(PUBLIC / "verified_inactives_2026.json")["inactives"]
NOW = datetime(2026, 12, 18, 8, tzinfo=timezone.utc)


class VerifiedSettlementBridge(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "boxscores").mkdir()
        self.games = []
        self.add_game("2026_10_CAR_NO")
        self.write("boxscores/manifest.json", {"season": 2026})
        self.inactive = copy.deepcopy(next(r for r in INACTIVES if r["player"] == "CJ Donaldson"))
        self.write("verified_inactives_2026.json", {"season": 2026, "inactives": [self.inactive]})
        self.row = bridge.reconcile.normalize({
            "captured_at": "2026-11-13T02:27:23.629348+00:00", "season": "2026", "week": "10",
            "game_id": "2026_10_CAR_NO", "player_id": "00-0041041", "player": "Oscar Delp",
            "position": "TE", "team": "NO", "opponent": "CAR", "target": "REC_YDS",
            "stat": "Receiving Yards", "line": "0.5", "pick": "More", "odds_type": "standard",
            "proj": "11.25", "model_pct": "60"})
        self.rows([self.row])

    def write(self, name, document):
        (self.root / name).write_text(json.dumps(document), encoding="utf-8")

    def add_game(self, gid):
        self.games.append(copy.deepcopy(SCHEDULE[gid]))
        self.write("schedule_2026.json", {"season": 2026, "game_count": len(self.games), "games": self.games})
        name = "boxscores/verified_gamebook_" + gid + ".json"
        self.write(name, bridge.read(PUBLIC / name))

    def rows(self, rows):
        with (self.root / bridge.reconcile.ARCHIVE.name).open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=bridge.reconcile.FIELDS)
            writer.writeheader()
            writer.writerows(rows)

    def test_full_receipts_exact_frozen_scope_and_grader_actual_are_exported(self):
        original = (self.root / bridge.reconcile.ARCHIVE.name).read_bytes()
        document = bridge.build(self.root, NOW)
        self.assertEqual(document["counts"], {"inactive_facts": 1,
            "exact_standard_void_scopes": 0, "exact_standard_actual_scopes": 1})
        inactive = next(r for r in document["records"] if r["void"])
        actual = next(r for r in document["records"] if not r["void"])
        self.assertEqual(inactive["evidence"]["receipt"], self.inactive)
        self.assertEqual(inactive["actuals"], {})
        self.assertIsNone(inactive["scope"])
        self.assertEqual(actual["scope"], {k: self.row[k] for k in bridge.SCOPE_FIELDS})
        self.assertEqual(actual["actuals"], {"REC_YDS": 0.0})
        for record in document["records"]:
            self.assertEqual(record["record_sha256"], bridge.digest({k: v for k, v in record.items() if k != "record_sha256"}))
        proof = document["evidence_documents"][actual["evidence"]["document_sha256"]]
        self.assertEqual(proof["sha256"], bridge.digest(proof["document"]))
        self.assertEqual(original, (self.root / bridge.reconcile.ARCHIVE.name).read_bytes())

    def test_alternative_tiers_and_excluded_gamebook_target_stay_out(self):
        self.rows([self.row, {**self.row, "odds_type": "demon"},
                   {**self.row, "target": "TGT"}, {**self.row, "odds_type": "goblin"}])
        document = bridge.build(self.root, NOW)
        self.assertEqual(document["counts"]["exact_standard_actual_scopes"], 1)
        self.assertEqual(next(r for r in document["records"] if not r["void"])["scope"]["target"], "REC_YDS")

    def test_inactive_with_offensive_player_presence_stops_export(self):
        game = self.games[0]
        self.write("boxscores/week_10.json", {"season": 2026, "week": 10, "games": [{
            **{k: game[k] for k in ("game_id", "home", "away", "home_score", "away_score")},
            "players": [{"player_id": self.inactive["player_id"], "player": self.inactive["player"],
                         "team": "NO", "carries": 1}]}]})
        with self.assertRaisesRegex(ValueError, "inactive conflicts"):
            bridge.build(self.root, NOW)

    def test_source_mutation_and_original_identity_conflict_are_rejected(self):
        name = "boxscores/verified_gamebook_2026_10_CAR_NO.json"
        document = bridge.read(self.root / name)
        document["players"][0]["receiving_yards"] += 1
        self.write(name, document)
        with self.assertRaisesRegex(ValueError, "Unreviewed"):
            bridge.build(self.root, NOW)
        self.write(name, bridge.read(PUBLIC / name))
        self.rows([{**self.row, "player": "Different Player"}])
        with self.assertRaisesRegex(ValueError, "identity conflict"):
            bridge.build(self.root, NOW)

    def test_postkickoff_and_wrong_opponent_quotes_cannot_gain_an_actual(self):
        self.rows([{**self.row, "captured_at": self.games[0]["kickoff_utc"]},
                   {**self.row, "opponent": "ATL"}])
        document = bridge.build(self.root, NOW)
        self.assertEqual(document["counts"]["exact_standard_actual_scopes"], 0)

    def test_legacy_receipts_cannot_expand_and_date_precision_is_preserved(self):
        missing = {k: v for k, v in self.inactive.items() if k != "evidence"}
        self.write("verified_inactives_2026.json", {"season": 2026, "inactives": [missing]})
        with self.assertRaisesRegex(ValueError, "Unreviewed legacy"):
            bridge.build(self.root, NOW)
        self.add_game("2026_10_SF_DAL")
        legacy = copy.deepcopy(next(r for r in INACTIVES if r["player"] == "Mike Evans"))
        self.write("verified_inactives_2026.json", {"season": 2026, "inactives": [self.inactive, legacy]})
        document = bridge.build(self.root, NOW)
        record = next(r for r in document["records"] if r["player"] == "Mike Evans")
        self.assertEqual(record["evidence"]["receipt"]["published_at"], "2026-11-15")
        self.assertEqual(record["evidence"]["proof_policy"], "pinned_legacy_official_attribution")

    def test_reviewed_no_offense_void_has_exact_standard_scope(self):
        self.add_game("2026_10_JAX_TEN")
        source = bridge.read(PUBLIC / bridge.no_offense.FILENAME)
        receipt = next(r for r in source["records"] if r["player"] == "Ameer Abdullah")
        self.write(bridge.no_offense.FILENAME, {**source, "records": [receipt]})
        market = receipt["standard_markets"][0]
        row = {**self.row, **market, **{k: receipt[k] for k in ("game_id", "player_id", "player", "team")},
               "opponent": "TEN", "stat": "Rush Attempts"}
        self.rows([self.row, row, {**row, "odds_type": "demon"},
                   {**row, "captured_at": "2026-11-14T01:00:00+00:00"}])
        document = bridge.build(self.root, NOW)
        voids = [r for r in document["records"] if r["void"] and r["scope"] is not None]
        self.assertEqual(len(voids), 1)
        self.assertEqual(voids[0]["actuals"], {})
        self.assertEqual(voids[0]["scope"], {k: row[k] for k in bridge.SCOPE_FIELDS})
        self.assertEqual(voids[0]["evidence"]["kind"], "reviewed_no_offense")

    def test_unchanged_fact_replay_keeps_first_verification_not_a_fresh_capture(self):
        first = bridge.build(self.root, NOW)
        later = bridge.build(self.root, NOW + timedelta(minutes=5))
        self.assertEqual(bridge.preserve_verification_times(later, first), first)
        bad = copy.deepcopy(first)
        bad["records"][0]["final_verified_at"] = (NOW + timedelta(days=1)).isoformat()
        bad["records"][0]["record_sha256"] = bridge.digest({k: v for k, v in bad["records"][0].items() if k != "record_sha256"})
        result = bridge.preserve_verification_times(later, bad)
        self.assertNotIn((NOW + timedelta(days=1)).isoformat(), [r["final_verified_at"] for r in result["records"]])

    def test_conflicting_original_frozen_values_are_not_silently_deduplicated(self):
        self.rows([self.row, {**self.row, "proj": "99"}])
        with self.assertRaisesRegex(ValueError, "Conflicting original"):
            bridge.build(self.root, NOW)


if __name__ == "__main__":
    unittest.main()
