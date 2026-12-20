"""Evidence reconciliation never manufactures probabilities or final outcomes."""

from collections import defaultdict
from copy import deepcopy
import unittest

from learning import evidence_audit as audit, pipeline
from learning.feeds import dt, stamp


NOW = stamp("2026-12-18T22:00:00Z")


def decision(pid, *, hours=-24, stat="AST", line=5.5, probability=0.6, sport="NBA"):
    tip = NOW + dt.timedelta(hours=hours)
    captured = tip - dt.timedelta(hours=2)
    return dict(game="game-" + str(hours), fixture="AAA @ BBB", sport=sport,
                start=tip.isoformat(), team="AAA", pid=pid, player="Player " + pid,
                stat=stat, capture=captured.isoformat(), saved=(captured + dt.timedelta(minutes=1)).isoformat(),
                line=line, p=probability if line is not None else None,
                cohort="v1|" + sport + " " + stat + "|A", side=1,
                models=dict.fromkeys("ABCDE", 6.0))


def freeze(*rows):
    store = {}
    for row in rows:
        pipeline.record(store, row)
    return store


class EvidenceReconciliationTests(unittest.TestCase):
    def test_matches_settlement_without_counting_quote_refreshes_as_new_cases(self):
        forecast = decision("forecast", line=None)
        quoted = decision("quoted")
        refreshed = dict(quoted, capture=(stamp(quoted["capture"]) + dt.timedelta(minutes=20)).isoformat(),
                         saved=(stamp(quoted["saved"]) + dt.timedelta(minutes=20)).isoformat(), line=6.5)
        excluded = decision("excluded")
        pending = decision("pending", hours=-5)
        future = decision("future", hours=1)
        store = freeze(forecast, quoted, refreshed, excluded, pending, future)
        finals = {pipeline.key(forecast): 0, pipeline.key(quoted): 7, pipeline.key(excluded): "excluded"}
        _, _, expected = pipeline.settle(store, finals, defaultdict(list), NOW)
        before = deepcopy((store, finals))
        result = audit.build(NOW, store, finals, report_counts=expected,
                             sources={pipeline.key(excluded): {"exclusion_reasons": ["EXCLUDED_VERIFIED_DNP"]}})
        self.assertEqual((store, finals), before)
        self.assertTrue(result["reconciliation"]["published_counts_match"])
        self.assertTrue(result["reconciliation"]["state_counts_match_ledger"])
        self.assertEqual(result["counts"]["records"], 5)
        self.assertEqual(result["counts"]["settled"], 2)
        self.assertEqual(result["counts"]["quote_observations"], 5)
        self.assertEqual(result["counts"]["settled_without_quote"], 1)
        self.assertEqual(result["counts"]["local_calibration_candidates"], 1)
        self.assertEqual(result["markets"]["NBA AST"]["first_probability_cohorts"], {"v1|NBA AST|A": 1})
        self.assertFalse(result["safeguards"]["promotion_authority"])

    def test_first_unavailable_probability_is_not_replaced_by_a_later_favorable_one(self):
        first = decision("p", probability=None)
        later = dict(first, p=0.9, capture=(stamp(first["capture"])+dt.timedelta(minutes=10)).isoformat(),
                     saved=(stamp(first["saved"])+dt.timedelta(minutes=10)).isoformat())
        result = audit.build(NOW, freeze(first, later), {pipeline.key(first): 9})
        self.assertEqual(result["counts"]["settled_without_probability"], 1)
        self.assertEqual(result["counts"]["local_calibration_candidates"], 0)

    def test_pending_aging_and_authoritative_source_mismatch_are_visible(self):
        boundary = decision("boundary", hours=-12)
        overdue = decision("overdue", hours=-13)
        source_missing = decision("source", hours=-2, sport="NFL")
        result = audit.build(NOW, freeze(boundary, overdue, source_missing), {},
                             sources={pipeline.key(source_missing): {"statuses": ["graded"]}})
        self.assertEqual(result["pending"]["count"], 3)
        self.assertEqual(result["pending"]["overdue"], 1)
        self.assertEqual(result["pending"]["by_reason"]["source_final_not_accepted"], 1)
        self.assertEqual(result["pending"]["oldest_start"], overdue["start"])
        self.assertEqual(result["status"], "action_required")

    def test_overdue_alert_samples_are_not_crowded_out_by_recent_pending(self):
        recent = decision("recent", hours=-2)
        overdue = decision("overdue", hours=-13)
        overdue_two = decision("overdue-two", hours=-14)
        first = {"a": {"first": recent}, "b": {"first": overdue},
                 "c": {"first": overdue_two}}
        result = audit.build(NOW, first, {}, sample_limit=1,
                             sources={audit._key(overdue): {"statuses": ["GRADED"]}})
        self.assertEqual(result["pending"]["examples"][0]["player_id"], "recent")
        alert = next(a for a in result["alerts"] if a["code"] == "overdue_verified_finals")
        self.assertEqual(alert["count"], 2)
        self.assertEqual(len(alert["examples"]), 1)
        example = alert["examples"][0]
        self.assertEqual((example["game"], example["player_id"], example["market"]),
                         (overdue["game"], "overdue", "AST"))
        self.assertEqual(example["reason"], "source_final_not_accepted")
        self.assertEqual(example["source_statuses"], ["GRADED"])

    def test_bad_final_is_pending_and_zero_is_a_real_outcome(self):
        for bad in (float("nan"), float("inf"), True, "0", None):
            with self.subTest(value=bad):
                row = decision("p")
                result = audit.build(NOW, freeze(row), {pipeline.key(row): bad})
                self.assertEqual(result["counts"]["settled"], 0)
                self.assertEqual(result["pending"]["by_reason"]["invalid_verified_final_value"], 1)
        result = audit.build(NOW, freeze(row), {pipeline.key(row): 0})
        self.assertEqual(result["counts"]["settled"], 1)

    def test_exclusion_with_missing_reason_is_retained_and_flagged(self):
        row = decision("p")
        result = audit.build(NOW, freeze(row), {pipeline.key(row): "excluded"})
        self.assertEqual(result["counts"]["excluded"], 1)
        self.assertEqual(result["counts"]["settled"], 0)
        self.assertEqual(result["exclusions"]["unexplained"], 1)
        self.assertEqual(result["status"], "review_required")

    def test_mismatched_published_counts_are_an_error(self):
        row = decision("p")
        result = audit.build(NOW, freeze(row), {pipeline.key(row): 1}, report_counts={"settled": 2})
        self.assertFalse(result["reconciliation"]["published_counts_match"])
        self.assertIn("report_count_mismatch", [alert["code"] for alert in result["alerts"]])

    def test_duplicate_identity_and_bounded_samples_do_not_hide_totals(self):
        rows = [decision(str(i)) for i in range(20)]
        store = freeze(*rows)
        store["unexpected-duplicate"] = deepcopy(next(iter(store.values())))
        result = audit.build(NOW, store, {}, sample_limit=2)
        self.assertEqual(result["counts"]["pending"], 21)
        self.assertEqual(len(result["pending"]["examples"]), 2)
        self.assertIn("duplicate_canonical_identity", [alert["code"] for alert in result["alerts"]])

    def test_active_calibration_is_separate_from_local_forecast_counts(self):
        row = decision("p")
        validation = {"cohorts": {
            row["cohort"]: {"active": True, "train": 109, "train_games": 18,
                            "holdout": 0, "holdout_games": 0, "status": "awaiting_training_evidence"},
            "v1|NBA AST|retired": {"active": False, "train": 900},
            "v1|NBA PTS|A": {"active": True, "train": 258},
        }}
        result = audit.build(NOW, freeze(row), {pipeline.key(row): 3}, validation_report=validation)
        active = result["markets"]["NBA AST"]["active_calibration"]
        self.assertEqual(set(active), {row["cohort"]})
        self.assertEqual(active[row["cohort"]]["train"], 109)
        self.assertEqual(result["counts"]["local_calibration_candidates"], 1)


class SourceReasonTests(unittest.TestCase):
    def test_nba_repeated_reasons_and_late_capture_do_not_manufacture_exclusions(self):
        row = dict(game="a @ b", start="2026-12-17T01:00:00Z", team="AAA", player_id="p", stat="AST",
                   captured_at="2026-12-16T22:00:00Z", status="EXCLUDED_VERIFIED_DNP", final_source="NBA_CDN_FINAL")
        result = audit.source_statuses([row, row, dict(row, captured_at=row["start"]),
                                       dict(row, player_id="unverified", final_source=None)])
        key = ("NBA", "a @ b", stamp(row["start"]), "AAA", "p", "AST")
        self.assertEqual(result[key]["exclusion_reasons"], ["EXCLUDED_VERIFIED_DNP"])
        self.assertEqual(result[(*key[:4], "unverified", "AST")]["exclusion_reasons"], [])

    def test_verified_nfl_void_scope_is_exact_and_only_extends_to_longest_markets(self):
        games = {"g": dict(kickoff_utc="2026-12-17T01:00:00Z", status="final", home="AAA", away="BBB")}
        row = dict(game_id="g", team="AAA", opponent="BBB", player_id="p", target="REC_YDS",
                   captured_at="2026-12-16T23:00:00Z", grade_status="void_verified_inactive",
                   odds_type="standard", result="Void", actual="", won="")
        sources = audit.source_statuses(nfl_rows=[row, row, dict(row, player_id="wrong", opponent="CCC"),
                                                 dict(row, player_id="nonstandard", odds_type="goblin")], nfl_games=games)
        key = ("NFL", "g", stamp(games["g"]["kickoff_utc"]), "AAA", "p")
        self.assertEqual(sources[(*key, "REC_YDS")]["exclusion_reasons"], ["NFL_VERIFIED_INACTIVE"])
        self.assertEqual(sources[(*key, "Longest Reception")]["exclusion_reasons"], ["NFL_VERIFIED_INACTIVE"])
        self.assertNotIn((*key, "RUSH_YDS"), sources)
        self.assertNotIn((*key[:4], "wrong", "REC_YDS"), sources)
        self.assertEqual(sources[(*key[:4], "nonstandard", "REC_YDS")]["exclusion_reasons"], [])


class CaptureEvidenceTests(unittest.TestCase):
    def test_partial_returned_scope_is_not_confused_with_retained_lines(self):
        report = dict(checked_at=(NOW-dt.timedelta(minutes=2)).isoformat(),
                      components={"player_market_capture": {"games": [
                          {"markets": {"AST": {"state": "saved", "lines": 82}}}]}},
                      active_standard_source={"observed_at": (NOW-dt.timedelta(minutes=3)).isoformat(),
                                              "partner_returned_scope": {"provider_board_complete": False,
                                                                        "returned_scope_complete": False,
                                                                        "quote_only_or_supported_by_stat": {"Assists": 48}}})
        value = audit.capture_summary(report, NOW)
        self.assertEqual(value["markets"]["NBA AST"]["retained_saved_lines"], 82)
        self.assertEqual(value["markets"]["NBA AST"]["latest_returned_provider_contracts"], 48)
        self.assertFalse(value["provider_board_complete"])
        self.assertEqual(value["markets"]["NBA AST"]["states"], {"saved": 1})
        report["checked_at"] = (NOW+dt.timedelta(minutes=1)).isoformat()
        self.assertEqual(audit.capture_summary(report, NOW)["markets"], {})

    def test_aware_clock_and_bounded_limit_are_required(self):
        with self.assertRaises(ValueError):
            audit.build(NOW.replace(tzinfo=None), {}, {})
        with self.assertRaises(ValueError):
            audit.build(NOW, {}, {}, sample_limit=-1)


if __name__ == "__main__":
    unittest.main()
