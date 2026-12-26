import copy
import datetime as dt
import json
import math
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from iphone_bot import nba_prospective_comparisons as pc


def quote():
    q = dict(league="NBA", source="the_odds_api", bookmaker="prizepicks", is_standard=True,
        event_id="a"*32, canonical_game_id="401910103", event_start="2026-12-14T02:00:00Z",
        observed_at="2026-12-14T01:30:00Z", captured_at="2026-12-14T01:31:00Z",
        matchup="New Orleans Pelicans @ Sacramento Kings", market_key="player_points",
        player="Zion Williamson", line=10, player_identity_verified=False,
        model_projection=None, hit_estimate=None, grade=None)
    p = dict(method=pc.METHOD, calibrated=False, reference_id="c"*64, model_reference="b"*64,
        sample_size=1000, support="nonnegative_integer", rounding="nearest_integer_half_up",
        reference_sha256="d"*64, reference_generated_at="2026-12-14T00:45:00Z",
        calibration_train_before="2026-12-01", calibration_from="2026-12-01",
        calibration_through="2026-12-10", training_cutoff="2026-12-13",
        counts=dict(more=300, less=500, push=200), more=.3, less=.5, push=.2)
    q["model_attachment"] = dict(schema="NBA_EXACT_LINE_MODEL_COMPARISON_V1", calibrated=False,
        research_only=True, eligible_for_top_picks=False, kind="FROZEN_PRETIP_COMPARISON",
        attached_at="2026-12-14T01:31:00Z", forecast_captured_at="2026-12-14T00:45:00Z",
        quote_captured_at=q["captured_at"], quote_observed_at=q["observed_at"],
        event_id=q["event_id"], canonical_game_id=q["canonical_game_id"], event_start=q["event_start"],
        forecast_start=q["event_start"], matchup=q["matchup"], forecast_game=q["matchup"],
        player=q["player"], forecast_player=q["player"], player_id="1629627", team="NOP",
        away_team="NOP", home_team="SAC", market_key=q["market_key"], stat="PTS", line=q["line"],
        projection=12, model_reference="b"*64, error_reference_id="c"*64,
        identity_method="UNIQUE_EXACT_FULL_NAME_TEAM_FIXTURE_STAT", identity_alias=None,
        availability=dict(status="not_listed", observed_at="2026-12-13T23:45:00Z",
            source="https://ak-static.cms.nba.com/referee/injury/Injury-Report_2026-12-13_06_45PM.pdf"), probability=p)
    return q


def final():
    return dict(player="Zion Williamson", nba_person_id="1629627", team="NOP", opponent="SAC",
        date="2026-12-13", PTS=14, REB=5, AST=3, PRA=22, MIN=24,
        source="NBA_CDN_FINAL", source_game_id="0022600423", final_confirmed=True)


PRETIP = pc.moment("2026-12-14T01:32:00Z")
AFTER = pc.moment("2026-12-14T05:00:00Z")
INDEX = [dict(date="2026-12-13", away="NOP", home="SAC", game_id="0022600423")]


def transfer_evidence():
    return {"status":"OFFICIAL_NBA_ROSTER_DEPARTURES_VERIFIED","roster_departures":[{
        "status":"OFFICIAL_TRADE_VERIFIED","player_id":"1629627","player":"Zion Williamson",
        "departed_team":"NOP","destination_team":"SAC","effective_at":"2026-12-14T01:45:00Z",
        "observed_at":"2026-12-14T04:59:00Z","sources":[
            "https://www.nba.com/pelicans/news/verified-test-trade",
            "https://www.nba.com/kings/news/verified-test-trade",
            "https://www.nba.com/player/1629627/zion-williamson"]}]}


def complete_absence():
    return [{**final(),"player":"Verified Player "+str(i),"nba_person_id":str(100+i),
             "team":team,"opponent":opponent} for i,(team,opponent) in
            enumerate([("NOP","SAC")]*5+[("SAC","NOP")]*5)]


class ProspectiveComparisonsTests(unittest.TestCase):
    def frozen(self, q=None):
        return pc.freeze([q or quote()], now=PRETIP)

    def audit(self, rows=None, archive=None, index=None, now=AFTER, previous=None):
        return pc.audit(archive or self.frozen(), [final()] if rows is None else rows,
                        INDEX if index is None else index, now, previous)

    def test_recent_counts_exact_research_decisions_by_eastern_fixture_day(self):
        report = self.audit()
        recent = pc.recent_results_report(report)
        self.assertEqual(recent, {
            "schema": "NBA_PROSPECTIVE_RESEARCH_DAY_STAT_V1", "research_only": True,
            "generated_at": AFTER.isoformat(),
            "rows": [{"day": "2026-12-13", "stat": "PTS", "result": "win", "count": 1}],
        })
        loss = self.audit([{**final(), "PTS": 8, "PRA": 16}])
        self.assertEqual(pc.recent_results_report(loss)["rows"],
                         [{"day": "2026-12-13", "stat": "PTS", "result": "loss", "count": 1}])
        for rows in ([], [{**final(), "PTS": 10, "PRA": 18}], complete_absence()):
            self.assertEqual(pc.recent_results_report(self.audit(rows))["rows"], [])
        later = {**report, "generated_at": (AFTER+dt.timedelta(hours=1)).isoformat()}
        self.assertIs(pc.recent_results_report(later, recent), recent)
        with self.assertRaises(ValueError):
            pc.recent_results_report({**report, "research_only": False})

    def test_first_durable_capture_preserves_exact_source_and_survives_board_rollover(self):
        q = quote(); original = copy.deepcopy(q)
        archive = self.frozen(q)
        self.assertEqual(q, original)
        self.assertEqual(len(archive["records"]), 1)
        r = archive["records"][0]
        self.assertEqual(r["quote"], original)
        self.assertEqual(r["frozen_at"], PRETIP.isoformat())
        self.assertEqual(r["side"], "MORE")
        self.assertIs(pc.freeze([], archive, AFTER), archive)
        self.assertIs(pc.freeze([q], archive, AFTER), archive)
        self.assertEqual(archive["records"][0]["quote"], original)

    def test_posttip_first_addition_is_rejected_even_if_attachment_claims_pretip(self):
        for now in [pc.moment(quote()["event_start"]), AFTER]:
            self.assertEqual(pc.freeze([quote()], now=now)["records"], [])
        q = quote(); q["model_attachment"]["kind"] = "ARCHIVED_PRETIP_COMPARISON"
        self.assertEqual(self.frozen(q)["records"], [])

    def test_one_original_per_game_player_stat_line_never_replaces_prediction(self):
        q = quote(); archive = self.frozen(q)
        newer = copy.deepcopy(q)
        newer["model_attachment"]["projection"] = 7
        self.assertIs(pc.freeze([newer], archive, PRETIP+dt.timedelta(minutes=1)), archive)
        moved = copy.deepcopy(newer); moved["line"] = 11
        moved["model_attachment"]["line"] = 11
        self.assertEqual(len(pc.freeze([moved], archive, PRETIP)["records"]), 2)
        # Conflicting simultaneous first observations cannot be ordered conveniently.
        self.assertEqual(pc.freeze([q, newer], now=PRETIP)["records"], [])

    def test_invalid_provenance_identity_times_and_mutated_probability_fail_closed(self):
        cases = [("quote", "source", "unverified"), ("quote", "is_standard", False),
            ("quote", "captured_at", "2026-12-14T02:01:00Z"),
            ("quote", "line", True), ("quote", "player", "Zion"),
            ("attachment", "forecast_captured_at", "2026-12-14T01:32:00Z"),
            ("attachment", "attached_at", "2026-12-14T01:33:00Z"),
            ("attachment", "team", "LAC"), ("attachment", "stat", "REB"),
            ("attachment", "availability", "malformed"),
            ("attachment", "projection", float("nan")),
            ("probability", "more", .5), ("probability", "push", .1),
            ("probability", "model_reference", "f"*64),
            ("probability", "reference_generated_at", "2026-12-14T01:00:00Z")]
        for target, field, value in cases:
            with self.subTest(target=target, field=field):
                q = quote()
                container = q if target == "quote" else q["model_attachment"] if target == "attachment" else q["model_attachment"]["probability"]
                container[field] = value
                self.assertEqual(self.frozen(q)["records"], [])

    def test_archive_tampering_and_duplicate_records_raise(self):
        for invalid in ({}, [], {"schema": pc.SCHEMA, "records": [None]}):
            with self.assertRaises(ValueError):
                pc.freeze([], invalid, AFTER)
        archive = self.frozen()
        bad = copy.deepcopy(archive); bad["records"][0]["quote"]["model_attachment"]["projection"] = 19
        with self.assertRaises(ValueError):
            pc.freeze([], bad, AFTER)
        with self.assertRaises(ValueError):
            pc.audit(bad, [], [], AFTER)
        bad = copy.deepcopy(archive); bad["records"].append(copy.deepcopy(bad["records"][0]))
        with self.assertRaises(ValueError):
            pc.validate_archive(bad)

    def test_optional_probability_projection_only_and_pass_policy(self):
        q = quote(); q["model_attachment"]["probability"] = None
        q["model_attachment"]["availability"]["status"] = "QUESTIONABLE"
        for projection, side in [(10.25, "PASS"), (9.75, "PASS"), (10.251, "MORE"), (9.749, "LESS")]:
            with self.subTest(projection=projection):
                q["model_attachment"]["projection"] = projection
                archive = self.frozen(q)
                self.assertEqual(archive["records"][0]["side"], side)
                report = self.audit(archive=archive)
                self.assertEqual(report["summary"]["projection_samples"], 1)
                self.assertEqual(report["summary"]["probability_samples"], 0)

    def test_offline_final_grading_uses_displayed_side_and_explicit_push(self):
        report = self.audit()
        r = report["outcomes"][0]
        self.assertEqual(r["status"], "GRADED_RESEARCH")
        self.assertEqual(r["actual"], 14)
        self.assertEqual(r["projection_error"], -2)
        self.assertEqual(r["direction_result"], "HIT")
        # Projection lean is Over even though residual distribution favors Under.
        self.assertEqual(r["selected_probability"], .3)
        self.assertAlmostEqual(r["selected_brier"], .49)
        self.assertAlmostEqual(r["brier_multiclass"], .78)
        self.assertEqual(report["summary"]["directional_hit_rate_excluding_push"], 1)
        pushed = {**final(), "PTS": 10, "PRA": 18}
        r = self.audit([pushed])["outcomes"][0]
        self.assertEqual(r["outcome"], "push")
        self.assertEqual(r["selected_won"], 0)
        self.assertEqual(r["direction_result"], "PUSH")
        self.assertAlmostEqual(r["selected_brier"], .09)
        self.assertAlmostEqual(r["brier_multiclass"], .98)

    def test_under_probability_excludes_push_and_pass_has_no_selected_sample(self):
        q = quote(); q["model_attachment"]["projection"] = 8
        r = self.audit(archive=self.frozen(q))["outcomes"][0]
        self.assertEqual(r["selected_probability"], .5)
        self.assertEqual(r["direction_result"], "MISS")
        q["model_attachment"]["projection"] = 10
        summary = self.audit(archive=self.frozen(q))["summary"]
        self.assertEqual(summary["probability_samples"], 1)
        self.assertEqual(summary["selected_side_samples"], 0)
        self.assertEqual(summary["direction_results"], {"PASS": 1})

    def test_verified_dnp_void_not_zero_and_missing_player_stays_pending(self):
        dnp = {**final(), "dnp_final_verified": True, "dnp_reason": "DNP - Coach's Decision"}
        report = self.audit([dnp])
        self.assertEqual(report["outcomes"][0]["status"], "VOID_VERIFIED_DNP")
        self.assertIsNone(report["outcomes"][0]["actual"])
        self.assertEqual(report["summary"]["projection_samples"], 0)
        self.assertEqual(report["summary"]["probability_samples"], 0)
        self.assertEqual(self.audit([])["outcomes"][0]["status"], "PENDING_VERIFIED_FINAL")
        zero = {**final(), "PTS": 0, "PRA": 8}
        self.assertEqual(self.audit([zero])["outcomes"][0]["actual"], 0)

    def test_verified_former_team_transfer_is_separate_from_dnp_and_grades(self):
        frozen=self.frozen();before=copy.deepcopy(frozen)
        report=pc.audit(frozen,complete_absence(),INDEX,AFTER,departure_evidence=transfer_evidence())
        result=report["outcomes"][0]
        self.assertEqual(result["status"],"EXCLUDED_VERIFIED_TRANSFER")
        self.assertIsNone(result["actual"])
        self.assertTrue(result["grade_excluded"])
        self.assertNotIn("direction_result",result)
        self.assertNotIn("brier_multiclass",result)
        self.assertEqual(report["summary"]["verified_transfer_exclusions"],1)
        self.assertEqual(report["summary"]["verified_dnp_voids"],0)
        self.assertEqual(report["summary"]["projection_samples"],0)
        self.assertEqual(report["summary"]["probability_samples"],0)
        self.assertEqual(result["verified_nonparticipation_evidence"]["original_start"],quote()["event_start"])
        self.assertEqual(frozen,before)

    def test_transfer_needs_exact_final_absence_and_valid_pretip_transaction(self):
        frozen=self.frozen()
        def status(rows,evidence,index=INDEX,now=AFTER):
            return pc.audit(frozen,rows,index,now,departure_evidence=evidence)["outcomes"][0]["status"]
        good=transfer_evidence()
        self.assertEqual(status(complete_absence(),{}),"PENDING_VERIFIED_FINAL")
        self.assertEqual(status(complete_absence()[:-1],good),"PENDING_VERIFIED_FINAL")
        self.assertEqual(status(complete_absence(),good,[]),"PENDING_VERIFIED_FINAL")
        self.assertEqual(status(complete_absence(),good,now=PRETIP),"PENDING_VERIFIED_FINAL")
        self.assertEqual(status([{**r,"source_game_id":"0022609999"} for r in complete_absence()],good),"PENDING_VERIFIED_FINAL")
        for field,value in (("player_id","999"),("player","Other Player"),("departed_team","BOS"),
                            ("effective_at","2026-12-14T02:01:00Z"),("observed_at","2026-12-14T05:01:00Z"),
                            ("sources",["https://example.com/unverified"])):
            bad=copy.deepcopy(good);bad["roster_departures"][0][field]=value
            with self.subTest(field=field):
                self.assertEqual(status(complete_absence(),bad),"PENDING_VERIFIED_FINAL")
        bad=copy.deepcopy(good)
        bad["roster_departures"].append({**bad["roster_departures"][0],"destination_team":"BOS"})
        self.assertEqual(status(complete_absence(),bad),"PENDING_VERIFIED_FINAL")
        self.assertEqual(status(complete_absence()+[final()],good),"GRADED_RESEARCH")
        dnp={**final(),"dnp_final_verified":True,"dnp_reason":"Inactive"}
        self.assertEqual(status(complete_absence()+[dnp],good),"VOID_VERIFIED_DNP")
        conflicting={**final(),"nba_person_id":"999"}
        self.assertEqual(status(complete_absence()+[conflicting],good),"CONFLICTING_FINAL_EVIDENCE")
        for row in ({**final(),"MIN":None},{**final(),"source_game_id":"0022609999"},
                    {**final(),"player":"Other Label","MIN":None}):
            with self.subTest(contradiction=row):
                self.assertEqual(status(complete_absence()+[row],good),"PENDING_VERIFIED_FINAL")

    def test_multiclass_brier_explicitly_uses_stable_compensated_sum(self):
        values=[(.3,1),(.5,0),(.2,0)]
        expected=math.fsum((p-y)**2 for p,y in values)
        report=self.audit()
        self.assertEqual(report["outcomes"][0]["brier_multiclass"].hex(),expected.hex())
        self.assertEqual(report["outcomes"][0]["brier_multiclass"].hex(),"0x1.8f5c28f5c28f5p-1")
        self.assertEqual(report["multiclass_brier_summation"],"MATH_FSUM_V1")
        self.assertIs(self.audit(previous=report),report)

    def test_wrong_final_source_fixture_player_namespace_or_nonfinal_never_grades(self):
        for field, value in [("team", "LAC"), ("opponent", "BOS"), ("date", "2026-12-14"),
                ("source_game_id", "0022600000"), ("source", "LIVE"),
                ("final_confirmed", False), ("MIN", 0), ("PRA", 99),
                ("nba_person_id", "999")]:
            with self.subTest(field=field):
                self.assertNotEqual(self.audit([{**final(), field: value}])["outcomes"][0]["status"], "GRADED_RESEARCH")
        self.assertEqual(self.audit(index=[])["outcomes"][0]["status"], "PENDING_VERIFIED_FINAL")
        self.assertEqual(self.audit(now=PRETIP)["outcomes"][0]["status"], "PENDING_VERIFIED_FINAL")
        # ESPN participant IDs cannot substitute for exact NBA person IDs.
        espn = {**final(), "source": "ESPN_FINAL", "source_game_id": "401910103", "player": "Other Name"}
        self.assertEqual(self.audit([espn])["outcomes"][0]["status"], "PENDING_VERIFIED_FINAL")

    def test_exact_official_id_can_resolve_name_variant_but_espn_uses_exact_name_and_fixture(self):
        renamed = {**final(), "player": "Alternate display label"}
        self.assertEqual(self.audit([renamed])["outcomes"][0]["status"], "GRADED_RESEARCH")
        espn = {**final(), "source": "ESPN_FINAL", "source_game_id": "401910103"}
        espn.pop("nba_person_id")
        self.assertEqual(self.audit([espn])["outcomes"][0]["status"], "GRADED_RESEARCH")
        espn["source_game_id"] = "401910999"
        self.assertEqual(self.audit([espn])["outcomes"][0]["status"], "PENDING_VERIFIED_FINAL")

    def test_conflicting_finals_played_dnp_and_identity_are_quarantined(self):
        cases = [[final(), {**final(), "PTS": 15, "PRA": 23}],
            [final(), {**final(), "dnp_final_verified": True, "dnp_reason": "Inactive"}],
            [final(), {**final(), "nba_person_id": "999"}]]
        for rows in cases:
            with self.subTest(rows=rows):
                self.assertEqual(self.audit(rows)["outcomes"][0]["status"], "CONFLICTING_FINAL_EVIDENCE")
        espn = {**final(), "source": "ESPN_FINAL", "source_game_id": "401910103"}
        self.assertEqual(self.audit([final(), espn])["summary"]["projection_samples"], 1)

    def test_freeze_persistence_and_audit_are_offline_separate_and_idempotent(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with patch("urllib.request.urlopen", side_effect=AssertionError("No source requests")):
                path = pc.freeze_board([quote()], PRETIP, root)
                raw = path.read_bytes(); archive = json.loads(raw)
                pc.freeze_board([], AFTER, root)
                self.assertEqual(path.read_bytes(), raw)
                report = self.audit(archive=archive)
                again = self.audit(archive=archive, now=AFTER+dt.timedelta(hours=1), previous=report)
                self.assertIs(again, report)
                self.assertEqual(path.read_bytes(), raw)
                self.assertEqual(archive, pc.freeze([], archive, AFTER))

    def test_collector_persist_stages_archive_with_board_in_one_commit(self):
        from iphone_bot import nba_odds_github_collector as collector
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); board = root/"docs/nba_odds_github_board.json"
            board.parent.mkdir()
            state = {"quotes": [quote()], "attempts": [], "schema": 1}
            calls = []
            def git(*args, **kwargs):
                calls.append(args)
                if args[0] == "commit":
                    self.assertEqual(json.loads(board.read_text()), state)
                    frozen = json.loads((root/pc.ARCHIVE).read_text())
                    self.assertEqual(len(frozen["records"]), 1)
                    self.assertEqual(frozen["records"][0]["quote"], quote())
                return SimpleNamespace(returncode=0)
            with patch.object(collector, "ROOT", root), patch.object(collector, "BOARD", board), \
                    patch.object(collector, "clock", return_value=PRETIP), patch.object(collector, "git", side_effect=git):
                collector.persist(state)
            self.assertEqual(calls[0], ("add", "docs/nba_odds_github_board.json", pc.ARCHIVE.as_posix(),
                                      "docs/nba/standard-quotes/2026-12-13.json",
                                      "data/model_lab/market_quotes.json", "docs/market_quote_collection.json"))
            source_quotes=json.loads((root/"docs/nba/standard-quotes/2026-12-13.json").read_text())
            self.assertEqual(source_quotes["records"][0]["quote"],quote())
            self.assertEqual([c[0] for c in calls], ["add", "commit", "push"])


if __name__ == "__main__":
    unittest.main()
