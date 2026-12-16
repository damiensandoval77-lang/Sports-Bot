from copy import deepcopy
from unittest import TestCase
from iphone_bot.nba_history_identity_repair import repair, needed
from iphone_bot.tests.test_automatic_line_coverage import fixtures, NOW, TIP


class Repair(TestCase):
    def setUp(self):
        self.player=dict(name="Source Player",personId=1234,played="0",status="INACTIVE",
                         notPlayingReason="INACTIVE_INJURY")
        self.box=dict(game=dict(gameStatus=3,gameId="0022600001",gameTimeUTC="2026-11-08T23:00:00Z",
            homeTeam=dict(teamTricode="BOS",players=[self.player]),awayTeam=dict(teamTricode="BKN",players=[])))
        self.row=dict(team="BOS",opponent="BKN",date="2026-11-08",player="Source Player",
                      dnp_final_verified=True,dnp_reason="INACTIVE_INJURY",source="NBA_CDN_FINAL",
                      final_confirmed=True,source_game_id="0022600001")
        self.targets={("sourceplayer","BOS"):"1234"}

    def test_original_confirmed_only_and_idempotent(self):
        old=deepcopy(self.row)
        cache=dict(rows=[self.row])
        self.assertEqual(repair(cache,self.targets,lambda url:self.box),(1,1))
        self.assertEqual(cache["rows"],[{**old,"nba_person_id":"1234"}])
        self.assertEqual(repair(cache,self.targets,lambda url:self.fail("unexpected request")),(0,0))

    def test_mismatch_ambiguity_and_transport_never_change_history(self):
        for change in ({"personId":555},{"name":"Other"},{"notPlayingReason":"OTHER"},
                       {"statistics":{"points":1}}):
            box=deepcopy(self.box)
            box["game"]["homeTeam"]["players"][0].update(change)
            self.assertEqual(repair(dict(rows=[self.row]),self.targets,lambda url:box),(0,1))
        for change in ({"gameStatus":2},{"gameId":"0022600002"},{"gameTimeUTC":"2026-11-10T19:00:00Z"},
                       {"homeTeam":{"teamTricode":"BOS","players":[self.player,self.player]}}):
            box=deepcopy(self.box)
            box["game"].update(change)
            self.assertEqual(repair(dict(rows=[self.row]),self.targets,lambda url:box),(0,1))
        def failed(url):
            raise OSError("unavailable")
        self.assertEqual(repair(dict(rows=[self.row]),self.targets,failed),(0,1))
        self.assertNotIn("nba_person_id",self.row)

    def test_no_lookup_for_unrelated_started_or_ambiguous_players(self):
        board=fixtures()[1]
        hold=dict(game_id="401910098",player="Source Player",team="BOS",player_id="1234",start=TIP.isoformat())
        forecasts=dict(history_exclusions=[hold])
        self.assertEqual(needed(board,forecasts,NOW),self.targets)
        self.assertFalse(needed(board,forecasts,TIP))
        self.assertFalse(needed(board,dict(history_exclusions=[dict(hold,game_id="401910100")]),NOW))
        forecasts["history_exclusions"].append(dict(hold,player_id="1235"))
        self.assertFalse(needed(board,forecasts,NOW))
