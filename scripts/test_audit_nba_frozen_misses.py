import contextlib
import io
import json
import unittest
from unittest.mock import patch

from audit_nba_frozen_misses import audit, box_index, classify, dedup, main, policy
from audit_frozen_standard_cluster_calibration import NBA_BASELINE, timestamp


C = "2026-11-12T00:00:00Z"
T = "2026-11-12T00:30:00Z"
DAY = "2026-11-11"  # Eastern day even though UTC is Nov 12.
GAME = (timestamp(T).isoformat(), ("BOS", "NYK"))


def row(pid="1", p=.75, grade="loss", *, actual=14.):
    return dict(key=(GAME, pid, "PTS", 16.5, "MORE"), market="PTS", game=GAME, day=DAY,
                team="BOS", opponent="NYK", capture=timestamp(C), p=p, outcome=grade,
                actual=actual, source="NBA_CDN_FINAL", source_game_id="0022000001",
                version=NBA_BASELINE, projection=20., minutes_diagnostic={
                    "schema": "SAME_FROZEN_FORECAST_MINUTES_V1", "projection_method": NBA_BASELINE,
                    "forecast_captured_at": C, "observed_at": C, "expected_minutes": 30.})


def box(**kw):
    return dict({"source": "NBA_CDN_FINAL", "final_confirmed": True,
                 "source_game_id": "0022000001", "nba_person_id": "1", "team": "BOS",
                 "opponent": "NYK", "date": DAY, "MIN": 21., "PTS": 14., "REB": 3.,
                 "AST": 2., "PRA": 19.}, **kw)


def boxes(*inputs):
    return box_index({"version": 1, "rows": list(inputs)})


def native_row(**kw):
    return dict({"start": T, "captured_at": C, "market_updated": "2026-11-11T23:57:00Z",
                 "player_id": "1", "team": "BOS", "opponent": "NYK", "stat": "PTS",
                 "projection": 20., "line": 16.5, "estimated_hit_chance": {
                     "method": NBA_BASELINE, "modeled_direction": "More",
                     "modeled_selected_probability": .75, "modeled_more_probability": .75,
                     "modeled_less_probability": .25, "modeled_push_probability": 0.},
                 "pickem_tier": "standard", "standard_line_two_sided_verified": True, "grade": "GRADED",
                 "direction_hit": False, "actual": 14., "final_source": "NBA_CDN_FINAL",
                 "source_game_id": "0022000001"}, **kw)


def native_ledger(*rows):
    return {"status": "FROZEN_NEW_AI_ALL_MARKET", "records": list(rows)}


SHADOW = {"status": "IMMUTABLE_PROSPECTIVE_MATCHUP_FORECAST_ARCHIVE", "version": 1, "forecasts": []}


class AuditTests(unittest.TestCase):
    def test_exact_final_and_frozen_minutes(self):
        out = classify(row(), boxes(box()))
        self.assertEqual(out["classification"], "MINUTES_SENSITIVE_COUNTERFACTUAL")
        self.assertEqual(out["same_rate_at_actual_minutes"], 14.)

    def test_late_or_wrong_model_minutes_are_withheld(self):
        for edit in ({"observed_at": T}, {"forecast_captured_at": T}, {"projection_method": "OTHER"}):
            x = row()
            x["minutes_diagnostic"].update(edit)
            self.assertEqual(classify(x, boxes(box()))["classification"], "NO_PROVEN_FROZEN_MINUTES")

    def test_wrong_box_or_conflict_fails_closed(self):
        for edit in ({"source_game_id": "unmatched"}, {"source": "ESPN_FINAL"},
                     {"team": "NYK", "opponent": "BOS"}, {"date": "2026-11-12"}, {"nba_person_id": "2"},
                     {"dnp_final_verified": True}):
            self.assertEqual(classify(row(), boxes(box(**edit)))["classification"], "EXACT_FINAL_MINUTES_MISSING")
        self.assertEqual(classify(row(), boxes(box(), box(MIN=24.)))["classification"], "FINAL_MINUTES_CONFLICT")
        self.assertEqual(classify(row(), boxes(box(PTS=15., PRA=20.)))["classification"], "FINAL_STAT_DISAGREES_WITH_GRADE")

    def test_dedup_preserves_earliest_estimate(self):
        a, b = row(grade="pending", actual=None), row(p=.9)
        b["capture"] = timestamp("2026-11-12T00:01:00Z")
        self.assertEqual(dedup([b, a])[a["key"]]["p"], .75)
        self.assertEqual(dedup([b, a])[a["key"]]["outcome"], "loss")
        with self.assertRaisesRegex(ValueError, "grade"):
            dedup([b, row(grade="win", actual=17)])

    def test_equal_coverage_before_outcomes(self):
        a, b, c, d = [row(str(i), p, g) for i, p, g in zip(
            range(4), (.9, .8, .7, .6), ("void", "loss", "win", "push"))]
        left = {r["key"]: r for r in (a, b, c, d)}
        right = {r["key"]: {**r, "p": 1.5 - r["p"]} for r in (a, b, c, d)}
        added = row("5", .99, "win")
        right[added["key"]] = added
        out = policy(left, right, 50)
        self.assertEqual((out["exact_union"], out["exact_common_rankable"]), (5, 4))
        self.assertEqual((out["baseline_retained"]["picks"], out["challenger_retained"]["picks"]), (2, 2))
        self.assertEqual((out["baseline_retained"]["voids"], out["challenger_retained"]["pushes"]), (1, 1))
        self.assertEqual(out["walk_forward"][0]["test_date"], DAY)
        self.assertEqual(out["challenger_minus_baseline_wins_per_common_decision"]["date_game_weighted"], .5)

    def test_only_exact_standard_and_pregame_rows_in_native_audit(self):
        ledger = native_ledger(native_row(), native_row(pickem_tier="demon"), native_row(captured_at=T))
        report = audit(ledger, SHADOW, {"version": 1, "rows": [box()]})
        self.assertEqual(report["exclusions"], {"not_exact_standard": 1, "not_verified_pregame": 1})
        self.assertEqual(report["markets"]["PTS"]["high_confidence"]["losses"], 1)
        self.assertEqual(report["markets"]["PTS"]["miss_diagnostics"], {"NO_PROVEN_FROZEN_MINUTES": 1})

    def test_cli_hashes_input_and_outputs_research_report(self):
        data = (native_ledger(native_row()), SHADOW, {"version": 1, "rows": [box()]})
        dst = io.StringIO()
        with patch("pathlib.Path.read_bytes", side_effect=[json.dumps(x).encode() for x in data]):
            with contextlib.redirect_stdout(dst):
                main(["--root", "never-written"])
        self.assertEqual(len(json.loads(dst.getvalue())["source_sha256"]), 3)
        self.assertTrue(json.loads(dst.getvalue())["research_only"])


if __name__ == "__main__":
    unittest.main()
