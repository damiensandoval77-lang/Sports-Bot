import hashlib
import json
import unittest

from audit_frozen_standard_cluster_calibration import NBA_SHADOW, timestamp
from audit_nba_top5_source_scope import CORRECTION, corrections, digest, rank_partitions, shadow_candidates, strict_pool, nfl_inventory
from test_audit_nba_frozen_top5 import native, native_ledger, schedule


def fixture():
    return strict_pool(native_ledger(native()), schedule())


def shadow(archived="2026-11-11T23:08:00Z", prospect=True, line=16.5):
    r = {**native(), "line": line, "original_side": "MORE", "captured_at": "2026-11-11T23:05:00Z",
         "research_snapshot_captured_at": archived, "observed_as_prospective": prospect,
         "source_run_id": "one-version"}
    r["estimated_hit_chance"].update({"method": NBA_SHADOW, "model_id": "one-version",
         "source_provenance": {k: "2026-11-11T23:04:00Z" for k in (
            "position_observed_at", "rating_observed_at", "player_observed_at", "minutes_snapshot_at")},
         "research_only": True})
    return r


def doc(*r):
    return {"status": "IMMUTABLE_PROSPECTIVE_MATCHUP_FORECAST_ARCHIVE",
            "version": 1, "forecasts": list(r)}


class ScopeTests(unittest.TestCase):
    def test_capture_is_not_receipt_and_strict_tip_controls(self):
        p, _, cut, _ = fixture()
        versions, excluded = shadow_candidates(doc(shadow(), shadow("2026-11-11T23:31:00Z")), p, cut)
        self.assertEqual(excluded, {"after_first_league_tip": 1})
        self.assertEqual(sum(map(len, versions.values())), 1)

    def test_shadow_must_join_same_earliest_line_and_provenance(self):
        p, _, cut, _ = fixture()
        versions, excluded = shadow_candidates(doc(shadow(line=17.5), shadow(prospect=False)), p, cut)
        self.assertEqual(versions, {})
        self.assertEqual(excluded, {"shadow_no_original_frozen_pick": 1, "shadow_unverified_provenance": 1})

    def test_dedup_and_separate_run_partitions(self):
        p, _, cut, _ = fixture()
        newer = shadow()
        newer["source_run_id"] = newer["estimated_hit_chance"]["model_id"] = "other-version"
        versions, excluded = shadow_candidates(doc(shadow(), shadow(), newer), p, cut)
        self.assertEqual(sorted(map(len, versions.values())), [1, 1])
        self.assertEqual(excluded, {"repeated_receipts_for_same_model_and_exact_pick": 1})

    def test_common_slots_and_matched_original_controls(self):
        p, days, cut, _ = fixture()
        v, _ = shadow_candidates(doc(shadow()), p, cut)
        report = rank_partitions(p, next(iter(v.values())), days)
        self.assertEqual(report["dates"]["2026-11-11"]["equal_card_cap"], 1)
        self.assertEqual(report["arms"]["original_matched_top5"]["picks"], 1)
        self.assertEqual(report["arms"]["version_top5_one_per_player"]["picks"], 1)
        self.assertEqual(report["arms"]["version_top5"]["unused_slots"], 4)

    def test_correction_validates_exact_source_and_artifact(self):
        raw = native(probability=.75)
        chance = raw["estimated_hit_chance"]
        chance["draws"] = 20000
        spec = json.dumps({"model": CORRECTION, "base_method": chance["method"], "base_draws": 20000,
                           "preserve_original_direction": True, "intercept": 0., "slope": 0.}).encode()
        spec_hash = hashlib.sha256(spec).hexdigest()
        source_hash = digest(chance)
        key = [CORRECTION, spec_hash, *(str(raw[k]) for k in ("player_id", "team", "opponent", "game",
                                                                "start", "stat", "line", "captured_at")), source_hash]
        receipt = {**raw, "model": CORRECTION, "original_side": "MORE",
                   "source_captured_at": raw["captured_at"], "source_market_updated": raw["market_updated"],
                   "applied_at": "2026-11-11T23:15:00Z", "original_direction_preserved": True,
                   "historical_forecast_modified": False, "grade_modified": False,
                   "source_method": chance["method"], "raw_estimated_hit_chance": chance,
                   "source_estimate_sha256": source_hash, "calibration_spec_sha256": spec_hash,
                   "receipt_key": digest(key), "raw_original_side_probability": .75,
                   "probability_more": .5, "probability_less": .5, "probability_push": 0.,
                   "corrected_original_side_probability": .5}
        ledger = native_ledger(raw)
        p, _, cut, _ = strict_pool(ledger, schedule())
        d = {"status": "FROZEN_PRETIP_NBA_CONFIDENCE_CORRECTIONS", "model": CORRECTION,
             "records": [receipt, {**receipt, "source_estimate_sha256": "changed"},
                         {**receipt, "corrected_original_side_probability": .6}]}
        versions, excluded = corrections(d, spec, ledger, p, cut)
        self.assertEqual(sum(map(len, versions.values())), 1)
        self.assertEqual(excluded, {"unverified_immutable_receipt": 1, "correction_probability_does_not_match_spec": 1})

    def test_nfl_pending_must_not_be_relabeled_as_pass_or_loss(self):
        doc = {"archive": [{"odds_type": "standard", "grade_status": "pending"}]}
        data = nfl_inventory(doc, {"games": []})
        self.assertEqual(data["file_counts"]["archive"]["excluded_standard_rows"], {"not_graded": 1})
        self.assertIn("WITHHELD", data["replay"])


if __name__ == "__main__":
    unittest.main()
