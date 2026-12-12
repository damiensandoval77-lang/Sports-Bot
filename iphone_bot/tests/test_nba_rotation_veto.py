from copy import deepcopy
from datetime import datetime, timezone
import unittest

from iphone_bot.nba_joint_opportunity import LANES, MODEL
from iphone_bot.nba_rotation_veto import CONFIRMED, UNCERTAIN, decision, freeze, key, settle


D = "2026-12-12"
TIP = D + "T23:00:00Z"
NOW = datetime.fromisoformat(D + "T16:00:00+00:00")
MARKET = "PRA"


def lane_group(points):
    return {"lanes": {lane: {"minutes": 25+i*3, "PTS": p, "REB": 4, "AST": 2, "PRA": p+6}
                      for i, (lane, p) in enumerate(zip(LANES, points))}}


def player():
    return {"event_id": "123", "player_id": "45123", "game": "Home @ Away", "team": "MIA",
            "opponent": "LAL", "start": TIP, "conditional_on_playing": True,
            "baseline": {"PRA": 17}, CONFIRMED: lane_group([8, 11, 13])}


def inputs(**kwargs):
    sample = {"status": "VERIFIED_BACKUP_COMPARISONS", "date": D, "publishedAt": D+"T15:01:00Z",
              "rows": [{"gameId": "123", "player": "José Player", "team": "MIA", "away": "MIA",
                        "home": "LAL", "start": TIP, "stat": MARKET, "line": 15.5, "projection": 17,
                        "observed": D+"T15:00:00Z", **kwargs}]}
    scenario = {"model": MODEL, "line_backed": False, "captured_at": D+"T15:30:00Z",
                "candidates": [player()]}
    names = {"generated_at": D+"T12:30:00Z",
             "predictions": [{"player": "Jose Player", "player_id": "45123", "team": "MIA",
                              "game": "Home @ Away", "start": TIP, "is_pregame_prediction": True}]}
    return scenario, sample, names


class TestRotationVeto(unittest.TestCase):
    def test_baseline_pass_is_unchanged(self):
        self.assertEqual(decision(15.75, 15.5, player(), MARKET)["reason"], "already_thin")

    def test_joint_pra_range_cross_veto(self):
        a = decision(17, 15.5, player(), MARKET, anchor=True)
        self.assertEqual(a["baseline_decision"], "MORE")
        self.assertEqual(a["rotation_decision"], "PASS")
        self.assertEqual(a["range"], [14, 19])

    def test_alternative_can_independently_cross_typical(self):
        p = player()
        p[UNCERTAIN] = lane_group([7, 8, 9])
        a = decision(17, 15.5, p, MARKET, anchor=True)
        self.assertEqual(a["reason"], "teammate_status_flips_typical_projection")
        self.assertEqual(a["rotation_contexts"], 2)

    def test_anchored_control_ignores_model_center_drift(self):
        self.assertEqual(decision(21, 18, player(), MARKET)["rotation_decision"], "PASS")
        self.assertEqual(decision(21, 18, player(), MARKET, anchor=True)["rotation_decision"], "PASS")
        self.assertEqual(decision(22, 18, player(), MARKET, anchor=True)["rotation_decision"], "MORE")

    def test_rounding_touch_uses_safety_band(self):
        a = decision(16, 14.0005, player(), MARKET, anchor=False)
        self.assertEqual(a["reason"], "rotation_range_touches_or_crosses_line")

    def test_reject_incoherent_pra(self):
        p = player()
        p[CONFIRMED]["lanes"][LANES[1]]["PRA"] = 99
        with self.assertRaises(ValueError):
            decision(17, 15.5, p, MARKET)

    def test_exact_pretip_join_and_fingerprint_fields(self):
        out = freeze(*inputs(), NOW)
        self.assertEqual(out["matched_rows"], 1)
        self.assertEqual(out["market_coverage"]["PRA"]["added_pass"], 1)
        self.assertEqual(out["sensitivity"]["backup_and_research_baseline_different"], 0)
        self.assertFalse(out["promotion_eligible"])

    def test_stale_future_and_wrong_opponent_do_not_join(self):
        for revision in ({"observed": D+"T12:30:00Z"}, {"observed": D+"T17:00:00Z"}, {"home": "SAS"}):
            with self.subTest(revision=revision):
                self.assertEqual(freeze(*inputs(**revision), NOW)["matched_rows"], 0)

    def test_refuse_ambiguous_crosswalk(self):
        a, b, c = inputs()
        other = deepcopy(c["predictions"][0])
        other["player_id"] = "8812"
        c["predictions"].append(other)
        self.assertEqual(freeze(a, b, c, NOW)["unmatched_reasons"], {"no_unique_canonical_player": 1})

    def test_conflicting_quote_refused(self):
        a, b, c = inputs()
        b["rows"].append({**b["rows"][0], "line": 16})
        with self.assertRaises(ValueError):
            freeze(a, b, c, NOW)

    def test_settle_never_treats_dnp_as_zero(self):
        saved = freeze(*inputs(line=15), NOW)
        one = settle(saved, {})["markets"]["PRA"]
        self.assertEqual(one["vetoed"]["pending_or_not_played"], 1)
        pairs = {key(saved["rows"][0]): {"PRA": 15}}
        two = settle(saved, pairs)["markets"]["PRA"]
        self.assertEqual(two["baseline"]["push"], 1)
        self.assertIsNone(two["retained"]["hit_rate"])
        three = settle(saved, {key(saved["rows"][0]): {"PRA": 17}})["markets"]["PRA"]
        self.assertEqual(three["vetoed"]["win"], 1)
        self.assertEqual(three["retained"]["n"], 0)


if __name__ == "__main__":
    unittest.main()
