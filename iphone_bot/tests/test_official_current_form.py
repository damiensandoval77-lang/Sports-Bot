import copy
import unittest

from iphone_bot.fetch_current_form import reconcile_official_form


class OfficialCurrentFormTests(unittest.TestCase):
    def setUp(self):
        self.game = dict(id="1629731", player="Dean Wade", team="PHI", opponent="MIA",
                         date="2026-11-25", PTS=5, REB=4, AST=0, PRA=9, MIN=26,
                         OREB=1, DREB=3)
        self.final = dict(nba_person_id="1629731", player="Dean Wade", team="PHI", opponent="MIA",
                          date="2026-11-25", source="NBA_CDN_FINAL", source_game_id="0022600055",
                          final_confirmed=True, PTS=5, REB=5, AST=0, PRA=10, MIN=26.2167)

    def run_case(self, rows):
        game=copy.deepcopy(self.game)
        evidence=reconcile_official_form([game],dict(version=1,rows=rows))
        return game,evidence

    def test_official_correction_preserves_original_participation(self):
        game,evidence=self.run_case([self.final])
        self.assertEqual((game["REB"],game["PRA"],game["MIN"]),(5,10,26))
        self.assertIsNone(game["OREB"])
        self.assertIsNone(game["DREB"])
        self.assertEqual(evidence[0]["before"]["REB"],4)
        self.assertEqual(evidence[0]["official"]["REB"],5)
        self.assertEqual(evidence[0]["official_game_id"],"0022600055")
        self.assertEqual(game["date"],self.game["date"])
        self.assertEqual(self.final["REB"],5)
        self.assertEqual(reconcile_official_form([game],dict(version=1,rows=[self.final])),[])

    def test_bad_or_ambiguous_source_cannot_change_stats(self):
        cases=[[],[self.final,dict(self.final,REB=6,PRA=11)]]
        for change in (dict(nba_person_id="333"),dict(player="Someone Else"),dict(team="BOS"),
                       dict(opponent="DET"),dict(date="2026-11-24"),dict(final_confirmed=False),
                       dict(dnp_final_verified=True,dnp_reason="Inactive"),dict(source="ESPN_FINAL"),
                       dict(REB=6),dict(MIN=0)):
            cases.append([dict(self.final,**change)])
        for rows in cases:
            with self.subTest(rows=rows):
                game,evidence=self.run_case(rows)
                self.assertEqual(game,self.game)
                self.assertEqual(evidence,[])

    def test_missing_cache_does_not_invent_corrections(self):
        for cache in ({},None,dict(version=2,rows=[self.final])):
            self.assertEqual(reconcile_official_form([self.game],cache),[])
