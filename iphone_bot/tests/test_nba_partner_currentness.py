"""Current endpoint observations cannot erase or renew saved source evidence."""
from copy import deepcopy
from unittest import TestCase

from iphone_bot import nba_partner_board as partner
from iphone_bot import nba_partner_scope as scope
from iphone_bot import nba_market_projection_join as join
from iphone_bot import nba_prospective_comparisons as comparisons
from iphone_bot import nba_standard_quote_archive as archive
from iphone_bot.current_standard_source_health import check
from iphone_bot.production_readiness import check as readiness
from iphone_bot.tests import test_nba_partner_board as partner_tests
from iphone_bot.tests.test_production_readiness import fixtures as readiness_fixtures


class ReturnedScopeCurrentness(TestCase):
    def setUp(self):
        p = self.provider = partner_tests.Partner()
        p.setUp()
        m = self.model = p.model
        original, = p.capture()
        self.original, = join.attach_rows([original], m.schedule, [m.report], m.injuries, p.now)
        self.now = p.now+5*partner.MIN
        p.row["id"] = "1003"
        p.row["attributes"].update(stat_type="Assists", line_score=4.5)
        p.body["meta"]["total_count"] = 1
        fresh, receipt = partner.collect(p.games, lambda page:p.body, lambda:self.now)
        m.report["predictions"].append({**m.prediction, "stat":"AST", "projection":3})
        self.fresh, = join.attach_rows(fresh, m.schedule, [m.report], m.injuries, self.now)
        receipt["last_success"] = receipt["checked_at"]
        self.board = {"schema":1, "source":"nba_standard_board", "quotes":[self.original,self.fresh],
            "generated_at":self.now.isoformat(), "attempts":[], "partner_coverage":receipt,
            "handoff_observation":{"mode":"github-shared-nba-v1", "last_observed_at":self.now.isoformat()},
            "credit_upper_bounds":{"monthly_cap":450, "daily_cap":12}}
        self.coverage = {"schema":"AUTOMATIC_STANDARD_LINE_COVERAGE_V1", "generated_at":self.now.isoformat(),
            "input_errors":[], "games":[{"sport":"NBA", "game_id":m.game["id"], "start":m.game["start"],
                "away":m.game["away"], "home":m.game["home"], "originally_saved_pretip_quotes":2}]}
        self.sources = archive.freeze([self.original], "2026-12-13", p.now)
        self.sources = archive.freeze([self.fresh], "2026-12-13", self.now, self.sources)
        self.inputs = {"nba/standard-quotes/2026-12-13.json":self.sources}

    def evaluate(self, board=None):
        return check(board or self.board, self.model.schedule, self.coverage, self.now, inputs=self.inputs)

    def test_saved_offer_is_preserved_but_not_counted_as_current(self):
        before = deepcopy(self.board)
        result = self.evaluate()
        self.assertEqual(result["source_quotes"], 1)
        self.assertEqual(result["frozen_research_comparisons"], 1)
        self.assertEqual(result["retained_saved_only_quotes"], 1)
        self.assertEqual(result["unresolved_quotes"], 0)
        self.assertEqual(result["games"][0]["saved_only_quote_ids"], [archive.identity(self.original)])
        self.assertEqual(result["currentness_evidence"]["status"], "VERIFIED_RETURNED_SCOPE")
        self.assertFalse(result["provider_board_complete"])
        self.assertEqual(self.board, before)
        self.assertEqual(len(archive.validate_archive(self.sources, "2026-12-13")), 2)

    def test_boolean_or_partial_stale_future_receipts_cannot_hide_a_quote(self):
        def damage(mode, b):
            p = b["partner_coverage"]
            raw = p["raw_scope_receipt"]
            if mode == "missing":p.pop("raw_scope_receipt")
            elif mode == "partial":raw["declared_total_count"] += 1
            elif mode == "page":raw["declared_pages"] = 2
            elif mode == "status":p["status"] = "unavailable"
            elif mode == "boolean_count":p["raw"] = True
            elif mode == "clock":p["checked_at"] = (self.now-partner.MIN).isoformat()
            elif mode == "stale":raw["checked_at"] = (self.now-91*partner.MIN).isoformat()
            elif mode == "future":raw["checked_at"] = (self.now+partner.MIN).isoformat()
            elif mode == "unclassified":
                raw["returned_rows"] += 1;raw["declared_total_count"] += 1
                raw["page_counts"][0] += 1;raw["unclassified_rows"] += 1;p["raw"] += 1
            elif mode == "parse_error":
                raw["standard_rows"][0].update(quote=None, reason="malformed")
                p["accepted"] = 0
            p["games"] = {self.model.game["id"]:{"saved_only_ids":[self.original["provider_projection_id"]]}}
        for mode in ("missing","partial","page","status","boolean_count","clock","stale","future","unclassified","parse_error"):
            with self.subTest(mode=mode):
                bad = deepcopy(self.board)
                damage(mode, bad)
                result = self.evaluate(bad)
                self.assertEqual(result["currentness_evidence"]["status"], "UNVERIFIED")
                self.assertEqual(result["source_quotes"], 2)
                self.assertEqual(result["retained_saved_only_quotes"], 0)

    def test_newer_saved_observation_is_not_removed_by_an_older_response(self):
        evidence = scope.returned_standard_evidence(self.board, self.now)
        newer = dict(self.original, captured_at=(self.now+partner.MIN).isoformat())
        self.assertFalse(scope.retained_only(newer, evidence))
        self.assertFalse(scope.retained_only(dict(self.original, source="the_odds_api"), evidence))

    def test_exact_provider_player_fixture_and_line_are_required(self):
        evidence = scope.returned_standard_evidence(self.board, self.now)
        self.assertFalse(scope.retained_only(self.fresh, evidence))
        for change in ({"provider_player_id":"1234"}, {"canonical_game_id":"401910104"},
                       {"line":5.5}, {"provider_team":"SAC"}, {"player":"Another Player"}):
            self.assertTrue(scope.retained_only({**self.fresh, **change}, evidence))

    def test_ambiguous_two_price_response_cannot_remove_saved_quotes(self):
        bad = deepcopy(self.board)
        p = bad["partner_coverage"]
        raw = p["raw_scope_receipt"]
        other = deepcopy(raw["standard_rows"][0])
        other["provider_projection_id"] = "1004"
        other["quote"].update(provider_projection_id="1004", line=6.5)
        raw["standard_rows"].append(other)
        raw.update(returned_rows=2, declared_total_count=2, page_counts=[2])
        p.update(raw=2, accepted=2)
        self.assertIsNone(scope.returned_standard_evidence(bad, self.now))
        self.assertEqual(self.evaluate(bad)["source_quotes"], 2)

    def test_missing_total_count_requires_actual_complete_page_receipts(self):
        p = self.provider
        p.body["meta"].pop("total_count")
        _, receipt = partner.collect(p.games, lambda page:p.body, lambda:self.now)
        receipt["last_success"] = receipt["checked_at"]
        board = {**self.board, "partner_coverage":receipt}
        self.assertFalse(scope.audit_board(board, self.now)["declared_count_verified"])
        self.assertFalse(scope.audit_board(board, self.now)["returned_scope_complete"])
        evidence = scope.returned_standard_evidence(board, self.now)
        self.assertEqual(evidence["basis"], "OBSERVED_PAGE_SEQUENCE")
        self.assertEqual(self.evaluate(board)["retained_saved_only_quotes"], 1)
        receipt["raw_scope_receipt"].pop("page_observations")
        self.assertIsNone(scope.returned_standard_evidence(board, self.now))
        self.assertEqual(self.evaluate(board)["retained_saved_only_quotes"], 0)

    def test_mutable_player_labels_cannot_disguise_duplicate_provider_identity(self):
        for declared in (True, False):
            for change in ({"player":"Another Player"}, {"provider_team":"DEN"},
                           {"provider_opponent":"UTA"}):
                with self.subTest(declared_total=declared, change=change):
                    bad = deepcopy(self.board)
                    p = bad["partner_coverage"]
                    raw = p["raw_scope_receipt"]
                    other = deepcopy(raw["standard_rows"][0])
                    other["provider_projection_id"] = "1004"
                    other["quote"].update(provider_projection_id="1004", line=6.5, **change)
                    raw["standard_rows"].append(other)
                    count = 2 if declared else None
                    raw.update(returned_rows=2, declared_total_count=count, page_counts=[2])
                    raw["page_observations"][0].update(declared_total_count=count,
                        returned_projection_ids=[r["provider_projection_id"] for r in raw["standard_rows"]])
                    p.update(raw=2, accepted=2)
                    # All source/header evidence is valid; only the conflicting
                    # stable player identity should invalidate currentness.
                    self.assertTrue(scope.observed_pages_accounted(raw))
                    self.assertTrue(scope.valid_scope_quote(other["quote"], self.now))
                    self.assertIsNone(scope.returned_standard_evidence(bad, self.now))
                    self.assertEqual(self.evaluate(bad)["retained_saved_only_quotes"], 0)
                    self.assertEqual(self.evaluate(bad)["source_quotes"], 2)

    def test_page_receipts_are_bound_to_exact_returned_ids_headers_and_clocks(self):
        p = self.provider
        p.body["meta"].pop("total_count")
        _, receipt = partner.collect(p.games, lambda page:p.body, lambda:self.now)
        receipt["last_success"] = receipt["checked_at"]
        for mutate in (
            lambda r:r["page_observations"][0].update(current_page=True),
            lambda r:r["page_observations"][0].update(total_pages=2),
            lambda r:r["page_observations"][0].update(declared_total_count=1),
            lambda r:r["page_observations"][0].update(returned_projection_ids=[]),
            lambda r:r["page_observations"][0].update(returned_projection_ids=["1004"]),
            lambda r:r["page_observations"][0].update(observed_at=(self.now-partner.MIN).isoformat()),
            lambda r:r["page_observations"][0].update(observed_at=(self.now+partner.MIN).isoformat()),
            lambda r:r["standard_rows"][0]["quote"].update(captured_at=(self.now-partner.MIN).isoformat()),
        ):
            bad = deepcopy(receipt)
            mutate(bad["raw_scope_receipt"])
            board = {**self.board, "partner_coverage":bad}
            self.assertIsNone(scope.returned_standard_evidence(board, self.now))
            self.assertEqual(self.evaluate(board)["retained_saved_only_quotes"], 0)

    def test_readiness_still_replays_the_archives_of_saved_only_comparisons(self):
        m = self.model
        m.schedule.update(generated_at=self.now.isoformat(), dates_eastern=["2026-12-13"])
        m.game.update(date_eastern="2026-12-13", game=m.game["away"]+" @ "+m.game["home"])
        first = comparisons.freeze([self.original], now=self.provider.now)
        frozen = comparisons.freeze([self.fresh], first, now=self.now)
        files = readiness_fixtures()
        files.update(self.inputs)
        files.update({"nba_schedule.json":m.schedule, "nba_odds_github_board.json":self.board,
                      "automatic_line_coverage.json":self.coverage, "comparison_archive":frozen})
        result = readiness(self.now, files)["components"]["current_standard_model_comparisons"]
        self.assertEqual(result["state"], "READY", result)
        self.assertEqual(result["frozen_research_comparisons"], 1)
        self.assertEqual(result["saved_only_verified_comparisons"], 1)
        self.assertFalse(result["calibrated_probability_verified"])
        bad = deepcopy(files)
        old_id = archive.identity(self.original)
        old = next(r for r in bad["nba/standard-quotes/2026-12-13.json"]["records"] if r["quote_id"] == old_id)
        old["quote"]["line"] = 99
        result = readiness(self.now, bad)["components"]["current_standard_model_comparisons"]
        self.assertEqual(result["state"], "BLOCKED")
        self.assertIn("CURRENT_COMPARISON_ARCHIVE_UNVERIFIED", result["reasons"])
