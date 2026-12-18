"""No network, credentials, pricing, or wall clock dependence."""

from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from learning import feeds, nba, nfl, policy, pipeline as lab
from learning.feeds import dt, stamp

NOW = stamp("2026-12-15T11:00:00Z")
TIP = (NOW + dt.timedelta(hours=6)).isoformat()
LATER = NOW + dt.timedelta(days=1)


def fixture():
    return dict(
        game="g",
        fixture="a @ b",
        start=TIP,
        sport="NBA",
        team="ABC",
        pid="12",
        stat="PTS",
        capture=(NOW - dt.timedelta(minutes=5)).isoformat(),
        saved=NOW.isoformat(),
        models=dict(A=11.0, B=12.0, C=10.0, D=9.0, E=11.0),
        line=9.5,
        side=1,
        reasons=[],
        p=0.62,
        cohort="v1|NBA PTS|A",
    )


def history():
    return [
        dict(
            game=str(i),
            start=(NOW - dt.timedelta(days=40 - i)).isoformat(),
            actual=10.0,
            p=0.89,
            win=int(j % 2 == 0),
            models=dict(A=14.0, B=10.0, C=15.0, D=12.0, E=11.0),
        )
        for i in range(40)
        for j in range(10)
    ]


class PolicyTests(unittest.TestCase):
    def test_never_split_same_start(self):
        rows = history()
        train, test = policy.split(rows)
        self.assertLess(max(r["start"] for r in train), min(r["start"] for r in test))
        for r in rows:
            r["start"] = TIP
        self.assertFalse(policy.split(rows)[1])

    def test_promotion_and_override(self):
        rows = history()
        self.assertEqual(policy.select(rows)["selected"], "B")
        self.assertEqual(policy.select(rows, False)["selected"], "A")
        self.assertEqual(policy.select(rows[:120])["selected"], "A")
        for r in rows[-40:]:
            r["models"]["B"] = 20
        self.assertEqual(policy.select(rows)["selected"], "A")

    def test_rollback_recent_drop(self):
        rows = history()
        for r in rows[-40:]:
            r["models"]["B"] = 14.1
        self.assertEqual(policy.select(rows)["selected"], "A")

    def test_cohort_calibration(self):
        rows = history()
        self.assertIsNone(policy.calibration(rows[:40])[1])
        report, apply = policy.calibration(rows)
        self.assertTrue(report["validated"])
        self.assertLess(apply(0.89), 0.6)
        self.assertIsNone(apply(0.4))
        for r in rows[-100:]:
            r["win"] = 1
        self.assertIsNone(policy.calibration(rows)[1])

    def test_bounded_error_correction(self):
        x, s, c = policy.learn([5] * 4, policy.DEFAULT, [1] * 50, [99999] * 9)
        self.assertLessEqual(s, 0.35 * c)
        self.assertGreater(x["E"], 5)
        self.assertEqual(x["A"], 5)
        with self.assertRaises(ValueError):
            policy.learn([1, 2, 3, float("nan")], policy.DEFAULT, [], [])

    def test_pass_and_push(self):
        q = fixture()
        mods = dict.fromkeys("ABCDE", 11.0)

        def verdict(f):
            return policy.assess(q, NOW, dict(flags=[]), mods, "A", [0] * 100, 1, f)

        self.assertIn("calibration pending", verdict(None)["reasons"])
        self.assertEqual(verdict(lambda x: 0.61)["reasons"], [])
        mods["C"] = 5.0
        self.assertIn("model disagreement", verdict(lambda x: 0.62)["reasons"])
        q["capture"] = (NOW - dt.timedelta(hours=3)).isoformat()
        self.assertIn("old line", verdict(None)["reasons"])
        self.assertEqual(
            policy.compare([dict(q, actual=q["line"])])["filtered"]["pushes"], 1
        )


class FreezeTests(unittest.TestCase):
    def test_duplicate_movement_and_regrade(self):
        q = fixture()
        s = {}
        lab.record(s, q)
        self.assertEqual(lab.record(s, q)["snapshots"], 1)
        q2 = dict(q, capture=NOW.isoformat(), line=11.5)
        self.assertEqual(lab.record(s, q2)["delta"], 2)
        self.assertEqual(next(iter(s.values()))["first"]["line"], 9.5)
        with self.assertRaises(ValueError):
            lab.record(s, q)
        with TemporaryDirectory() as d:
            lab.persist(s, Path(d))
            self.assertEqual(lab.restore(LATER, Path(d)), s)
        for _ in range(2):
            cohorts = defaultdict(list)
            rows, lines, c = lab.settle(s, {lab.key(q): 10}, cohorts, LATER)
            self.assertEqual(len(rows["NBA PTS"]), 1)
            self.assertEqual(len(lines["NBA PTS"]), 1)
            self.assertEqual(cohorts[q["cohort"]][0]["win"], 1)

    def test_absence_mismatch_and_pending(self):
        q = fixture()
        s = {}
        lab.record(s, q)

        def check(v):
            return lab.settle(s, v, defaultdict(list), LATER)[2]

        for key in ("team", "pid", "stat", "fixture", "start"):
            other = dict(q)
            other[key] = LATER.isoformat() if key == "start" else "wrong"
            self.assertEqual(check({lab.key(other): 10})["overdue"], 1)
        self.assertEqual(check({lab.key(q): "excluded"})["excluded"], 1)
        self.assertFalse(check({})["settled"])

    def test_no_late_or_future_freeze(self):
        for change in (
            dict(saved=TIP),
            dict(capture=TIP),
            dict(provider_start=NOW.isoformat()),
        ):
            s = {}
            lab.record(s, dict(fixture(), **change))
            with self.assertRaises(ValueError):
                lab.settle(s, {}, defaultdict(list), LATER)

    def test_forecast_and_quote_one_sample(self):
        s = {}
        q = fixture()
        self.assertIsNone(lab.record(s, dict(q, line=None)))
        lab.record(s, q)
        self.assertEqual(len(s), 1)
        self.assertEqual(
            len(
                lab.settle(s, {lab.key(q): 12}, defaultdict(list), LATER)[0]["NBA PTS"]
            ),
            1,
        )

    def test_future_clock_freeze_is_rejected_even_before_an_upcoming_game(self):
        for changes in (
            dict(saved=(NOW + dt.timedelta(minutes=1)).isoformat()),
            dict(capture=(NOW + dt.timedelta(minutes=1)).isoformat(),
                 saved=(NOW + dt.timedelta(minutes=2)).isoformat()),
        ):
            store = {}
            lab.record(store, dict(fixture(), **changes))
            with self.assertRaisesRegex(ValueError, "invalid pregame freeze"):
                lab.settle(store, {}, defaultdict(list), NOW)


class FeatureTests(unittest.TestCase):
    def test_stale_and_future(self):
        for delta in (-51, 2):
            data = dict(observed=(NOW + dt.timedelta(hours=delta)).isoformat(), data={})
            self.assertIsNone(nba.build_context(NOW, dict(hoops=data)))
            self.assertIsNone(nfl.history(dict(football=data), {}, NOW))

    def test_measured_absence_split(self):
        rows = [dict(roster={"A"}, PTS=10, m=20), dict(roster=set(), PTS=16, m=20)] * 4
        shift, n = nba.split_effect(rows, {"A", "B"}, "PTS")
        self.assertEqual(n, 1)
        self.assertAlmostEqual(shift, 0.1)

    def test_route_source(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "routes.csv"
            self.assertFalse(nfl.routes(path, {}, NOW))
            path.write_text(
                "team,player_id,game_id,observed_at,source,routes,dropbacks\nSEA,123,g,2026-12-14T02:00:00Z,export,32,40\nSEA,456,g,2026-12-14T02:00:00Z,export,43,40\n"
            )
            games = {
                "g": dict(
                    status="final",
                    home="SEA",
                    away="PHI",
                    kickoff_utc="2026-12-13T19:00:00Z",
                )
            }
            self.assertEqual(
                nfl.routes(path, games, NOW), {("g", "SEA", "123"): (32, 40)}
            )

    def test_scripts_repeatable_and_markets_distinct(self):
        rows = [dict(fg_att=2, fg_made=2, pat_made=3, long_rec=30, receptions=4)] * 6

        def run(kind):
            return nfl.scenario(rows, 1, [dict(passes=35, runs=26)], kind, 1, "test")

        k = run("Kicking Points")
        self.assertEqual(k, run("Kicking Points"))
        self.assertEqual(k, [3 * x + 3 for x in run("FG Made")])
        self.assertEqual(set(run("Longest Reception")), {30})

    def test_actual_quote_checks(self):
        board = feeds.read(feeds.DOCS / "nba_odds_github_board.json")
        for q in board["quotes"]:
            self.assertFalse(lab.valid_comparison(q, stamp(q["event_start"])))

    def test_current_history_is_internally_consistent(self):
        games = {
            r["game_id"]: r
            for r in feeds.read(nfl.NFLDIR / "schedule_2026.json")["games"]
        }
        final, prior, _, _ = lab.labels(games, {}, stamp("2027-09-01T00:00:00Z"))
        self.assertGreater(len(prior["NBA PTS"]), 1000)
        self.assertGreater(len(prior["NFL REC_YDS"]), 100)
        self.assertIn("excluded", final.values())


class RotationTests(unittest.TestCase):
    def test_minutes_are_not_counted_once_per_stat_or_across_games(self):
        forecasts = {}
        for g in ("1", "2"):
            for i in range(12 if g == "1" else 7):
                for stat in ("PTS", "PRA"):
                    q = dict(sport="NBA", team="A", game=g, pid=str(i), stat=stat)
                    ctx = dict(
                        close_minutes=30.0,
                        blowout_minutes=25.0,
                        minutes=29.0,
                        blowout_frequency=0.2,
                        starter=0.8 if i < 5 else 0.1,
                        appearance_rate=0.95,
                    )
                    forecasts[g, i, stat] = (q, ([1.0, 1.0, 1.0, 29.0], ctx))
        nba.allocate(forecasts)
        for scenario in ("close_minutes", "blowout_minutes", "minutes"):
            self.assertLessEqual(
                sum(forecasts["1", i, "PTS"][1][1][scenario] for i in range(12)),
                240.001,
            )
            self.assertEqual(
                forecasts["1", 3, "PTS"][1][1][scenario],
                forecasts["1", 3, "PRA"][1][1][scenario],
            )
        self.assertEqual(forecasts["2", 2, "PTS"][1][1]["minutes"], 29.0)
        self.assertLess(forecasts["1", 3, "PTS"][1][0][3], 29.0)
        self.assertEqual(forecasts["1", 3, "PTS"][1][0][0], 1.0)

    def test_miss_diagnostics_only_use_sufficient_slices(self):
        rows = [
            dict(
                fixture(),
                actual=10,
                chosen="A",
                context=dict(flags=["availability"], starter=0.6),
            )
        ] * 10
        self.assertEqual(policy.breakdown(rows)["starter"]["average_miss"], -1.0)
        self.assertFalse(policy.breakdown(rows[:9]))

    def test_verified_void_is_excluded_from_error_history(self):
        games = {
            r["game_id"]: r
            for r in feeds.read(nfl.NFLDIR / "schedule_2026.json")["games"]
        }
        final, _, _, _ = lab.labels(games, {}, stamp("2027-09-01T00:00:00Z"))
        k = (
            "NFL",
            "2026_09_BUF_MIN",
            stamp(games["2026_09_BUF_MIN"]["kickoff_utc"]),
            "BUF",
            "00-0041443",
            "REC",
        )
        self.assertEqual(final[k], "excluded")
        self.assertEqual(final[(*k[:-1], "Longest Reception")], "excluded")

    def test_live_holdout_excludes_future(self):
        games = (
            feeds.read(feeds.CACHE / "feeds.json", {}).get("hoops", {}).get("data", {})
        )
        if len(games) < 100:
            self.skipTest("Needs public completed-game history")
        latest = max(stamp(g["start"]) for g in games.values())
        players, teams, model, score = nba.fit_minutes(games, latest)
        self.assertGreater(score["samples"], 100)
        self.assertTrue(
            all(
                p["t"] + dt.timedelta(hours=6) < latest
                for records in players.values()
                for p in records
            )
        )

    def test_only_verified_real_snapshots(self):
        path = feeds.CACHE / "frozen_v2"
        for day in sorted(path.glob("*.json"))[-7:]:
            data = feeds.read(day)
            for uid, entry in data.items():
                self.assertEqual(lab.identity(entry["first"]), uid)
                self.assertTrue(
                    all(
                        stamp(r["capture"]) <= stamp(r["saved"]) < stamp(r["start"])
                        for r in [entry["first"]] + entry["quotes"]
                    )
                )
                self.assertEqual(
                    len({r["capture"] for r in entry["quotes"]}), len(entry["quotes"])
                )

class NFLCalibrationSelectionTests(unittest.TestCase):
    def test_first_eligible_order_independent_and_legacy_cannot_mask(self):
        key=("NFL","g",stamp(TIP),"A","p","REC")
        earlier={"capture":NOW.isoformat(),"market":"REC","model":"m","game":"g",
                 "p":0.6,"win":1,"evidence_cohort":"event_attested/training_support_attested"}
        later=dict(earlier,capture=(NOW+dt.timedelta(minutes=1)).isoformat(),p=0.8,win=0)
        unsupported=dict(earlier,evidence_cohort="event_attested/legacy_training_support_unknown")
        for seq in ([unsupported,later,earlier],[earlier,later,unsupported]):
            selected={}
            for row in seq:
                lab.select_nfl_calibration(selected,key,row,TIP)
            self.assertEqual(lab.nfl_calibration_cohorts(selected)["NFL REC|m"],[dict(earlier,start=TIP)])
        selected={}
        for row in (earlier,dict(earlier,p=0.7),later):
            lab.select_nfl_calibration(selected,key,row,TIP)
        self.assertFalse(lab.nfl_calibration_cohorts(selected))
        with self.assertRaises(ValueError):
            lab.select_nfl_calibration({},key,dict(earlier,capture=TIP),TIP)
