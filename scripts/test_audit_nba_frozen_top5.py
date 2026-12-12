import unittest
from copy import deepcopy

from audit_nba_frozen_top5 import build, fixture_index, form_index, FORM_SOURCE
from audit_frozen_standard_cluster_calibration import timestamp
from test_audit_nba_frozen_misses import native_ledger, native_row


def schedule(first="2026-11-11T23:30:00Z"):
    return {"season": "2026-27", "total_games": 2, "games": [
        {"id": "111", "start": first, "date_eastern": "2026-11-11",
         "away_abbreviation": "ORL", "home_abbreviation": "MIA", "game": "Orlando Magic @ Miami Heat"},
        {"id": "222", "start": "2026-11-12T00:30:00Z", "date_eastern": "2026-11-11",
         "away_abbreviation": "NYK", "home_abbreviation": "BOS", "game": "New York Knicks @ Boston Celtics"}]}


def native(capture="2026-11-11T23:00:00Z", quote="2026-11-11T22:58:00Z",
           line=16.5, probability=.75, player_id="1", **extras):
    chance = native_row()["estimated_hit_chance"]
    chance.update(modeled_selected_probability=probability, modeled_more_probability=probability,
                  modeled_less_probability=1 - probability)
    return native_row(captured_at=capture, market_updated=quote, line=line,
                      game="New York Knicks @ Boston Celtics", player_id=player_id, estimated_hit_chance=chance, **extras)


def form(name="fake-sha", when="2026-11-11T22:54:00Z", recent="2026-11-10", team="BOS", l5=17.):
    return form_index({"source": FORM_SOURCE, "season": "2026-27",
                       "is_ai": False, "is_prizepicks": False, "latest_game_date": recent,
                       "updated_at": when, "players": [{"player_id": "1", "team": team, "latest_game": recent,
                                                        "games": 6, "metrics": {"PTS": {"l5": l5}}}]},
                      timestamp(when), name, "fake-test-hash")


def arm(report, mode="primary_no_post_first_tip", arm_name="original"):
    return report[mode]["slates"][0]["arms"][arm_name]


class Top5ReplayTests(unittest.TestCase):
    def test_own_tip_capture_after_slate_start_is_not_ranked(self):
        result = build(native_ledger(native(capture="2026-11-11T23:30:00Z")), schedule(), [])
        self.assertEqual(arm(result)["unused_slots"], 5)
        self.assertEqual(arm(result)["decisions"], 0)
        self.assertEqual(arm(result, "diagnostic_rolling_own_tip_not_slate_lock")["picks"], 1)

    def test_first_market_line_wins_regardless_of_changed_outcome(self):
        earlier = native(line=15.5, probability=.6)
        later = native(capture="2026-11-11T23:01:00Z", line=17.5, probability=.9)
        result = build(native_ledger(later, earlier), schedule(), [])
        picked = arm(result)["picks_detail"][0]
        self.assertEqual((picked["line"], picked["original_p"]), (15.5, .6))
        changed = {**earlier, "actual": 19, "direction_hit": True}
        other = arm(build(native_ledger(later, changed), schedule(), []))["picks_detail"][0]
        self.assertEqual(picked["line"], other["line"])
        self.assertNotEqual(picked["final_outcome"], other["final_outcome"])

    def test_unique_player_and_rank_against_identical_form_subset(self):
        a = native()
        b = native(stat="AST")
        c = native(player_id="2")
        result = build(native_ledger(a, b, c), schedule(), [form()])
        self.assertEqual(arm(result)["picks"], 3)
        self.assertEqual(result["primary_no_post_first_tip"]["full_earliest_market"]["picks"], 3)
        self.assertEqual(result["primary_no_post_first_tip"]["full_earliest_market_one_pick_per_player"]["picks"], 2)
        self.assertEqual(arm(result, arm_name="original_one_pick_per_player")["picks"], 2)
        self.assertEqual(arm(result, arm_name="original_on_form_common_pool")["picks"], 1)
        self.assertEqual(arm(result, arm_name="last_five_on_form_common_pool")["picks"], 1)

    def test_form_published_after_quote_or_same_day_game_is_rejected(self):
        forms = [form(), form("late", "2026-11-11T22:59:00Z", l5=100.),
                 form("same-day-game", "2026-11-11T22:57:00Z", "2026-11-11", l5=100.)]
        r = build(native_ledger(native()), schedule(), forms)
        evidence = arm(r, arm_name="last_five_on_form_common_pool")["picks_detail"][0]["form_evidence"]
        self.assertEqual((evidence["l5"], evidence["source_commit"]), (17., "fake-sha"))
        no_match = arm(build(native_ledger(native()), schedule(), [form(team="NYK")]),
                       arm_name="last_five_on_form_common_pool")
        self.assertEqual(no_match["unused_slots"], 5)

    def test_alternate_unverified_and_wrong_schedule_fail_closed(self):
        rows = [native(pickem_tier="demon"), native(standard_line_two_sided_verified=False, player_id="2"),
                native(team="DET", player_id="3")]
        result = build(native_ledger(*rows), schedule(), [])
        self.assertEqual(result["source_exclusions"], {"not_exact_standard": 2, "schedule_ambiguous_or_unmatched": 1})
        self.assertEqual(arm(result)["unused_slots"], 5)

    def test_half_integer_decision_and_void_denominators(self):
        good = native(actual=17., direction_hit=True)
        dnp = native(player_id="3", actual=None, direction_hit=None, grade="EXCLUDED_VERIFIED_DNP")
        picked = arm(build(native_ledger(good, dnp), schedule(), []))
        self.assertEqual((picked["wins"], picked["decisions"], picked["picks"], picked["voids"], picked["unused_slots"]),
                         (1, 1, 2, 1, 3))

    def test_conflicting_season_fixture_errors(self):
        sc = schedule()
        sc["total_games"] = 3
        sc["games"].append({**sc["games"][0], "id": "another"})
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            fixture_index(sc)


if __name__ == "__main__":
    unittest.main()
