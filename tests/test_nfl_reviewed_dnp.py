"""Explicit snap zeroes void only the original reviewed standard prop."""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import nfl_reviewed_dnp as d
from reconcile_nfl_picks import grade_finals

ROOT = Path(__file__).resolve().parents[1] / "docs/nfl/data"


class TestReviewedDnp(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((ROOT / d.FILENAME).read_text())
        self.schedule = {r["game_id"]: r for r in json.loads((ROOT / "schedule_2026.json").read_text())["games"]}
        self.scopes = d.load_reviewed_dnp(ROOT, self.schedule)
        self.rows = [{**market, **{k: record[k] for k in ("game_id", "player_id", "player", "team")},
                      "odds_type": "standard"}
                     for record in self.data["records"] for market in record["standard_markets"]]
        self.boxes = {row["game_id"]: {} for row in self.rows}

    def test_exact_four_reviewed_props_are_void_without_actual_or_win_loss(self):
        self.assertEqual(len(self.scopes), 4)
        grades, pending, count = grade_finals(self.rows, self.schedule, self.boxes, set(), no_offense_dnp=self.scopes)
        self.assertEqual((len(grades), len(pending), count), (4, 0, 4))
        self.assertTrue(all(r["grade_status"] == "void_verified_no_offensive_snap" and
                            r["actual"] == "" and r["won"] == "" and r["result"] == "Void" for r in grades))

    def test_absent_receipt_or_different_prop_never_becomes_dnp(self):
        self.assertFalse(grade_finals(self.rows, self.schedule, self.boxes, set())[0])
        original = self.rows[0]
        for field, value in (("target", "FPTS"), ("line", "3.5"), ("pick", "Less"),
                             ("captured_at", "2026-11-14T14:00:00Z"), ("odds_type", "goblin")):
            with self.subTest(field=field):
                row = {**original, field: value}
                grades, pending, _ = grade_finals([row], self.schedule, self.boxes, set(), no_offense_dnp=self.scopes)
                self.assertFalse(grades)
                self.assertEqual(pending[0]["grade_status"], "player_not_in_verified_boxscore")

    def test_unknown_or_positive_offense_count_cannot_be_a_zero_receipt(self):
        for value in ("", None, True, "1", "-1", "nan", "0.5"):
            record = copy.deepcopy(self.data["records"][0])
            record["snap_row"]["offense_snaps"] = value
            record["snap_row_sha256"] = d.row_digest(record["snap_row"])
            self.assertFalse(d.validate_record(record, self.schedule[record["game_id"]]))

    def test_exact_identity_fixture_source_and_final_are_mandatory(self):
        for field, value in (("source_url", "https://example.com"), ("player_id", "another"),
                             ("team", "BUF"), ("source_sha256", ""), ("snap_row_sha256", "0" * 64),
                             ("home_score", -1), ("observed_at", "2099-01-01T00:00:00Z")):
            record = {**self.data["records"][0], field: value}
            self.assertFalse(d.validate_record(record, self.schedule[record["game_id"]]))
        record = self.data["records"][0]
        self.assertFalse(d.validate_record(record, {**self.schedule[record["game_id"]], "status": "scheduled"}))

    def test_no_fantasy_score_or_altered_scope_is_admitted_by_loader(self):
        for change in ("fantasy", "duplicate", "postgame"):
            data = copy.deepcopy(self.data)
            market = data["records"][0]["standard_markets"][0]
            if change == "fantasy": market["target"] = "FPTS"
            if change == "duplicate": data["records"][0]["standard_markets"].append(dict(market))
            if change == "postgame": market["captured_at"] = "2026-12-14T00:00:00Z"
            with tempfile.TemporaryDirectory() as folder:
                (Path(folder) / d.FILENAME).write_text(json.dumps(data))
                with self.assertRaisesRegex(ValueError, "prop scope"):
                    d.load_reviewed_dnp(folder, self.schedule)

    def test_contradictory_offensive_boxscore_stops_publication(self):
        row = self.rows[0]
        boxes = {row["game_id"]: {row["player_id"]: {"carries": 1, "rushing_yards": 2}}}
        with self.assertRaisesRegex(ValueError, "DNP conflicts"):
            grade_finals([row], self.schedule, boxes, set(), no_offense_dnp=self.scopes)


if __name__ == "__main__":
    unittest.main()
