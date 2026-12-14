"""Unmodeled real quotes stay visible without fabricated forecasts or grades."""
import copy
import csv
import io
import json
from pathlib import Path
import sys
import unittest
from datetime import datetime, timezone

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from nfl_quote_only import build_quote_only

ROOT = Path(__file__).resolve().parents[1]
COMMIT = "a" * 40
NOW = datetime(2026, 12, 14, 4, 40, tzinfo=timezone.utc)
CAPTURE = "2026-12-14T02:09:40.519976+00:00"
CHUNK = "latest_2026_00.csv"


def fixture():
    # Only the observed provider fields are retained in this fixture; model
    # features, training receipts, health internals, and credentials are absent.
    coverage = json.loads((ROOT / "tests/fixtures/nfl_quote_only_receipt_20261214.json").read_text())
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=["captured_at", "projection_id", "game_id", "odds_type", "provider_game_id"])
    writer.writeheader()
    writer.writerows(dict(captured_at=CAPTURE, projection_id="modeled-" + str(i),
                         game_id="2026_14_PIT_JAX", odds_type="standard",
                         provider_game_id="NFL_game_JYK6vkpMDJCTGQkcle1NarLA") for i in range(47))
    manifest = dict(season=2026, captured_at=CAPTURE, files=[CHUNK])
    schedule = dict(season=2026, games=[dict(game_id="2026_14_PIT_JAX", away="PIT", home="JAX",
                                          kickoff_utc="2026-12-15T01:15:00+00:00")])
    return manifest, {CHUNK:out.getvalue().encode()}, coverage, schedule


def export(values=None, previous=None, commit=COMMIT, now=NOW):
    return build_quote_only(*(values or fixture()), commit, previous, now)


def full_board_fixture():
    values = fixture()
    values[2].update(schema="NFL_CAPTURE_COVERAGE_V2", provider_board_complete=True,
        source_scope="all_observed_nfl_provider_standard_offers",
        pagination=dict(schema="NFL_PROVIDER_PAGINATION_V1", complete=True, includes_unsupported_stats=True,
            pages_fetched=2, raw_projection_count=290, unique_projection_ids=290, nfl_projection_count=290,
            excluded_non_nfl_projection_count=0, completion_method="declared_total_pages",
            declared_total_count=290, declared_total_pages=2))
    for i, r in enumerate(values[2]["unmatched"]):
        r.update(provider_player_id="provider-player-" + str(i), provider_is_pregame=True)
    return values


class NFLQuoteOnlyTests(unittest.TestCase):
    def test_current_real_receipt_accounts_for_all_66_standard_offers(self):
        result = export()
        self.assertEqual(result["coverage"]["modeled_standard_offers"], 47)
        self.assertEqual(result["coverage"]["verified_quote_only_offers"], 19)
        self.assertEqual(result["coverage"]["observed_standard_offers_accounted_for"], 66)
        self.assertEqual(result["coverage"]["excluded_unmatched_offers"], 0)
        mason = [r for r in result["records"] if r["player"] == "Mason Rudolph"]
        self.assertEqual(len(mason), 6)
        self.assertEqual(next(r["line"] for r in mason if r["target"] == "PASS_YDS"), 182.5)
        self.assertEqual({r["player"] for r in result["records"] if r["player"] in ("Chris Boswell", "Cam Little")}, {"Chris Boswell", "Cam Little"})
        self.assertTrue(all(r["projection"] is None and r["model_estimate"] is None and r["quote_only"] is True for r in result["records"]))
        self.assertTrue(all("player_id" not in r and "grade" not in r for r in result["records"]))

    def test_capture_and_source_identity_are_required(self):
        values = fixture()
        values[2]["captured_at"] = "2026-12-14T02:00:00+00:00"
        with self.assertRaisesRegex(ValueError, "match.*capture"):
            export(values)
        with self.assertRaisesRegex(ValueError, "pinned"):
            export(commit="main")

    def test_incomplete_or_duplicate_offer_receipts_fail_closed(self):
        for mutation in (lambda c:c["unmatched"].pop(),
                         lambda c:c.update(provider_standard_offers=65),
                         lambda c:c.update(identity_matched_provider_standard_offers=47),
                         lambda c:c["unmatched"][1].update(projection_id=c["unmatched"][0]["projection_id"]),
                         lambda c:c["unmatched"][0].update(projection_id="modeled-0")):
            with self.subTest(mutation=mutation):
                values = fixture(); mutation(values[2])
                with self.assertRaises(ValueError): export(values)

    def test_wrong_teams_kickoff_or_ambiguous_schedule_cannot_make_a_quote(self):
        for field, value in (("provider_team", "SEA"), ("provider_start_time", "2026-12-15T01:20:00Z")):
            with self.subTest(field=field):
                values = fixture(); values[2]["unmatched"][0][field] = value
                with self.assertRaisesRegex(ValueError, "unique exact"):
                    export(values)
        values = fixture(); values[3]["games"].append({**values[3]["games"][0], "game_id":"other-game"})
        with self.assertRaisesRegex(ValueError, "unique exact"):
            export(values)

    def test_no_postkickoff_or_future_observations(self):
        values = fixture(); values[3]["games"][0]["kickoff_utc"] = CAPTURE
        for r in values[2]["unmatched"]: r["provider_start_time"] = CAPTURE
        with self.assertRaisesRegex(ValueError, "before kickoff"):
            export(values)
        with self.assertRaisesRegex(ValueError, "capture time"):
            export(now=datetime(2026, 12, 13, tzinfo=timezone.utc))

    def test_unverified_identity_is_counted_and_never_promoted(self):
        values = fixture(); values[2]["unmatched"][0]["reason"] = "no verified pregame model match; may be unsupported, injured, ambiguous or outside slate"
        result = export(values)
        self.assertEqual(result["coverage"]["provider_standard_offers"], 66)
        self.assertEqual(result["coverage"]["verified_quote_only_offers"], 18)
        self.assertEqual(result["coverage"]["excluded_unmatched_offers"], 1)

    def test_previous_pregame_quotes_survive_a_new_empty_unmodeled_cohort(self):
        before = export()
        values = fixture()
        capture = "2026-12-15T02:00:00+00:00"
        values[0]["captured_at"] = capture
        values[2].update(captured_at=capture, provider_standard_offers=47,
                         identity_matched_provider_standard_offers=47,
                         unmatched_provider_standard_offers=0, unmatched=[])
        values[1][CHUNK] = values[1][CHUNK].replace(CAPTURE.encode(), capture.encode())
        after = export(values, before, "b" * 40, datetime(2026, 12, 15, 3, tzinfo=timezone.utc))
        self.assertEqual(after["records"], [])
        self.assertEqual(after["frozen_records"], before["frozen_records"])
        self.assertTrue(all(r["captured_at"] == CAPTURE for r in after["frozen_records"]))

    def test_republication_does_not_refresh_age_or_create_duplicate_history(self):
        before = export()
        after = export(previous=before, commit="b" * 40)
        self.assertEqual(after, before)
        self.assertEqual(len(after["frozen_records"]), 19)

    def test_complete_v2_board_keeps_raw_unsupported_stat_without_inventing_a_model(self):
        values = full_board_fixture()
        offer = values[2]["unmatched"][0]
        offer.update(stat="Kicking Points", reason="provider_stat_not_modeled")
        values[2]["identity_matched_provider_standard_offers"] = 47
        result = export(values)
        record = next(r for r in result["records"] if r["provider_projection_id"] == offer["projection_id"])
        self.assertEqual(record["stat"], "Kicking Points")
        self.assertIsNone(record["target"])
        self.assertIsNone(record["projection"])
        self.assertIsNone(record["model_estimate"])
        self.assertTrue(record["provider_is_pregame"])
        self.assertEqual(record["provider_player_id"], offer["provider_player_id"])
        self.assertTrue(result["coverage"]["provider_board_complete"])

    def test_v2_incomplete_pagination_never_claims_full_provider_coverage(self):
        for change in (dict(complete=False), dict(includes_unsupported_stats=False),
                       dict(unique_projection_ids=289), dict(raw_projection_count=66), dict(pages_fetched=21),
                       dict(declared_total_count=291), dict(declared_total_pages=3), dict(declared_total_pages=None)):
            with self.subTest(change=change):
                values = full_board_fixture(); values[2]["pagination"].update(change)
                with self.assertRaisesRegex(ValueError, "pagination"):
                    export(values)

    def test_v2_unverified_live_and_unscheduled_offers_remain_in_visible_denominator(self):
        values = full_board_fixture()
        values[2]["unmatched"][0].update(provider_is_pregame=False)
        values[2]["unmatched"][1].update(provider_player_id="")
        values[2]["unmatched"][2].update(provider_start_time=CAPTURE)
        values[2]["unmatched"][3].update(provider_team="SEA")
        result = export(values)
        self.assertEqual(result["coverage"]["provider_standard_offers"], 66)
        self.assertEqual(result["coverage"]["verified_quote_only_offers"], 15)
        self.assertEqual(result["coverage"]["excluded_reasons"], dict(pregame_identity_unverified=2,not_pregame=1,schedule_identity_unverified=1))

    def test_multi_player_combo_is_counted_without_fabricating_one_player_or_team(self):
        values = full_board_fixture()
        values[2]["unmatched"][0].update(player="Cam Little + Chris Boswell", stat="Kicking Points (Combo)",
            provider_team="JAC/PIT", reason="provider_stat_not_modeled")
        result = export(values)
        self.assertEqual(result["coverage"]["provider_standard_offers"], 66)
        self.assertEqual(result["coverage"]["verified_quote_only_offers"], 18)
        self.assertEqual(result["coverage"]["excluded_reasons"], {"multi_player_combo_offer":1})

    def test_conflicting_same_capture_or_identity_and_fabricated_models_are_rejected(self):
        before = export()
        values = fixture(); values[2]["unmatched"][0]["line"] += 1
        with self.assertRaisesRegex(ValueError, "conflicts"):
            export(values, before)
        values = fixture(); values[2]["unmatched"][0]["player"] = "Different person"
        with self.assertRaisesRegex(ValueError, "identity changed"):
            export(values, before)
        bad = copy.deepcopy(before); bad["frozen_records"][0]["projection"] = 200
        with self.assertRaisesRegex(ValueError, "cannot contain a model"):
            export(previous=bad)


if __name__ == "__main__":
    unittest.main()
