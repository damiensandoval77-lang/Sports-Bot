import unittest
from learning import receiver, nfl
from learning.feeds import dt, stamp
from tempfile import TemporaryDirectory
from pathlib import Path

NOW = stamp("2026-12-15T14:00:00Z")
OFFER = dict(
    team="SEA", pid="123", start="2026-12-20T18:00:00Z", game="2026_15_SEA_PHI"
)


def games():
    return [
        dict(
            game=f"2026_{i:02}_SEA_PHI",
            team="SEA",
            id="123",
            kick=(NOW - dt.timedelta(days=7 * (15 - i))).isoformat(),
            targets=t,
            team_targets=30,
            receiving_yards=t * 10,
            receptions=t // 2,
            receiving_air_yards=t * 9,
            team_air=260,
            receiving_yards_after_catch=2 * t,
            receiving_epa=t * 0.4,
        )
        for i, t in enumerate([2, 4, 6, 8, 10], 10)
    ]


class ReceiverWindow(unittest.TestCase):
    def test_pooled_opportunities_not_route_substitutes(self):
        p = receiver.compare(games(), OFFER, NOW, stamp)
        self.assertEqual(p["last3"]["targets_per_game"], 8)
        self.assertEqual(p["last5"]["targets_per_game"], 6)
        self.assertEqual(p["change_vs_5"]["targets_per_game"], 2)
        self.assertAlmostEqual(p["target_based_yards"], 80, places=2)
        self.assertNotIn("yards_per_route_run", p["last5"])
        self.assertNotIn("route_based_yards", p)

    def test_route_availability_and_partial_windows(self):
        h = [
            dict(r, route_at=NOW - dt.timedelta(hours=1), routes=20, dropbacks=40)
            for r in games()
        ]
        p = receiver.compare(h, OFFER, NOW, stamp)
        self.assertEqual(p["last5"]["yards_per_route_run"], 3)
        self.assertEqual(p["last3"]["yards_per_route_run"], 4)
        self.assertEqual(p["last3"]["targets_per_route"], 0.4)
        self.assertEqual(p["route_based_yards"], 80)
        h[-1]["route_at"] = NOW + dt.timedelta(minutes=1)
        self.assertNotIn("route_based_yards", receiver.compare(h, OFFER, NOW, stamp))
        h[-1]["route_at"] = NOW - dt.timedelta(hours=1)
        h[-1]["routes"] = 2
        self.assertNotIn("route_based_yards", receiver.compare(h, OFFER, NOW, stamp))

    def test_identity_cutoff_duplicates_and_missing_inputs(self):
        for change in (
            dict(team="PHI"),
            dict(id="9"),
            dict(game="2025_14_SEA_PHI"),
            dict(game=OFFER["game"]),
            dict(kick=NOW.isoformat()),
        ):
            h = games()
            h[-1].update(change)
            self.assertIsNone(receiver.compare(h, OFFER, NOW, stamp))
        h = games()
        self.assertIsNone(receiver.compare(h + h[-1:], OFFER, NOW, stamp))
        h[0].pop("team_targets")
        self.assertNotIn("target_based_yards", receiver.compare(h, OFFER, NOW, stamp))

    def test_full_team_includes_uncommon_positions(self):
        game = "2026_14_SEA_PHI"
        sched = {game: dict(home="PHI", away="SEA", season=2026, week=14)}
        rows = [
            dict(
                team="SEA",
                game_id=game,
                season_type="REG",
                player_id=str(i),
                opponent_team="PHI",
                week="14",
                season="2026",
                targets="2",
                receiving_air_yards="14",
                receiving_epa="1",
                position=pos,
            )
            for i, pos in enumerate(["WR", "OT"])
        ]
        self.assertEqual(
            receiver.enrich(rows, sched)[0][game, "SEA"]["team_targets"], 4
        )
        self.assertFalse(receiver.enrich(rows + rows[:1], sched)[0])
        rows[1]["player_id"] = ""
        self.assertFalse(receiver.enrich(rows, sched)[0])

    def test_weekly_research_csv_compatibility(self):
        with TemporaryDirectory() as d:
            p = Path(d) / "route.csv"
            p.write_text(
                "game_id,team,player_id,routes,team_dropbacks,available_at_utc\ng,SEA,123,28,39,2026-12-14T17:00:00Z\n"
            )
            times = {}
            self.assertEqual(
                nfl.routes(
                    p,
                    {
                        "g": dict(
                            status="final",
                            home="SEA",
                            away="PHI",
                            kickoff_utc="2026-12-13T19:00:00Z",
                        )
                    },
                    NOW,
                    times,
                ),
                {("g", "SEA", "123"): (28, 39)},
            )
            self.assertEqual(times["g", "SEA", "123"], stamp("2026-12-14T17:00:00Z"))
