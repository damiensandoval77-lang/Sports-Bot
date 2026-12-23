"""Goblin provenance, exact-line probabilities, frozen forecasts and settlement."""
import copy
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from iphone_bot import nba_partner_board as partner
from iphone_bot import prizepicks_goblin_scope as scope
from iphone_bot import publish_goblin_candidates as publish
from iphone_bot.tests import test_nba_partner_board as partner_fixtures


class GoblinTests(unittest.TestCase):
    def test_compact_frozen_ledger_preserves_every_record_and_receipt(self):
        fixture = {"schema": publish.LEDGER_SCHEMA, "records": [
            {"id":str(i), "player":"José", "frozen_at":"2026-12-20T22:46:57Z",
             "evidence":{"seal":"abcdef123", "projections":[18.5,None,0.0]}}
            for i in range(50)]}
        with tempfile.TemporaryDirectory() as folder:
            compact=Path(folder)/"compact.json"
            pretty=Path(folder)/"pretty.json"
            publish.write(pretty,fixture)
            publish.write(compact,fixture,compact=True)
            self.assertEqual(publish.read(compact),publish.read(pretty))
            self.assertEqual(publish.read(compact),fixture)
            self.assertLess(compact.stat().st_size,pretty.stat().st_size)
            self.assertFalse(compact.with_suffix(".tmp").exists())

    def setUp(self):
        self.fixture = partner_fixtures.Partner()
        self.fixture.setUp()
        self.m = self.fixture.model
        self.now = self.fixture.now
        self.m.injuries.update(report_issued_at=(self.now-dt.timedelta(minutes=45)).isoformat(),
            players=[dict(player_id="999999", team="NOP", game_date="2026-12-13", status="Available")])
        self.a = self.fixture.row["attributes"]
        self.a.update(odds_type="goblin", allowed_wager_types="over", line_score=9.5)

    def board(self):
        quotes, coverage = partner.collect(self.fixture.games, lambda page: self.fixture.body, lambda: self.now)
        return dict(quotes=quotes, partner_coverage=coverage)

    def build(self, previous=None, now=None, board=None, finals=None):
        return publish.build(board if board is not None else self.board(), self.m.schedule, [self.m.report],
            self.m.injuries, finals or [], [dict(date="2026-12-13", away="NOP", home="SAC", game_id="0022600413")],
            previous, now=now or self.now)

    def final(self, actual=10, **changes):
        return dict(player="Zion Williamson", team="NOP", opponent="SAC", date="2026-12-13", PTS=actual,
            REB=2, AST=3, PRA=actual+5, MIN=25, source="NBA_CDN_FINAL", final_confirmed=True,
            source_game_id="0022600413", nba_person_id="1629627", **changes)

    def test_explicit_more_and_less_are_separate_from_standard(self):
        for allowed, side, line in (("over", "More", 9.5), ("under", "Less", 10.5)):
            with self.subTest(side=side):
                self.a.update(allowed_wager_types=allowed, line_score=line)
                board = self.board()
                self.assertEqual(board["quotes"], [])
                row, = board["partner_coverage"]["goblin_scope_receipt"]["candidates"]
                self.assertEqual((row["side"], row["tier"], row["line"]), (side, "goblin", line))
                self.assertTrue(scope.valid_quote(row, self.now))
                self.assertEqual(board["partner_coverage"]["raw_scope_receipt"]["nonstandard_rows"], 1)

    def test_ambiguous_two_sided_and_no_designation_are_never_inferred(self):
        for values, reason in ((dict(allowed_wager_types="under_or_over"), "ambiguous_goblin_side"),
                              (dict(odds_type="standard"), "no_explicit_goblin_side")):
            with patch.dict(self.a, values):
                receipt = self.board()["partner_coverage"]["goblin_scope_receipt"]
                self.assertEqual(receipt["candidates"], [])
                self.assertEqual(receipt["rejected"][reason], 1)

    def test_per_side_tiers_never_transfer_to_opposite_side(self):
        self.a.update(allowed_wager_types="under_or_over", selections=[
            dict(side="more", tier="demon", available=True), dict(side="less", tier="goblin", available=True)])
        rows = self.board()["partner_coverage"]["goblin_scope_receipt"]["candidates"]
        self.assertEqual([r["side"] for r in rows], ["Less"])
        self.a["selections"][1]["available"] = False
        self.assertEqual(self.board()["partner_coverage"]["goblin_scope_receipt"]["candidates"], [])

    def test_side_labelled_goblin_cannot_leak_into_standard_contract(self):
        self.a.update(odds_type="standard", allowed_wager_types="under_or_over", selections=[
            dict(side="more", tier="demon", available=True), dict(side="less", tier="goblin", available=True)])
        board = self.board()
        self.assertEqual(board["quotes"], [])
        self.assertEqual(board["partner_coverage"]["goblin_scope_receipt"]["candidates"][0]["side"], "Less")
        self.assertIsNone(board["partner_coverage"]["raw_scope_receipt"]["standard_rows"][0]["quote"])

    def test_conflicting_metadata_and_invalid_offers_fail_closed(self):
        cases = [dict(selections=[dict(side="more", tier="demon", available=True)]),
            dict(is_live=True), dict(is_promo=True), dict(status="closed"), dict(stat_type="Fantasy Score"),
            dict(start_time=self.now.isoformat()), dict(updated_at=(self.now+dt.timedelta(minutes=1)).isoformat()),
            dict(line_score=float("nan")), dict(description="POR")]
        for values in cases:
            with self.subTest(values=values), patch.dict(self.a, values):
                self.assertEqual(self.board()["partner_coverage"]["goblin_scope_receipt"]["candidates"], [])

    def test_same_partner_call_preserves_standard_quote_and_receipt(self):
        self.a.update(odds_type="standard", allowed_wager_types="under_or_over")
        calls = []
        rows, coverage = partner.collect(self.fixture.games,
            lambda page: (calls.append(page) or self.fixture.body), lambda: self.now)
        self.assertEqual(calls, [1])
        self.assertEqual(len(rows), 1)
        self.assertEqual(len(coverage["raw_scope_receipt"]["standard_rows"]), 1)
        self.assertEqual(coverage["goblin_scope_receipt"]["candidates"], [])

    def test_incomplete_or_duplicate_pagination_cannot_publish_partial_goblins(self):
        second = copy.deepcopy(self.fixture.body)
        self.fixture.body["meta"]["total_pages"] = 2
        second["meta"] = dict(current_page=2, total_pages=2)
        with self.assertRaises(ValueError):
            partner.collect(self.fixture.games, lambda p: self.fixture.body if p == 1 else second, lambda: self.now)

    def test_probability_is_recomputed_at_exact_goblin_line_and_side(self):
        for allowed, side, line in (("over", "More", 9.5), ("under", "Less", 10.5)):
            self.a.update(allowed_wager_types=allowed, line_score=line)
            result, ledger = self.build()
            row, = result["candidates"]
            self.assertEqual(row["status"], "eligible")
            self.assertEqual(row["probability"]["value"], .75)
            self.assertEqual((row["probability"]["line"], row["probability"]["side"]), (line, side))
            self.assertIs(row["probability"]["calibrated"], False)
            self.assertIs(row["probability"]["conditional_on_playing"], True)
            self.assertEqual(len(ledger["predictions"]), 1)
            self.assertEqual(result["results"]["pending"], 1)
            self.assertIsNone(result["results"]["win_rate"])

    def test_model_must_favor_actual_goblin_side(self):
        self.a["line_score"] = 10.5
        result, ledger = self.build()
        self.assertEqual(result["candidates"][0]["reason"], "MODEL_DOES_NOT_FAVOR_GOBLIN_SIDE")
        self.assertEqual(ledger["predictions"], [])

    def test_missing_reference_keeps_source_receipt_without_fabricated_probability(self):
        self.m.report["error_references"] = {}
        result, ledger = self.build()
        self.assertIsNone(result["candidates"][0]["probability"])
        self.assertEqual(ledger["observations"], [])
        self.assertEqual(result["candidates"][0]["source_proof"]["odds_type"], "goblin")
        self.assertEqual(ledger["predictions"], [])

    def test_forecast_identity_and_clocks_must_match_before_quote(self):
        for values in (dict(team="SAC"), dict(player="Zion"), dict(stat="AST"),
                       dict(start="2026-12-15T02:00:00Z"), dict(captured_at=(self.now+dt.timedelta(minutes=1)).isoformat())):
            with self.subTest(values=values), patch.dict(self.m.prediction, values):
                result, ledger = self.build()
                self.assertEqual(result["candidates"][0]["status"], "withheld")
                self.assertEqual(ledger["predictions"], [])

    def test_uncertain_out_and_unavailable_injury_reports_withhold(self):
        for status in ("OUT", "QUESTIONABLE", "DOUBTFUL"):
            self.m.injuries["players"] = [dict(player_id="1629627", team="NOP", game_date="2026-12-13", status=status)]
            result, ledger = self.build()
            self.assertEqual(result["candidates"][0]["reason"], "PLAYER_AVAILABILITY_"+status)
            self.assertEqual(ledger["predictions"], [])
        self.m.injuries.clear()
        self.assertEqual(self.build()[0]["candidates"][0]["reason"], "PLAYER_AVAILABILITY_UNAVAILABLE")

    def test_empty_missing_team_day_and_stale_report_cannot_freeze(self):
        cases = [dict(players=[]),
            dict(players=[dict(player_id="999999", team="SAC", game_date="2026-12-13", status="Available")]),
            dict(players=[dict(player_id="999999", team="NOP", game_date="2026-12-14", status="Available")]),
            dict(report_issued_at=(self.now-dt.timedelta(hours=7)).isoformat()),
            dict(report_issued_at=(self.now-dt.timedelta(minutes=90, seconds=1)).isoformat()),
            dict(report_issued_at=(self.now+dt.timedelta(seconds=1)).isoformat())]
        for values in cases:
            with self.subTest(values=values), patch.dict(self.m.injuries, values):
                result, ledger = self.build()
                self.assertEqual(result["candidates"][0]["status"], "withheld")
                self.assertEqual(ledger["predictions"], [])
                self.assertEqual(ledger["observations"], [])

    def test_explicit_team_day_and_90_minute_boundary_match_ui_gate(self):
        self.m.injuries["report_issued_at"] = (self.now-dt.timedelta(minutes=90)).isoformat()
        result, _ = self.build()
        self.assertEqual(result["candidates"][0]["status"], "eligible")
        self.assertEqual(result["candidates"][0]["availability"]["status"], "not_listed")
        self.assertIs(result["candidates"][0]["availability"]["team_day_coverage_verified"], True)
        self.m.injuries["players"] = [dict(player_id="1629627", team="NOP", game_date="2026-12-13", status=status)
                                      for status in (" available ", "Probable")]
        result, _ = self.build()
        self.assertEqual(result["candidates"][0]["status"], "eligible")
        self.assertEqual(result["candidates"][0]["availability"]["status"], "PROBABLE")

    def test_reused_forecast_requires_fresh_team_day_clearance(self):
        _, original = self.build()
        self.now += dt.timedelta(minutes=1)
        for values in (dict(players=[]), dict(report_issued_at=(self.now-dt.timedelta(hours=7)).isoformat()),
                dict(players=[dict(player_id="999999", team="SAC", game_date="2026-12-13", status="Available")])):
            with self.subTest(values=values), patch.dict(self.m.injuries, values):
                result, ledger = self.build(previous=original)
                self.assertEqual(result["candidates"][0]["status"], "withheld")
                self.assertEqual(ledger["predictions"], original["predictions"])
        with patch.object(publish, "current_availability", wraps=publish.current_availability) as gate:
            result, _ = self.build(previous=original)
            self.assertEqual(result["candidates"][0]["status"], "eligible")
            self.assertEqual(gate.call_count, 1)

    def test_repeat_capture_preserves_original_forecast_and_single_prediction(self):
        result, original = self.build()
        frozen = copy.deepcopy(original["predictions"])
        self.now += dt.timedelta(minutes=1)
        result, ledger = self.build(previous=original)
        self.assertEqual(ledger["predictions"], frozen)
        self.assertEqual(ledger["observations"], original["observations"])
        self.assertEqual(ledger["display_versions"], original["display_versions"])
        self.assertNotEqual(result["candidates"][0]["observed_at"], frozen[0]["candidate"]["observed_at"])
        self.assertEqual(result["candidates"][0]["probability"]["value"], .75)
        self.assertEqual(result["candidates"][0]["projection"], 10)
        self.assertEqual(len(ledger["outcome_history"]), 1)

    def test_new_fresh_model_can_display_after_first_evaluation_model_expires(self):
        tip = self.now+dt.timedelta(hours=20)
        self.m.game["start"] = tip.isoformat()
        self.m.prediction["start"] = tip.isoformat()
        self.fixture.body["included"][2]["attributes"]["start_time"] = tip.isoformat()
        self.a["start_time"] = tip.isoformat()
        self.fixture.games = partner.fixtures(self.m.schedule, self.now)
        self.m.injuries["players"][0]["game_date"] = "2026-12-14"
        first, original = self.build()
        first_candidate, = first["candidates"]
        self.assertEqual(first_candidate["status"], "eligible")
        frozen = copy.deepcopy(original["predictions"])

        self.now += dt.timedelta(hours=18)
        self.m.schedule["generated_at"] = self.now.isoformat()
        self.m.injuries["report_issued_at"] = (self.now-dt.timedelta(minutes=30)).isoformat()
        self.a["updated_at"] = (self.now-dt.timedelta(minutes=1)).isoformat()
        stale, unchanged = self.build(previous=original)
        self.assertEqual(stale["candidates"][0]["status"], "withheld")
        self.assertEqual(unchanged["observations"], original["observations"])
        self.assertEqual(unchanged["display_versions"], original["display_versions"])

        stamp = (self.now-dt.timedelta(minutes=5)).isoformat()
        self.m.prediction.update(projection=12, captured_at=stamp, model_reference="e"*64)
        self.m.reference.update(model_reference="e"*64, generated_at=stamp)
        rid = scope.digest({k: v for k, v in self.m.reference.items() if k not in {"generated_at", "reference_id"}})
        self.m.reference["reference_id"] = rid
        self.m.prediction["error_reference_id"] = rid
        self.m.report["error_references"] = {rid: self.m.reference}
        fresh, ledger = self.build(previous=unchanged)
        candidate, = fresh["candidates"]
        self.assertEqual(candidate["id"], first_candidate["id"])
        self.assertEqual(candidate["status"], "eligible")
        self.assertEqual(candidate["projection"], 12)
        self.assertEqual(candidate["probability"]["value"], 1)
        self.assertNotEqual(candidate["display_version_id"], first_candidate["display_version_id"])
        self.assertEqual(ledger["predictions"], frozen)
        self.assertEqual((len(ledger["observations"]), len(ledger["display_versions"])), (2, 2))
        self.assertEqual((fresh["results"]["records"], fresh["results"]["pending"]), (1, 1))
        version = next(r for r in ledger["display_versions"] if r["id"] == candidate["display_version_id"])
        self.assertEqual(version["evaluation_sample_id"], frozen[0]["id"])
        self.assertEqual(version["observation_id"], candidate["forecast_observation_id"])
        self.assertEqual(version["candidate"]["forecast_captured_at"], stamp)
        self.assertEqual(version["model_evidence"]["projection"], 12)

        self.now += dt.timedelta(minutes=12)
        repeated, again = self.build(previous=ledger)
        self.assertEqual(repeated["candidates"][0]["status"], "eligible")
        self.assertEqual(repeated["candidates"][0]["observed_at"], self.now.isoformat())
        for field in ("observations", "predictions", "display_versions", "settlements", "outcome_history"):
            self.assertEqual(again[field], ledger[field], field)
        last_board = self.board()
        self.now = tip+dt.timedelta(minutes=1)
        self.m.prediction["captured_at"] = self.now.isoformat()
        finished, after_tip = self.build(previous=again, board=last_board)
        self.assertEqual(finished["candidates"], [])
        for field in ("observations", "predictions", "display_versions"):
            self.assertEqual(after_tip[field], again[field], field)
        final = self.final(10)
        final.update(source="ESPN_FINAL", source_game_id=self.m.game["id"], date="2026-12-14")
        settled, _ = self.build(previous=after_tip, board=last_board, finals=[final])
        self.assertEqual((settled["results"]["records"], settled["results"]["wins"]), (1, 1))
        self.assertEqual(settled["results"]["outcomes"][0]["probability"], .75)
        self.assertEqual(settled["results"]["selected_brier"], .0625)

    def test_same_forecast_clock_cannot_change_an_immutable_display_version(self):
        _, original = self.build()
        self.now += dt.timedelta(minutes=1)
        self.m.prediction["projection"] = 12
        report, ledger = self.build(previous=original)
        self.assertEqual(report["candidates"][0]["reason"], "CONFLICTING_DISPLAY_FORECAST_VERSION")
        for field in ("observations", "predictions", "display_versions"):
            self.assertEqual(ledger[field], original[field])

    def test_model_only_refresh_carries_exact_immutable_prequote_receipt(self):
        board = self.board()
        before, original = self.build(board=board)
        self.now += dt.timedelta(minutes=5)
        self.m.report["generated_at"] = self.now.isoformat()
        self.m.prediction["captured_at"] = self.now.isoformat()
        result, ledger = self.build(previous=original, board=board)
        self.assertEqual(result["candidates"], before["candidates"])
        self.assertEqual(ledger, original)
        self.m.injuries["players"] = [dict(player_id="1629627", team="NOP",
                                           game_date="2026-12-13", status="OUT")]
        result, ledger = self.build(previous=original, board=board)
        self.assertEqual(result["candidates"][0]["reason"], "PLAYER_AVAILABILITY_OUT")
        self.assertEqual(ledger, original)

    def test_refresh_never_carries_a_changed_offer_or_expired_source(self):
        board = self.board()
        _, original = self.build(board=board)
        self.now += dt.timedelta(minutes=5)
        self.m.report["generated_at"] = self.now.isoformat()
        self.m.prediction["captured_at"] = self.now.isoformat()
        updated = copy.deepcopy(board)
        q = updated["partner_coverage"]["goblin_scope_receipt"]["candidates"][0]
        q["provider_updated_at"] = q["captured_at"]
        result, ledger = self.build(previous=original, board=updated)
        self.assertEqual(result["candidates"][0]["status"], "eligible")
        self.assertEqual(ledger, original)
        q["provider_updated_at"] = (publish.model.when(board["partner_coverage"]["goblin_scope_receipt"]["candidates"][0]["provider_updated_at"])-dt.timedelta(seconds=1)).isoformat()
        backwards, _ = self.build(previous=original, board=updated)
        self.assertEqual(backwards["candidates"][0]["reason"], "NO_EXACT_PREQUOTE_FORECAST")
        q["provider_updated_at"] = q["captured_at"]
        q["player"] = "Different player name"
        result, ledger = self.build(previous=original, board=updated)
        self.assertEqual(result["candidates"][0]["reason"], "NO_EXACT_PREQUOTE_FORECAST")
        self.assertEqual(ledger, original)
        result, _ = self.build(previous=original, board=board, now=self.now+dt.timedelta(minutes=31))
        self.assertFalse(any(c["status"] == "eligible" for c in result["candidates"]))

    def test_conflicting_probability_after_refresh_keeps_saved_distribution(self):
        board = self.board()
        before, original = self.build(board=board)
        self.now += dt.timedelta(minutes=5)
        self.m.report["generated_at"] = self.now.isoformat()
        saved = original["display_versions"][0]["model_evidence"]["probability"]
        drifted = {**saved, "more": .7, "less": .3, "reference_sha256": "e"*64}
        with patch.object(publish.model, "probability", return_value=drifted):
            result, ledger = self.build(previous=original, board=board)
        self.assertEqual(result["candidates"], before["candidates"])
        self.assertEqual(ledger, original)

    def test_old_ledger_upgrades_without_rewriting_sample_or_backfilling_displays(self):
        _, original = self.build()
        legacy = copy.deepcopy(original)
        del legacy["display_versions"]
        for row in legacy["predictions"]:
            for key in ("display_version_id", "evaluation_sample_id", "forecast_observation_id"):
                row["candidate"].pop(key)
            row["sha256"] = publish.record_digest(row)
        self.now += dt.timedelta(minutes=1)
        report, migrated = self.build(previous=legacy)
        self.assertEqual(migrated["predictions"], legacy["predictions"])
        self.assertEqual(len(migrated["display_versions"]), 1)
        self.assertEqual(report["results"]["records"], 1)
        _, after_tip = self.build(previous=legacy, now=self.now+dt.timedelta(hours=4))
        self.assertEqual(after_tip["display_versions"], [])
        self.assertEqual(after_tip["observations"], legacy["observations"])
        self.assertEqual(after_tip["predictions"], legacy["predictions"])

    def test_display_version_tampering_is_rejected(self):
        _, original = self.build()
        missing = copy.deepcopy(original)
        del missing["display_versions"]
        with self.assertRaisesRegex(ValueError, "Missing original"):
            self.build(previous=missing)
        original["display_versions"][0]["model_evidence"]["projection"] = 12
        with self.assertRaisesRegex(ValueError, "display version"):
            self.build(previous=original)

    def test_withdrawn_source_disappears_without_losing_frozen_results(self):
        _, original = self.build()
        board = self.board()
        board["partner_coverage"]["goblin_scope_receipt"]["candidates"] = []
        result, ledger = self.build(previous=original, board=board)
        self.assertEqual(result["candidates"], [])
        self.assertEqual(len(ledger["predictions"]), 1)
        self.assertEqual(result["coverage"]["NBA"]["status"], "no_verified_goblin_sides")

    def test_expired_or_started_quotes_create_no_predictions(self):
        board = self.board()
        for now in (self.now+dt.timedelta(minutes=31), self.now+dt.timedelta(hours=4)):
            result, ledger = self.build(now=now, board=board)
            self.assertFalse(any(c["status"] == "eligible" for c in result["candidates"]))
            self.assertEqual(ledger["predictions"], [])

    def test_stale_source_before_game_is_explicitly_withheld(self):
        self.m.game["start"] = "2026-12-14T04:00:00Z"
        self.m.prediction["start"] = self.m.game["start"]
        self.fixture.body["included"][2]["attributes"]["start_time"] = self.m.game["start"]
        self.a["start_time"] = self.m.game["start"]
        self.fixture.games = partner.fixtures(self.m.schedule, self.now)
        board = self.board()
        result, ledger = self.build(now=self.now+dt.timedelta(minutes=31), board=board)
        self.assertEqual(result["candidates"][0]["reason"], "STALE_PROVIDER_OBSERVATION")
        self.assertEqual(ledger["predictions"], [])

    def test_wins_losses_and_pushes_have_separate_denominators(self):
        self.a["line_score"] = 9
        _, original = self.build()
        later = self.now+dt.timedelta(hours=4)
        for actual, status in ((10, "win"), (8, "loss"), (9, "push")):
            result, ledger = self.build(previous=original, now=later, finals=[self.final(actual)])
            self.assertEqual(result["results"]["outcomes"][0]["status"], status)
            self.assertEqual(result["results"]["decided_predictions"], int(status != "push"))
            self.assertEqual(result["results"]["scored_predictions"], 1)
            self.assertEqual(result["results"]["multiclass_scored_predictions"], 1)
            self.assertEqual(ledger["predictions"], original["predictions"])
            self.assertEqual(result["candidates"], [])

    def test_push_mass_is_scored_without_entering_hit_denominator(self):
        self.a["line_score"] = 9
        _, original = self.build()
        frozen = original["predictions"][0]["model_evidence"]["probability"]
        self.assertEqual((frozen["more"], frozen["less"], frozen["push"]), (.75, 0, .25))
        later = self.now+dt.timedelta(hours=4)
        pushed, _ = self.build(previous=original, now=later, finals=[self.final(9)])
        win, _ = self.build(previous=original, now=later, finals=[self.final(10)])
        push_row, = pushed["results"]["outcomes"]
        self.assertEqual(push_row["selected_brier"], .5625)
        self.assertEqual(push_row["brier_multiclass"], 1.125)
        self.assertIsNone(pushed["results"]["win_rate"])
        totals = publish.summary([push_row, win["results"]["outcomes"][0]])
        self.assertEqual(totals["selected_brier"], .3125)
        self.assertEqual(totals["brier"], totals["selected_brier"])
        self.assertEqual(totals["brier_multiclass"], .625)
        self.assertEqual((totals["decided_predictions"], totals["scored_predictions"],
                          totals["multiclass_scored_predictions"]), (1, 2, 2))
        self.assertEqual(totals["win_rate"], 1)

    def test_verified_dnp_void_and_wrong_fixture_pending(self):
        _, original = self.build()
        later = self.now+dt.timedelta(hours=4)
        row = self.final(dnp_final_verified=True, dnp_reason="Did not play - injury")
        result, _ = self.build(previous=original, now=later, finals=[row])
        self.assertEqual(result["results"]["voids"], 1)
        self.assertEqual(result["results"]["scored_predictions"], 0)
        self.assertEqual(result["results"]["multiclass_scored_predictions"], 0)
        row = self.final()
        row["source_game_id"] = "0022600414"
        result, _ = self.build(previous=original, now=later, finals=[row])
        self.assertEqual(result["results"]["pending"], 1)
        self.assertEqual(result["results"]["wins"], 0)

    def test_less_goblin_grades_the_explicit_less_side(self):
        self.a.update(allowed_wager_types="under", line_score=10.5)
        _, original = self.build()
        result, _ = self.build(previous=original, now=self.now+dt.timedelta(hours=4), finals=[self.final(10)])
        self.assertEqual(result["results"]["wins"], 1)
        self.assertEqual(result["results"]["outcomes"][0]["side"], "Less")

    def test_same_player_fixture_standard_line_is_context_only(self):
        standard = copy.deepcopy(self.fixture.row)
        standard["id"] = "1003"
        standard["attributes"].update(odds_type="standard", allowed_wager_types="under_or_over", line_score=10.5)
        self.fixture.body["data"].append(standard)
        result, _ = self.build()
        self.assertEqual(result["candidates"][0]["standard_line"], 10.5)
        self.assertEqual(result["candidates"][0]["probability"]["value"], .75)
        self.assertIsNone(result["candidates"][0]["payout"])

    def test_conflicting_final_retracts_win_and_preserves_audit_history(self):
        _, original = self.build()
        later = self.now+dt.timedelta(hours=4)
        _, graded = self.build(previous=original, now=later, finals=[self.final(10)])
        result, conflicted = self.build(previous=graded, now=later+dt.timedelta(minutes=1),
            finals=[self.final(10), self.final(8)])
        self.assertEqual(result["results"]["wins"], 0)
        self.assertEqual(result["results"]["conflicting"], 1)
        self.assertEqual([r["status"] for r in conflicted["outcome_history"]], ["pending", "win", "conflicting"])
        self.assertEqual(conflicted["predictions"], original["predictions"])

    def test_duplicate_offer_cannot_inflate_predictions(self):
        second = copy.deepcopy(self.fixture.row)
        second["id"] = "1003"
        self.fixture.body["data"].append(second)
        result, ledger = self.build()
        self.assertTrue(all(c["reason"] == "DUPLICATE_OR_CONFLICTING_GOBLIN_OFFERS" for c in result["candidates"]))
        self.assertEqual(ledger["predictions"], [])

    def test_modified_ledger_is_rejected_and_inputs_are_unchanged(self):
        board = self.board()
        before = copy.deepcopy(board)
        _, ledger = self.build(board=board)
        self.assertEqual(board, before)
        ledger["predictions"][0]["candidate"]["projection"] = 100
        with self.assertRaisesRegex(ValueError, "frozen Goblin"):
            self.build(previous=ledger)

    def test_offline_publish_empty_receipt_has_honest_coverage(self):
        with tempfile.TemporaryDirectory() as directory, patch("urllib.request.urlopen", side_effect=AssertionError("network")):
            root = Path(directory)
            publish.write(root/publish.LEDGER, publish.empty_ledger(), compact=True)
            seed = (root/publish.LEDGER).read_bytes()
            result = publish.publish(root, self.now)
            self.assertEqual(result["coverage"]["NBA"]["status"], "awaiting_existing_capture")
            self.assertEqual(result["coverage"]["NFL"]["status"], "no_verified_goblin_source")
            self.assertEqual(result["coverage"]["additional_provider_requests"], 0)
            self.assertTrue((root/publish.REPORT).exists())
            self.assertEqual(publish.read(root/publish.BROWSER_REPORT), publish.browser_report(result))
            view = publish.browser_report(result)
            self.assertEqual(view["generated_at"], result["generated_at"])
            self.assertEqual(view["coverage"], result["coverage"])
            self.assertEqual(view["candidates"], result["candidates"])
            self.assertNotIn("results", view)
            self.assertNotIn("days", view["hit_rate_selection"]["daily_ranks"])
            self.assertEqual(view["hit_rate_selection"]["model_council"]["prediction_view"], result["hit_rate_selection"]["model_council"]["prediction_view"])
            self.assertEqual(view["hit_rate_selection"]["current"], result["hit_rate_selection"]["current"])
            self.assertEqual((root/publish.LEDGER).read_bytes(), seed)
            self.assertEqual(publish.goblin_ledger_storage.load(root), publish.empty_ledger())


if __name__ == "__main__":
    unittest.main()
