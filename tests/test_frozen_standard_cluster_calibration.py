"""Regression checks for the offline frozen-line calibration CLI."""
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_frozen_standard_cluster_calibration as audit


def sample(day, game, player, probability=.8, outcome="win", actual=11):
    return dict(day=day, game=game, key=(game, player, "PTS", 10, "MORE"),
                p=probability, outcome=outcome, actual=actual)


def nba():
    return dict(player_id="123", team="PHI", opponent="BOS", stat="PTS", line=10,
                pickem_tier="standard", standard_line_two_sided_verified=True,
                start="2026-11-10T00:00:00Z", captured_at="2026-11-09T23:00:00Z",
                market_updated="2026-11-09T22:00:00Z", grade="GRADED", actual=11,
                final_source="NBA_CDN_FINAL", source_game_id="12345", direction_hit=True,
                estimated_hit_chance=dict(method=audit.NBA_BASELINE, modeled_direction="More",
                    modeled_more_probability=.8, modeled_less_probability=.1,
                    modeled_push_probability=.1, modeled_selected_probability=.8))


def ledger(*rows):
    return {"status":"FROZEN_NEW_AI_ALL_MARKET", "records":list(rows)}


class ClusterCalibrationTests(unittest.TestCase):
    def test_cluster_equal_weight_and_no_interval_with_few_dates(self):
        rows = [(sample("d1","g1",i),1) for i in range(30)]
        rows += [(sample("d1","g2",1),0), (sample("d2","g3",1),0)]
        result = audit.cluster(rows)
        self.assertEqual((result["rows"], result["games"], result["dates"]), (32,3,2))
        self.assertEqual(result["date_game_weighted"], .25)
        self.assertIsNone(result["date_bootstrap_95"])
        large = [(sample(str(i),str(i),1),i % 2) for i in range(7)]
        self.assertEqual(audit.cluster(large), audit.cluster(list(reversed(large))))
        self.assertIsNotNone(audit.cluster(large)["date_bootstrap_95"])

    def test_bins_missing_probability_and_separate_outcomes(self):
        rows = [sample("d1","g1",i,p,out,x) for i,(p,out,x) in enumerate(
             ((1,"win",11),(.5,"push",10),(.8,"loss",9),(None,"win",11),
              (.8,"void",None),(.8,"pending",None)))]
        r = audit.summarize(rows)
        self.assertEqual(r["outcomes"], dict(win=2,loss=1,push=1,void=1,pending=1))
        self.assertEqual(r["probability_coverage"], 3/4)
        self.assertEqual(r["settled_hit_rate"], 2/3)
        self.assertAlmostEqual(r["brier"]["date_game_weighted"], (.25+.64)/3)
        self.assertEqual(r["bins"][-1]["rows"], 1)
        self.assertEqual(r["bins"][1]["share_of_resolved_rows"], .25)

    def test_only_exact_matched_directed_outcomes_in_sorted_holdouts(self):
        a = [sample("d2","g2",1,.5), sample("d1","g1",1,.8), sample("d2","g2",2,.6)]
        b = [sample("d2","g2",1,.9), sample("d1","g1",1,.9), sample("d2","g2",3,.6)]
        b[-1]["key"] = ("g2", 2, "PTS", 10, "LESS")
        r = audit.compare(a,b)
        self.assertEqual((r["overlapping_exact_picks"], r["union_exact_picks"]), (2,4))
        self.assertEqual([f["test_date"] for f in r["chronological_holdouts"]], ["d1","d2"])
        self.assertEqual([f["prior_paired_dates"] for f in r["chronological_holdouts"]], [0,1])
        self.assertLess(r["paired_delta_brier"]["date_game_weighted"], 0)
        b[0]["actual"] = 99
        with self.assertRaisesRegex(ValueError, "verified grade"):
            audit.compare(a,b)

    def test_cli_excludes_alt_late_and_score_does_not_become_probability(self):
        original = nba()
        nonstandard = dict(original, pickem_tier="demon")
        late = dict(original, captured_at=original["start"])
        score_only = dict(original, player_id="124",
                          estimated_hit_chance=dict(method="CONFIDENCE_SCORE",modeled_direction="More",
                                                    modeled_selected_probability=.99))
        sources = dict(nba=json.dumps(ledger(original, nonstandard, late, score_only)).encode(),
                       nfl=b"odds_type,grade_status\n",
                       **{"docs/nfl/data/schedule_2026.json":b'{"games":[]}'})
        f = io.StringIO()
        with contextlib.redirect_stdout(f):
            audit.main(["--nba-ledger","nba","--nfl-ledger","nfl","--nba-shadow",""],
                       read_bytes=lambda path: sources[str(path)])
        report = json.loads(f.getvalue())
        self.assertEqual(report["exclusions"]["NBA"],dict(not_exact_standard=1,not_verified_pregame=1))
        versions = report["cohorts"][0]["versions"]
        self.assertEqual(versions["CONFIDENCE_SCORE"]["brier"]["rows"], 0)
        self.assertEqual(versions[audit.NBA_BASELINE]["brier"]["rows"], 1)
        self.assertEqual(len(report["source_sha256"]),3)

    def test_shadow_requires_original_and_pregame_inputs(self):
        original = nba()
        capture = "2026-11-09T23:20:00Z"
        shadow = dict((k,original[k]) for k in ("player_id","team","opponent","stat","line","start"))
        shadow.update(captured_at=capture, research_snapshot_captured_at=capture, original_side="MORE",
                      observed_as_prospective=True, source_run_id="test")
        shadow["estimated_hit_chance"] = dict(original["estimated_hit_chance"],
            method=audit.NBA_SHADOW, research_only=True, model_id="test",
            source_provenance={k:capture for k in
                ("position_observed_at","rating_observed_at","player_observed_at","minutes_snapshot_at")})
        archive = {"status":"IMMUTABLE_PROSPECTIVE_MATCHUP_FORECAST_ARCHIVE","version":1,
                   "forecasts":[shadow, dict(shadow, line=20),
                                dict(shadow, research_snapshot_captured_at=shadow["start"])]}
        result = audit.build([ledger(original)], [], {"games":[]}, archive)
        self.assertEqual(result["exclusions"]["NBA"],
                         dict(shadow_no_original_frozen_pick=1,shadow_unverified_provenance=1))
        self.assertEqual(result["cohorts"][0]["walk_forward_version_comparisons"][0]
                         ["paired_delta_brier"]["rows"],1)

    def test_nfl_never_uses_model_pct_fallback(self):
        g = dict(game_id="game", kickoff_utc="2026-11-09T18:00:00Z", home="DEN",away="KC",status="final")
        row = dict(odds_type="standard",player_id="123",team="DEN",opponent="KC",target="REC",
                   game_id="game", captured_at="2026-11-09T17:00:00Z", line="1.5",
                   actual="1",pick="Less",result="Less", won="1",grade_status="graded", model_pct="95")
        result = audit.build([], [row], {"games":[g]})
        v = result["cohorts"][0]["versions"]["unversioned"]
        self.assertEqual(v["outcomes"]["win"],1)
        self.assertEqual(v["probability_coverage"],0)


if __name__ == "__main__":
    unittest.main()
