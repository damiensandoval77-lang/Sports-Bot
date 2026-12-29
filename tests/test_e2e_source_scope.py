"""The public canary must see saved current quotes without inventing models."""
import copy
import datetime as dt
import json
from pathlib import Path
import shutil
import subprocess
import unittest
import urllib.error
from unittest.mock import Mock, patch

from scripts.e2e_live_site import get, get_bytes, PAGER_SCROLL_AND_SETTLE, browser_error_summary, captured_game_keys, exact_refresh_match, expected_today_markets, paginate_today, settle_after_locator_timeout, settle_after_timer_starvation, today_counts_match

ROOT = Path(__file__).resolve().parents[1]
NOW = dt.datetime(2026, 12, 14, 1, 42, tzinfo=dt.timezone.utc)


class PublicEvidenceTransportTests(unittest.TestCase):
    def setUp(self):
        base = patch("scripts.e2e_live_site.BASE", "https://example.invalid")
        base.start()
        self.addCleanup(base.stop)

    def response(self, data=None, error=None):
        # A full response must be read and closed; partial bytes cannot pass.
        from unittest.mock import MagicMock
        context = MagicMock()
        if error is not None:
            context.__enter__.return_value.read.side_effect = error
        else:
            context.__enter__.return_value.read.return_value = data
        return context

    @patch("scripts.e2e_live_site.time.sleep")
    @patch("scripts.e2e_live_site.urllib.request.urlopen")
    def test_read_timeout_retries_complete_response(self, urlopen, sleep):
        first = self.response(error=TimeoutError("read timed out"))
        second = self.response(data=b'{"status":"READY"}')
        urlopen.side_effect = [first, second]
        self.assertEqual(get("nba_odds_github_board.json"), {"status":"READY"})
        self.assertEqual(urlopen.call_count, 2)
        sleep.assert_called_once_with(1)
        first.__exit__.assert_called_once()
        second.__exit__.assert_called_once()
        self.assertEqual([c.kwargs["timeout"] for c in urlopen.call_args_list], [30, 30])

    @patch("scripts.e2e_live_site.time.sleep")
    @patch("scripts.e2e_live_site.urllib.request.urlopen")
    def test_wrapped_connect_timeout_retries(self, urlopen, sleep):
        urlopen.side_effect = [urllib.error.URLError(TimeoutError("connect")), self.response(data=b"complete")]
        self.assertEqual(get_bytes("release.json"), b"complete")
        self.assertEqual(urlopen.call_count, 2)

    @patch("scripts.e2e_live_site.time.sleep")
    @patch("scripts.e2e_live_site.urllib.request.urlopen")
    def test_repeated_timeout_still_fails(self, urlopen, sleep):
        urlopen.side_effect = [TimeoutError("first"), TimeoutError("second")]
        with self.assertRaisesRegex(TimeoutError, "second"):
            get_bytes("release.json")
        self.assertEqual(urlopen.call_count, 2)
        sleep.assert_called_once_with(1)

    @patch("scripts.e2e_live_site.time.sleep")
    @patch("scripts.e2e_live_site.urllib.request.urlopen")
    def test_http_error_and_malformed_json_still_fail_immediately(self, urlopen, sleep):
        urlopen.side_effect = urllib.error.HTTPError("https://example.invalid/release.json", 404, "not found", {}, None)
        with self.assertRaises(urllib.error.HTTPError):
            get_bytes("release.json")
        urlopen.assert_called_once()
        sleep.assert_not_called()
        urlopen.reset_mock(side_effect=True)
        urlopen.return_value = self.response(data=b"invalid json")
        with self.assertRaises(json.JSONDecodeError):
            get("release.json")
        urlopen.assert_called_once()
        sleep.assert_not_called()


class BrowserFailureEvidenceTests(unittest.TestCase):
    def test_long_error_retains_locator_and_final_hit_target(self):
        message = ("Locator.click: timeout on #app-today .simple-more\n"
                   + "retrying action; waiting for element to stabilize\n" * 65
                   + ".simple-bottom-nav intercepts pointer events")
        result = browser_error_summary(TimeoutError(message))
        self.assertTrue(result.startswith("TimeoutError:Locator.click: timeout"))
        self.assertIn("#app-today .simple-more", result)
        self.assertTrue(result.endswith(".simple-bottom-nav intercepts pointer events"))
        self.assertLess(len(result), 1640)

    def test_short_error_is_unchanged(self):
        self.assertEqual(browser_error_summary(ValueError("missing view")), "ValueError:missing view")


class PhonePaginationTests(unittest.TestCase):
    def setup_page(self, visibility, counts=(12, 24)):
        page = Mock()
        more = Mock()
        cards = Mock()
        more.is_visible.side_effect = visibility
        cards.count.side_effect = counts
        page.locator.side_effect = {"#app-today .simple-more": more,
                                    "#app-props-list .simple-player-card": cards}.__getitem__
        return page, more

    def test_real_taps_wait_for_more_player_cards(self):
        page, more = self.setup_page([True, True, False])
        paginate_today(page)
        self.assertEqual(more.tap.call_count, 2)
        more.click.assert_not_called()
        waits = page.wait_for_function.call_args_list
        self.assertEqual([x.kwargs["arg"][1] for x in waits], [12, 24])

    def test_touch_failure_reports_shown_cards_and_observed_events_without_passing(self):
        page, more = self.setup_page([True])
        page.evaluate.side_effect = [None, {"cards": 12, "events": [{"type": "pointerdown"}], "hit": "pager"}]
        more.tap.side_effect = TimeoutError("touch not completed")
        with self.assertRaises(TimeoutError) as failure:
            paginate_today(page)
        self.assertEqual(failure.exception.pagination_evidence,
                         {"phase": "touch_dispatch", "page": 1, "before": 12,
                          "browser": {"cards": 12, "events": [{"type": "pointerdown"}], "hit": "pager"}})
        self.assertIn('"phase":"touch_dispatch"', browser_error_summary(failure.exception))
        page.wait_for_function.assert_not_called()
        more.click.assert_not_called()

    def test_timeout_can_be_acknowledged_by_exact_touch_trace_and_new_cards(self):
        page, more = self.setup_page([True, False])
        events = [{"type": kind} for kind in ("pointerdown", "pointerup", "click")]
        snapshot = {"cards": 24, "events": events, "counts": {e["type"]: 1 for e in events}}
        page.evaluate.side_effect = [None, snapshot]
        more.tap.side_effect = TimeoutError("WebKit stopped waiting for the touch acknowledgement")
        recovered = []
        paginate_today(page, recovered=recovered)
        self.assertEqual(recovered, [{"phase": "touch_dispatch", "page": 1, "before": 12, "browser": snapshot}])
        more.tap.assert_called_once()
        more.click.assert_not_called()

    def test_wait_timeout_recovers_only_with_exact_completed_tap_and_new_cards(self):
        events = [{"type": kind} for kind in ("pointerdown", "pointerup", "click")]
        snapshot = {"cards": 132, "events": events, "counts": {e["type"]: 1 for e in events}}
        for change, accepted in (({}, True), ({"cards": 120}, False), ({"cards": 133}, False),
                ({"events": events[::-1]}, False), ({"counts": {e["type"]: 2 for e in events}}, False)):
            with self.subTest(change=change):
                page, more = self.setup_page([True, False], counts=(120,))
                page.evaluate.side_effect = [None, {**snapshot, **change}]
                page.wait_for_function.side_effect = TimeoutError("cards waiter expired")
                recovered = []
                if accepted:
                    paginate_today(page, recovered=recovered)
                    self.assertEqual(recovered[0]["phase"], "wait_for_cards")
                else:
                    with self.assertRaises(TimeoutError):
                        paginate_today(page, recovered=recovered)
                    self.assertEqual(recovered, [])
                more.tap.assert_called_once()
                more.click.assert_not_called()

    def test_timeout_still_fails_when_pointer_or_exact_card_progress_is_missing(self):
        events = [{"type": kind} for kind in ("pointerdown", "pointerup", "click")]
        snapshot = {"cards": 24, "events": events, "counts": {e["type"]: 1 for e in events}}
        for change in ({"cards": 12}, {"cards": 25}, {"events": events[:-1]},
                       {"counts": {"pointerdown": 1, "pointerup": 1, "click": 0}},
                       {"counts": {e["type"]: 2 for e in events}}):
            with self.subTest(change=change):
                page, more = self.setup_page([True])
                page.evaluate.side_effect = [None, {**snapshot, **change}]
                more.tap.side_effect = TimeoutError("touch did not complete")
                with self.assertRaises(TimeoutError):
                    paginate_today(page, recovered=[])

    def test_locator_timeout_reacquires_before_dispatching_one_real_touch(self):
        page, more = self.setup_page([True, False])
        more.evaluate.side_effect = TimeoutError("visible locator never began evaluation")
        with patch("scripts.e2e_live_site.settle_after_locator_timeout", return_value=True) as settle:
            paginate_today(page)
        settle.assert_called_once_with(page)
        more.tap.assert_called_once()
        more.click.assert_not_called()

    def test_locator_timeout_with_no_stable_hit_never_dispatches_touch(self):
        page, more = self.setup_page([True])
        more.evaluate.side_effect = TimeoutError("visible locator never began evaluation")
        with patch("scripts.e2e_live_site.settle_after_locator_timeout", return_value=False):
            with self.assertRaises(TimeoutError) as failure:
                paginate_today(page)
        self.assertEqual(failure.exception.pagination_evidence["phase"], "settle_target")
        more.tap.assert_not_called()

    def test_locator_reacquisition_requires_three_stable_exact_hits(self):
        a = [412, 10, 100, 44, 62000]
        for evidence, expected in (([True, a, a, a], True),
                ([True, a, None], False), ([True, a, [414, 10, 100, 44, 62000]], False),
                ([False], False)):
            with self.subTest(evidence=evidence):
                page = Mock()
                page.evaluate.side_effect = evidence
                now = [0.]
                def wait(seconds):
                    now[0] += seconds
                self.assertEqual(settle_after_locator_timeout(page, wait, lambda: now[0]), expected)

    def test_unsettled_or_covered_button_is_not_tapped_or_counted(self):
        page, more = self.setup_page([True])
        more.evaluate.return_value = False
        with self.assertRaisesRegex(RuntimeError,"did not settle") as failure:
            paginate_today(page)
        self.assertEqual(failure.exception.pagination_evidence["phase"],"settle_target")
        more.tap.assert_not_called()
        page.wait_for_function.assert_not_called()

    @unittest.skipUnless(shutil.which("node"), "JavaScript fixture requires Node")
    def test_settle_samples_actual_hit_even_without_animation_frames(self):
        script = """
            const settle = eval(process.argv[1]);
            const scenario = process.argv[2];
            let time = 0, clockID = 0, samples = 0, targetAttempts = 0, scrollCalls = 0;
            const work = new Map();
            globalThis.performance = { now: () => time };
            globalThis.scrollY = 100;
            globalThis.innerWidth = 390;
            globalThis.innerHeight = 844;
            globalThis.getComputedStyle = () => ({position: scenario === "fixed-visible" ? "fixed" : "static"});
            globalThis.requestAnimationFrame = () => {}; // rendering callbacks never run
            globalThis.setTimeout = (fn, delay) => {
                work.set(++clockID, {fn, at: time + delay});
                return clockID;
            };
            globalThis.clearTimeout = id => work.delete(id);
            const button = {
                isConnected: scenario !== "detached",
                scrollIntoView() { scrollCalls++; },
                getBoundingClientRect() {
                    samples++;
                    const top = scenario === "drift" ? 400 + time * .007 : 400;
                    return {left: 10, top, width: 100, height: 44};
                }
            };
            globalThis.document = {
                elementFromPoint() {
                    targetAttempts++;
                    if (scenario === "covered" ||
                        (scenario === "one-hit" && targetAttempts > 1))
                        return {closest: () => null};
                    if (scenario === "late-hit" && time < 2950)
                        return {closest: () => null};
                    return {closest: () => button};
                }
            };
            (async () => {
                let done = false;
                let result = null;
                settle(button).then(value => { result = value; done = true; });
                await Promise.resolve();
                while (!done && work.size > 0) {
                    const [id, job] = [...work].sort((a, b) => a[1].at - b[1].at)[0];
                    work.delete(id);
                    time = job.at;
                    job.fn();
                    await Promise.resolve();
                }
                console.log(JSON.stringify({result, time, samples, scrollCalls, trace: globalThis.__damesPagerSettleTrace}));
            })();
        """
        for scenario, expected in (
            ("stable", True), ("fixed-visible", True), ("covered", False), ("one-hit", False),
            ("late-hit", False), ("drift", False), ("detached", False),
        ):
            with self.subTest(scenario=scenario):
                result = subprocess.run(
                    ["node", "-e", script, PAGER_SCROLL_AND_SETTLE, scenario],
                    check=True, capture_output=True, text=True, timeout=5,
                )
                outcome = json.loads(result.stdout)
                self.assertEqual(outcome["result"], expected)
                trace = outcome["trace"]
                self.assertEqual(trace["samples"], outcome["samples"] - int(scenario == "fixed-visible"))
                self.assertEqual(outcome["scrollCalls"], 0 if scenario == "fixed-visible" else 1)
                self.assertEqual(trace["scrolled"], scenario != "fixed-visible")
                self.assertEqual(trace["result"], "settled" if expected else "detached" if scenario == "detached" else "deadline")
                if scenario == "covered":
                    self.assertEqual(trace["misses"], outcome["samples"])
                if scenario == "drift":
                    self.assertGreater(trace["geometryResets"], 0)
                if expected:
                    self.assertGreaterEqual(outcome["time"], 100)
                    self.assertGreaterEqual(outcome["samples"], 3)

    def test_controller_samples_only_recover_proven_timer_starvation(self):
        trace = {"result":"deadline","samples":1,"misses":0,"geometryResets":0,
                 "scrollOnlyResets":0,"longestSampleGapMs":3580}
        a = [514,10,100,44,88273]
        for changes, samples, expected, calls in (
            ({}, [a,a,a], True, 4),
            ({}, [a,None,a], False, 3),
            ({}, [a,[516,10,100,44,88273],a], False, 3),
            ({"misses":1}, [], False, 1),
            ({"longestSampleGapMs":50}, [], False, 1),
            ({"samples":4}, [], False, 1),
        ):
            with self.subTest(changes=changes, samples=samples):
                button = Mock()
                button.evaluate.side_effect = [{**trace, **changes}, *samples]
                now = [0.]
                def wait(seconds):
                    now[0] += seconds
                self.assertEqual(settle_after_timer_starvation(button, wait, lambda: now[0]), expected)
                self.assertEqual(button.evaluate.call_count,calls)

    def test_stalled_or_nonfinishing_pagination_fails_visibly(self):
        page, more = self.setup_page([True])
        page.wait_for_function.side_effect = TimeoutError("card count never increased")
        with self.assertRaisesRegex(TimeoutError, "card count never increased"):
            paginate_today(page)
        more.tap.assert_called_once()

        page, _ = self.setup_page([True, True])
        with self.assertRaisesRegex(RuntimeError, "did not finish"):
            paginate_today(page, max_pages=1)


class CompactCountTests(unittest.TestCase):
    def setUp(self):
        self.display=dict(quotes="494",comparisons="442",estimates="331",forecasts="625",
            visible=494,visibleQuotes=494,visiblePlayers=169,
            notice="Showing 169 of 169 players · 494 props")

    def test_compact_summary_and_hidden_coverage_copy_do_not_hide_real_counts(self):
        self.assertTrue(today_counts_match(self.display))
        self.assertTrue(today_counts_match(dict(self.display,notice=self.display['notice']+" · Checking saved projections…")))

    def test_source_counts_missing_or_duplicate_dom_rows_and_incomplete_pagination_fail(self):
        for change in (dict(estimates="443"),dict(comparisons="495"),dict(quotes="NaN"),
                       dict(visible=493),dict(visible=495),dict(visibleQuotes=493),
                       dict(visiblePlayers=168),dict(notice="Showing 12 of 169 players · 494 props"),
                       dict(notice="Showing 169 of 169 players · 493 props"),
                       dict(notice="494 saved lines")):
            with self.subTest(change=change):self.assertFalse(today_counts_match(dict(self.display,**change)))

    def test_unified_counts_verify_both_tiers_without_inflating_standard_evidence(self):
        mixed=dict(self.display,goblinQuotes="84",visibleStandardQuotes=494,
                   visibleGoblinQuotes=84,visible=578,visibleQuotes=578,
                   notice="Showing 169 of 169 players · 578 props")
        self.assertTrue(today_counts_match(mixed))
        for change in (dict(visibleStandardQuotes=493),dict(visibleGoblinQuotes=85),
                       dict(goblinQuotes="83"),dict(visible=577),dict(visibleQuotes=577),
                       dict(comparisons="495"),dict(visibleGoblinQuotes=None)):
            with self.subTest(change=change):self.assertFalse(today_counts_match(dict(mixed,**change)))

    def test_unpriced_forecast_and_empty_slate_are_explicit(self):
        forecast=dict(quotes="0",comparisons="0",estimates="0",forecasts="1",visible=1,
            visibleQuotes=0,visiblePlayers=1,notice="Showing 1 of 1 players · 1 prop")
        self.assertTrue(today_counts_match(forecast))
        self.assertFalse(today_counts_match(dict(forecast,estimates="1")))
        self.assertTrue(today_counts_match(dict(forecast,forecasts="0",visible=0,visiblePlayers=0,
            notice="No published props for this slate yet.")))


class CapturedSourceScopeTests(unittest.TestCase):
    def setUp(self):
        self.board = json.loads((ROOT / "tests/fixtures/ds5_lab_20261214_pretip_quotes.json").read_text())
        self.game = json.loads((ROOT / "tests/fixtures/ds5_detail_nba_forecasts_20261214.json").read_text())["games"][0]
        self.key = (self.game["game"], dt.datetime.fromisoformat(self.game["start"]))

    def keys(self, board=None, schedule=None, now=NOW):
        return captured_game_keys([], self.board if board is None else board,
                                  [self.game] if schedule is None else schedule, now)

    def test_authentic_quote_only_capture_counts_without_a_model(self):
        self.board["quotes"] = [self.board["quotes"][0]]
        self.assertIsNone(self.board["quotes"][0]["model_projection"])
        self.assertEqual(self.keys(), {self.key})

    def test_exclude_only_verified_exact_id_team_day_out_even_after_start(self):
        quotes=self.board["quotes"]
        row=dict(player_id="1629627",team="NOP",game_date="2026-12-13",status="Out")
        report=dict(status="OFFICIAL_NBA_REPORT_VERIFIED",injury_data_verified=True,
            report_issued_at=NOW.isoformat(),players=[row],
            source_pdf="https://ak-static.cms.nba.com/referee/injury/Injury-Report_test.pdf")
        def scope(r,when=NOW):
            return expected_today_markets(quotes,r,when)
        active,excluded=scope(report,NOW+dt.timedelta(hours=1))
        self.assertEqual({x[1] for x in active},{"Jalen Green"})
        self.assertEqual({x[1] for x in excluded},{"Zion Williamson"})
        for change in (dict(team="SAC"),dict(status="Questionable"),dict(player_id="1"),
                       dict(game_date="2026-12-14")):
            self.assertEqual(len(scope(dict(report,players=[dict(row,**change)]))[0]),2)
        self.assertFalse(scope(dict(report,players=[row,dict(row,status="Available")]))[1])
        self.assertFalse(scope(dict(report,injury_data_verified=False))[1])
        self.assertFalse(scope(report,NOW+dt.timedelta(hours=9))[1])

    def test_board_advance_can_explain_exact_markets_but_not_missing_or_extra_lines(self):
        previous=dict(generated_at=(NOW-dt.timedelta(minutes=2)).isoformat())
        refreshed=dict(self.board, generated_at=(NOW-dt.timedelta(minutes=1)).isoformat())
        valid_keys,_=expected_today_markets(refreshed["quotes"],{},NOW)
        self.assertEqual(len(valid_keys),2)
        def compare(board, keys):
            return exact_refresh_match(previous,board,{},keys,"2026-12-13",NOW)
        self.assertEqual(compare(refreshed,valid_keys)[1],valid_keys)
        key=next(iter(valid_keys))
        wrong_line=valid_keys-{key}|{(*key[:3],key[3]+1)}
        self.assertIsNone(compare(refreshed,wrong_line))
        self.assertIsNone(compare(refreshed,valid_keys-{key}))
        self.assertIsNone(compare(refreshed,valid_keys|{(*key[:3],key[3]+1)}))
        self.assertIsNone(compare(dict(refreshed, generated_at=previous["generated_at"]),valid_keys))
        self.assertIsNone(compare(dict(refreshed, generated_at=(NOW+dt.timedelta(seconds=1)).isoformat()),valid_keys))

    def test_later_check_preserves_original_pretip_capture(self):
        self.assertEqual(self.keys(now=NOW + dt.timedelta(hours=8)), {self.key})

    def test_missing_or_ambiguous_canonical_fixture_cannot_prove_coverage(self):
        self.assertEqual(self.keys(schedule=[]), set())
        self.assertEqual(self.keys(schedule=[self.game, copy.deepcopy(self.game)]), set())

    def test_matching_id_with_wrong_teams_or_tip_is_not_the_saved_fixture(self):
        for updates in ({"game": "Sacramento Kings @ New Orleans Pelicans"},
                        {"game": "Boston Celtics @ Sacramento Kings"},
                        {"start": "2026-12-14T03:00:00+00:00"}):
            with self.subTest(updates=updates):
                self.assertEqual(self.keys(schedule=[dict(self.game, **updates)]), set())

    def test_provider_tip_may_precede_official_tip_by_known_allowance(self):
        adjusted = dict(self.game, start="2026-12-14T02:05:00+00:00")
        self.assertEqual(self.keys(schedule=[adjusted]), {
            (adjusted["game"], dt.datetime.fromisoformat(adjusted["start"]))})

    def test_invalid_or_future_quote_cannot_pass_capture_check(self):
        for updates in ({"is_standard": False}, {"bookmaker": "other"},
                        {"observed_at": "2026-12-14T02:01:00+00:00", "captured_at": "2026-12-14T02:01:01+00:00"},
                        {"captured_at": "2026-12-14T01:50:00+00:00"},
                        {"line": None}, {"line": True}, {"event_id": "unverified"}):
            with self.subTest(updates=updates):
                board = dict(self.board, quotes=[dict(self.board["quotes"][0], **updates)])
                self.assertEqual(self.keys(board=board), set())

    def test_unproven_legacy_rows_remain_rejected(self):
        row = {"game": self.game["game"], "start": self.game["start"], "line": 3.5,
               "captured_at": "2026-12-14T01:31:00+00:00", "pickem_tier": "standard",
               "standard_line_two_sided_verified": True}
        self.assertEqual(captured_game_keys([row], {}, [self.game], NOW), {self.key})
        for change in ({"standard_line_two_sided_verified": False},
                       {"captured_at": "2026-12-14T02:01:00+00:00"},
                       {"line": float("nan")}, {"pickem_tier": "goblin"}):
            self.assertEqual(captured_game_keys([dict(row, **change)], {}, [self.game], NOW), set())


if __name__ == "__main__":
    unittest.main()
