"""Explicit final receipts settle research without an elapsed-time shortcut."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from learning import nfl_final_markets as finals
from learning.feeds import stamp

NOW = stamp("2026-12-18T05:00:00Z")
GAME = {"game_id": "2026_15_SF_LAC", "season": 2026, "week": 15,
        "home": "LAC", "away": "SF", "home_score": 21, "away_score": 31,
        "kickoff_utc": "2026-12-18T01:15:00+00:00", "status": "final"}
REGISTRY = ("espn_id,gsis_id,display_name,first_name,football_name,last_name,position\n"
            "100,00-0000001,Runner One,Runner,Runner,One,RB\n"
            "101,00-0000002,Receiver Two II,Receiver,Receiver,Two,WR\n"
            "102,00-0000003,Kicker Three,Kicker,Kicker,Three,K\n")


def fixture():
    reference = {**{k: GAME[k] for k in ("game_id", "week", "home", "away", "home_score", "away_score", "kickoff_utc")},
                 "source": "ESPN_COMPLETED_EXPLICIT_STATS", "source_url": finals.SUMMARY.format("999"),
                 "espn_event_id": "999", "verified_final": True, "partial_stats": True,
                 "fetched_at": "2026-12-18T04:40:00+00:00", "identity_source": finals.REGISTRY}
    reference["integrity_sha256"] = finals.digest(reference)
    def group(kind, keys, eid, player, values):
        return {"name": kind, "keys": keys, "athletes": [{"athlete": {"id": eid, "displayName": player}, "stats": values}]}
    payload = {"header": {"id": "999", "season": {"year": 2026, "type": 2}, "week": 15,
                "competitions": [{"id": "999", "date": GAME["kickoff_utc"], "boxscoreAvailable": True,
                    "status": {"type": {"completed": True, "state": "post"}},
                    "competitors": [{"homeAway": side, "team": {"abbreviation": GAME[side]}, "score": str(GAME[side + "_score"])}
                                    for side in ("home", "away")]}]},
               "boxscore": {"players": [
                   {"team": {"abbreviation": "SF"}, "statistics": [
                       group("rushing", ["rushingAttempts", "rushingYards", "longRushing"], "100", "Runner One", ["2", "-3", "-1"]),
                       group("receiving", ["receptions", "receivingYards", "longReception"], "101", "Receiver Two", ["2", "60", "40"])]},
                   {"team": {"abbreviation": "LAC"}, "statistics": [
                       group("kicking", ["fieldGoalsMade/fieldGoalAttempts", "extraPointsMade/extraPointAttempts", "totalKickingPoints"],
                             "102", "Kicker Three", ["0/1", "1/1", "1"])]}]}}
    return payload, reference


def resign(receipt):
    receipt.pop("integrity_sha256", None)
    receipt["integrity_sha256"] = finals.digest(receipt)
    return receipt


class ExplicitFinalTests(unittest.TestCase):
    def receipt(self):
        payload, reference = fixture()
        return finals.build(payload, reference, GAME, REGISTRY, NOW)

    def test_direct_signed_long_and_attempted_zero_fg_before_six_hours(self):
        receipt = self.receipt()
        rows = finals.verify(receipt, GAME, NOW)
        values = {(r["player_id"], r["stat"]): r["actual"] for r in rows}
        self.assertEqual(values, {("00-0000001", "Longest Rush"): -1,
                                 ("00-0000002", "Longest Reception"): 40,
                                 ("00-0000003", "FG Made"): 0,
                                 ("00-0000003", "Kicking Points"): 1})
        self.assertLess((NOW - stamp(GAME["kickoff_utc"])).total_seconds(), 6 * 3600)
        self.assertNotIn("Longest Completion", {r["stat"] for r in rows})

    def test_missing_row_or_zero_opportunities_never_becomes_an_outcome(self):
        payload, reference = fixture()
        payload["boxscore"]["players"][0]["statistics"][1]["athletes"][0]["stats"] = ["0", "0", "0"]
        receipt = finals.build(payload, reference, GAME, REGISTRY, NOW)
        self.assertFalse(any(r["player_id"] == "00-0000002" for r in receipt["actuals"]))
        self.assertFalse(any(r["player_id"] == "00-0040727" for r in receipt["actuals"]))

    def test_cook_suffix_alias_requires_exact_identity_and_complete_team_rushing(self):
        payload, reference = fixture()
        reference["players"] = [dict(team="SF", player_id="00-0035537", espn_id="3915411", receptions=2.0)]
        resign(reference)
        group = payload["boxscore"]["players"][0]["statistics"][0]
        group["athletes"] = [
            {"athlete": {"id": eid, "displayName": player}, "stats": vals}
            for eid, player, vals in [
                ("4379399", "James Cook III", ["20", "115", "19"]),
                ("100", "Runner One", ["7", "47", "12"]),
                ("103", "Runner Three", ["1", "10", "10"]),
                ("104", "Runner Four", ["1", "-3", "-3"]),
            ]
        ]
        group["totals"] = ["29", "169", "19"]
        registry = REGISTRY + ("4379399,00-0037248,James Cook,James,James,Cook,RB\n"
                               "103,00-0000004,Runner Three,Runner,Runner,Three,WR\n"
                               "104,00-0000005,Runner Four,Runner,Runner,Four,RB\n")
        key = ("SF", "00-0035537", "Longest Rush")
        def outcomes(registry_text):
            receipt = finals.build(payload, reference, GAME, registry_text, NOW)
            return finals.cached_no_play({"receipts": [receipt]}, GAME, NOW)
        self.assertIn(key, outcomes(registry))
        # Replay a previously signed payload whose numeric projection-era
        # receipt correctly omitted the unmatched Cook row at publication.
        old = finals.build(payload, reference, GAME, registry, NOW)
        old.pop("identity_revision")
        old["actuals"] = finals.extract(old["payload"], GAME, old["registry"], "999", allow_cook_alias=False)
        resign(old)
        self.assertNotIn("00-0037248", {r["player_id"] for r in finals.verify(old, GAME, NOW)})
        self.assertIn(key, finals.cached_no_play({"receipts": [old]}, GAME, NOW))
        self.assertNotIn(("SF", "00-0037248", "Longest Rush"),
                         finals.cached_actuals({"receipts": [old]}, GAME, NOW))
        self.assertNotIn(key, outcomes(registry.replace("00-0037248", "00-0999999")))
        self.assertNotIn(key, outcomes(registry.replace("4379399,", "4379398,")))
        group["totals"][1] = "170"
        self.assertNotIn(key, outcomes(registry))

    def test_scheduled_signed_explicit_zero_can_be_used_before_cached_summary(self):
        _, reference = fixture()
        reference["players"] = [dict(team="SF", player_id="00-0000002", espn_id="101",
                                     targets=1.0, receptions=0.0, carries=None)]
        resign(reference)
        games = {GAME["game_id"]: GAME}
        with patch.object(finals, "read", return_value={"games": [reference]}):
            self.assertEqual(finals.final_no_play({}, games, NOW),
                             {("NFL", GAME["game_id"], stamp(GAME["kickoff_utc"]),
                               "SF", "00-0000002", "Longest Reception")})
        with patch.object(finals, "read", return_value={"games": [reference, reference]}):
            self.assertFalse(finals.final_no_play({}, games, NOW))
        for malformed in (False, "0", None, 0.5):
            reference["players"][0]["receptions"] = malformed
            resign(reference)
            with patch.object(finals, "read", return_value={"games": [reference]}):
                self.assertFalse(finals.final_no_play({}, games, NOW))
        reference["players"][0]["receptions"] = 1
        with patch.object(finals, "read", return_value={"games": [reference]}):
            self.assertFalse(finals.final_no_play({}, games, NOW))  # bad digest

    def test_active_player_omitted_from_complete_category_has_no_longest_play(self):
        payload, reference = fixture()
        reference["players"] = [dict(team="SF", player_id="00-0000001", espn_id="100", carries=2)]
        resign(reference)
        group = payload["boxscore"]["players"][0]["statistics"][1]
        group["totals"] = ["2", "60", "40"]
        receipt = finals.build(payload, reference, GAME, REGISTRY, NOW)
        exclusion = ("SF", "00-0000001", "Longest Reception")
        self.assertEqual(finals.cached_no_play({"receipts": [receipt]}, GAME, NOW), {exclusion})
        # A missing, malformed, or incomplete category does not prove zero.
        for totals in (None, ["3", "60", "40"], ["-", "60", "40"]):
            group["totals"] = totals
            incomplete = finals.build(payload, reference, GAME, REGISTRY, NOW)
            self.assertEqual(finals.cached_no_play({"receipts": [incomplete]}, GAME, NOW), set())

    def test_explicit_zero_attempt_count_is_excluded_but_zero_yard_gain_is_numeric(self):
        payload, reference = fixture()
        reference["players"] = [dict(team="SF", player_id="00-0000002", espn_id="101", receptions=0, targets=1)]
        resign(reference)
        group = payload["boxscore"]["players"][0]["statistics"][1]
        group["athletes"][0]["stats"] = ["0", "0", "0"]
        exclusion = ("SF", "00-0000002", "Longest Reception")
        receipt = finals.build(payload, reference, GAME, REGISTRY, NOW)
        self.assertIn(exclusion, finals.cached_no_play({"receipts": [receipt]}, GAME, NOW))
        group["athletes"][0]["stats"] = ["1", "0", "0"]
        receipt = finals.build(payload, reference, GAME, REGISTRY, NOW)
        self.assertEqual(finals.cached_actuals({"receipts": [receipt]}, GAME, NOW)[exclusion], 0)
        self.assertNotIn(exclusion, finals.cached_no_play({"receipts": [receipt]}, GAME, NOW))

    def test_research_exclusion_is_terminal_with_named_reason_not_a_market_grade(self):
        from learning import evidence_audit, pipeline
        payload, reference = fixture()
        reference["players"] = [dict(team="SF", player_id="00-0000002", espn_id="101", receptions=0, targets=1)]
        resign(reference)
        payload["boxscore"]["players"][0]["statistics"][1]["athletes"][0]["stats"] = ["0", "0", "0"]
        receipt = finals.build(payload, reference, GAME, REGISTRY, NOW)
        state = {"football_final_markets": {"games": {GAME["game_id"]: {"receipts": [receipt]}}}}
        row = {"sport": "NFL", "game": GAME["game_id"], "start": GAME["kickoff_utc"], "team": "SF",
               "pid": "00-0000002", "player": "Receiver Two", "stat": "Longest Reception"}
        key = pipeline.key(row)
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "pp_graded_2026.csv").write_text("game_id\n")
            with (patch.object(pipeline.nfl, "NFLDIR", Path(tmp)),
                  patch.object(pipeline, "read", return_value={"records": []}),
                  patch.object(finals, "read", return_value={"games": []})):
                result, _, _, _ = pipeline.labels({GAME["game_id"]: GAME}, {}, NOW, final_market_state=state)
            def read_source(path, default=None):
                return {"games": [GAME]} if path.name == "schedule_2026.json" else {"records": []}
            with (patch.object(pipeline.nfl, "NFLDIR", Path(tmp)),
                  patch.object(evidence_audit, "read", side_effect=read_source),
                  patch.object(finals, "read", return_value={"games": []})):
                audit = evidence_audit.from_repository(NOW, {"example": {"first": row}}, result,
                                                       final_market_state=state)
        self.assertEqual(result[key], "excluded")
        self.assertEqual(audit["counts"]["settled"], 0)
        self.assertEqual(audit["counts"]["excluded"], 1)
        self.assertEqual(audit["exclusions"]["by_reason"], {"VERIFIED_NO_QUALIFYING_PLAY": 1})

    def test_missing_malformed_long_and_inconsistent_kicking_are_rejected(self):
        for value in ("-", "", None, True, "NaN", "Infinity", "1.5"):
            with self.subTest(value=value):
                payload, reference = fixture()
                payload["boxscore"]["players"][0]["statistics"][0]["athletes"][0]["stats"][2] = value
                with self.assertRaises(ValueError):
                    finals.build(payload, reference, GAME, REGISTRY, NOW)
        payload, reference = fixture()
        payload["boxscore"]["players"][1]["statistics"][0]["athletes"][0]["stats"][2] = "2"
        with self.assertRaisesRegex(ValueError, "Kicking points"):
            finals.build(payload, reference, GAME, REGISTRY, NOW)

    def test_current_game_wrong_fixture_and_future_receipt_fail_closed(self):
        for mutation in ("in_progress", "kickoff", "side", "event", "score", "future_reference"):
            with self.subTest(mutation=mutation):
                payload, reference = fixture()
                c = payload["header"]["competitions"][0]
                if mutation == "in_progress": c["status"]["type"] = {"completed": False, "state": "in"}
                elif mutation == "kickoff": c["date"] = "2026-12-18T01:15:01Z"
                elif mutation == "side": c["competitors"][0]["homeAway"] = "away"
                elif mutation == "event": c["id"] = "1000"
                elif mutation == "score": c["competitors"][0]["score"] = "20"
                else: reference["fetched_at"] = "2026-12-18T05:00:01Z"; resign(reference)
                with self.assertRaises(ValueError):
                    finals.build(payload, reference, GAME, REGISTRY, NOW)
        receipt = self.receipt(); receipt["observed_at"] = "2026-12-18T05:00:01Z"; resign(receipt)
        with self.assertRaises(ValueError): finals.verify(receipt, GAME, NOW)

    def test_duplicate_identity_or_replayed_stat_mutation_is_rejected(self):
        receipt = self.receipt()
        receipt["registry"]["101"]["gsis_id"] = receipt["registry"]["100"]["gsis_id"]
        resign(receipt)
        with self.assertRaisesRegex(ValueError, "GSIS"):
            finals.verify(receipt, GAME, NOW)
        receipt = self.receipt(); receipt["actuals"][0]["actual"] += 1; resign(receipt)
        with self.assertRaisesRegex(ValueError, "components changed"):
            finals.verify(receipt, GAME, NOW)

    def test_labels_consume_only_verified_receipts_and_leave_other_players_pending(self):
        from learning import pipeline
        state = {"football_final_markets": {"games": {GAME["game_id"]: {"receipts": [self.receipt()]}}}}
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "pp_graded_2026.csv").write_text("game_id\n")
            with (patch.object(pipeline.nfl, "NFLDIR", Path(tmp)),
                  patch.object(pipeline, "read", return_value={"records": []}),
                  patch.object(finals, "read", return_value={"games": []})):
                result, _, _, _ = pipeline.labels({GAME["game_id"]: GAME}, {}, NOW, final_market_state=state)
        self.assertEqual(len(result), 4)
        self.assertEqual(result[("NFL", GAME["game_id"], stamp(GAME["kickoff_utc"]), "SF", "00-0000001", "Longest Rush")], -1)
        self.assertFalse(any(k[4] == "00-0040727" or k[-1] == "Longest Completion" for k in result))


class BoundedCacheTests(unittest.TestCase):
    def receipt(self):
        payload, reference = fixture()
        return finals.build(payload, reference, GAME, REGISTRY, NOW)

    def run_refresh(self, state, payload=None, now=NOW, extra_held=None):
        payload, reference = (payload, fixture()[1]) if payload is not None else fixture()
        held = [{"sport": "NFL", "game": GAME["game_id"], "start": GAME["kickoff_utc"], "team": "SF",
                 "pid": "00-0000001", "stat": "Longest Rush"}] + (extra_held or [])
        calls = []
        def fetch(url):
            calls.append(url)
            return REGISTRY.encode() if url == finals.REGISTRY else json.dumps(payload).encode()
        def load(path, default=None):
            return {"held": held} if path.name == "model_learning.json" else {"games": [reference]}
        with patch.object(finals, "read", side_effect=load):
            finals.refresh(state, {GAME["game_id"]: GAME}, now, fetch, clock=lambda: now + finals.dt.timedelta(seconds=2))
        return calls

    def test_receipts_keep_completion_time_and_prevent_repeat_fetches(self):
        state = {}
        self.assertEqual(len(self.run_refresh(state)), 2)
        receipt = state["football_final_markets"]["games"][GAME["game_id"]]["receipts"][0]
        self.assertEqual(stamp(receipt["observed_at"]), NOW + finals.dt.timedelta(seconds=2))
        original = copy.deepcopy(receipt)
        self.assertEqual(self.run_refresh(state, now=NOW + finals.dt.timedelta(hours=2)), [])
        self.assertEqual(receipt, original)

    def test_invalid_cache_is_quarantined_and_future_attempt_does_not_block_recovery(self):
        bad = self.receipt(); bad["actuals"][0]["actual"] = 123
        state = {"football_final_markets": {"schema": finals.SCHEMA, "games": {GAME["game_id"]: {"receipts": [bad]}},
                "attempts": {GAME["game_id"]: "2027-01-01T00:00:00Z"}}}
        self.assertEqual(finals.final_actuals(state, {GAME["game_id"]: GAME}, NOW), {})
        self.assertEqual(len(self.run_refresh(state)), 2)
        self.assertIn(GAME["game_id"], state["football_final_markets"]["quarantined"])
        self.assertEqual(len(finals.final_actuals(state, {GAME["game_id"]: GAME}, NOW + finals.dt.timedelta(seconds=3))), 4)

    def test_empty_missing_components_retry_after_cooldown_without_poisoning_cache(self):
        payload, _ = fixture()
        payload["boxscore"]["players"][0]["statistics"][0]["keys"][2] = "unavailableLong"
        state = {}
        self.assertEqual(len(self.run_refresh(state, payload)), 2)
        self.assertNotIn(GAME["game_id"], state["football_final_markets"]["games"])
        self.assertEqual(self.run_refresh(state, now=NOW + finals.dt.timedelta(minutes=30)), [])
        self.assertEqual(len(self.run_refresh(state, now=NOW + finals.dt.timedelta(hours=1))), 2)
        self.assertIn(GAME["game_id"], state["football_final_markets"]["games"])

    def test_missing_player_retry_cannot_reset_original_final_observation(self):
        state = {}; self.run_refresh(state)
        first = copy.deepcopy(state["football_final_markets"]["games"][GAME["game_id"]]["receipts"][0])
        missing = [{"sport": "NFL", "game": GAME["game_id"], "start": GAME["kickoff_utc"], "team": "LAC",
                    "pid": "00-0040727", "stat": "Longest Reception"}]
        self.assertEqual(len(self.run_refresh(state, now=NOW + finals.dt.timedelta(hours=2), extra_held=missing)), 2)
        self.assertEqual(state["football_final_markets"]["games"][GAME["game_id"]]["receipts"], [first])

    def test_only_one_completed_game_can_trigger_free_requests_per_refresh(self):
        payload, reference = fixture()
        second = {**GAME, "game_id": "2026_15_LA_SEA", "away": "LA", "home": "SEA",
                  "kickoff_utc": "2026-12-18T02:15:00+00:00"}
        other = copy.deepcopy(reference)
        other.update({k: second[k] for k in ("game_id", "away", "home", "kickoff_utc")})
        other.update(espn_event_id="1000", source_url=finals.SUMMARY.format("1000")); resign(other)
        held = [{"sport": "NFL", "game": g["game_id"], "start": g["kickoff_utc"], "team": g["away"],
                 "pid": "00-0000001", "stat": "Longest Rush"} for g in (GAME, second)]
        calls = []
        def fetch(url):
            calls.append(url)
            return REGISTRY.encode() if url == finals.REGISTRY else json.dumps(payload).encode()
        def load(path, default=None):
            return {"held": held} if path.name == "model_learning.json" else {"games": [reference, other]}
        state = {}
        with patch.object(finals, "read", side_effect=load):
            finals.refresh(state, {g["game_id"]: g for g in (GAME, second)}, NOW, fetch, clock=lambda: NOW)
        self.assertEqual(calls, [finals.REGISTRY, finals.SUMMARY.format("999")])
        self.assertEqual(set(state["football_final_markets"]["attempts"]), {GAME["game_id"]})

    def test_bad_game_cache_does_not_block_other_verified_finals(self):
        valid = self.receipt(); bad = self.receipt(); bad["actuals"][0]["actual"] = 123
        other = {**GAME, "game_id": "2026_15_OTHER"}
        state = {"football_final_markets": {"games": {GAME["game_id"]: {"receipts": [valid]},
                 other["game_id"]: {"receipts": [bad]}}}}
        actuals = finals.final_actuals(state, {GAME["game_id"]: GAME, other["game_id"]: other}, NOW)
        self.assertEqual(len(actuals), 4)
        self.assertTrue(all(k[1] == GAME["game_id"] for k in actuals))
        self.assertTrue(any("invalid_cached_receipt" in s for s in state["errors"]))


if __name__ == "__main__":
    unittest.main()
