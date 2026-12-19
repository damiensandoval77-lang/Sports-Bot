"""Daily ranking policy regression; synthetic records never become real picks."""
import copy
import datetime as dt
import unittest

from iphone_bot import hit_rate_daily as daily
from iphone_bot import hit_rate_selection as policy
from iphone_bot.tests.test_goblin_hit_rate_selection import record

NOW=dt.datetime(2026,12,19,22,tzinfo=dt.timezone.utc)
START="2026-12-19T23:00:00Z"
DAY="2026-12-19"


def schedule():
    return dict(coverage_complete=True,dates_eastern=[DAY],generated_at=NOW.isoformat(),
                games=[dict(id="401910145",start=START,game_state="pre",date_eastern=DAY)])


def pair(player, stat, bp, gp):
    b=record("standard",bp,player_id=str(player),stat=stat,team="POR")
    g=record("goblin",gp,8.5,player_id=str(player),stat=stat,team="POR")
    return policy.key(b["candidate"]),b,policy.select(b,[g])


def fake_settle(r):
    return {"status":"win" if r["candidate"]["tier"]=="goblin" else "loss"}


class DailyRankingTests(unittest.TestCase):
    def test_standard_and_goblin_compare_on_same_snapshot(self):
        records=[pair("1","PTS",.80,.90),pair("1","REB",.95,.60),
                 pair("2","AST",.83,.85),pair("3","PRA",.72,.91)]
        ledger={}
        report=daily.build(ledger,records,schedule(),NOW,fake_settle,policy.summarize)
        self.assertEqual(report["frozen_days"],1)
        frozen=ledger["daily_rank_trials"][0]
        self.assertEqual(len(frozen["pool"]),4)
        self.assertEqual(frozen["ranks"]["combined"][0],records[1][0])
        self.assertEqual(len(frozen["ranks"]["combined"]),3)
        self.assertEqual(frozen["ranks"]["standard"][1],records[2][0])
        self.assertEqual(report["top"]["3"]["combined"]["wins"],2)
        self.assertEqual(report["top"]["3"]["paired_standard"]["losses"],3)
        self.assertEqual(report["top"]["5"]["combined"]["records"],0)
        self.assertEqual(report["top"]["5"]["combined"]["insufficient_size_days"],1)
        self.assertEqual(report["days"][0]["top"]["5"]["combined"]["available"],3)

    def test_no_after_tip_or_partial_schedule(self):
        records=[pair("1","PTS",.8,.9)]
        for now,sch in [(NOW+dt.timedelta(hours=2),schedule()),(NOW,{**schedule(),"coverage_complete":False}),
                        (NOW,{**schedule(),"dates_eastern":[]}),
                        (NOW,{**schedule(),"games":[*schedule()["games"],dict(id="earlier",start="2026-12-19T21:00:00Z",game_state="final",date_eastern=DAY)]})]:
            ledger={}
            report=daily.build(ledger,records,sch,now,fake_settle,policy.summarize)
            self.assertEqual(report["frozen_days"],0)
            self.assertNotIn("daily_rank_trials",ledger)

    def test_freeze_is_immutable_and_settlement_recomputed(self):
        ledger={}
        records=[pair("1","PTS",.8,.9)]
        p=daily.build(ledger,records,schedule(),NOW,lambda r:{"status":"pending"},policy.summarize)
        self.assertEqual(p["top"]["1"]["combined"]["pending"],1)
        frozen=copy.deepcopy(ledger["daily_rank_trials"])
        p=daily.build(ledger,[pair("2","PTS",.99,1)],schedule(),NOW+dt.timedelta(minutes=5),fake_settle,policy.summarize)
        self.assertEqual(ledger["daily_rank_trials"],frozen)
        self.assertEqual(p["top"]["1"]["combined"]["wins"],1)
        ledger["daily_rank_trials"][0]["pool"][0]["baseline"]["line"]=1
        with self.assertRaises(ValueError):
            daily.build(ledger,[],schedule(),NOW,fake_settle,policy.summarize)

    def test_below_threshold_is_not_forced_to_fill(self):
        ledger={}
        p=daily.build(ledger,[pair("1","AST",.6,.64)],schedule(),NOW,fake_settle,policy.summarize)
        self.assertEqual(p["frozen_days"],1)
        self.assertEqual(p["top"]["1"]["combined"]["records"],0)
        self.assertEqual(p["top"]["1"]["combined"]["insufficient_size_days"],1)

    def test_publisher_integration_with_same_actual(self):
        from iphone_bot.tests.test_goblin_candidates import GoblinTests
        f=GoblinTests()
        f.setUp()
        f.m.schedule["dates_eastern"]=["2026-12-13"]
        f.a["line_score"]=.5
        standard=copy.deepcopy(f.fixture.row)
        standard["id"]="1003"
        standard["attributes"].update(odds_type="standard",allowed_wager_types="under_or_over",line_score=10.5)
        f.fixture.body["data"].append(standard)
        board=f.board()
        r,l=f.build(board=board)
        daily_report=r["hit_rate_selection"]["daily_ranks"]
        self.assertEqual(daily_report["frozen_days"],1)
        self.assertEqual(daily_report["top"]["1"]["combined"]["pending"],1)
        r,new=f.build(l,board=board,now=f.now+dt.timedelta(hours=4),finals=[f.final(11)])
        self.assertEqual(new["daily_rank_trials"],l["daily_rank_trials"])
        self.assertEqual(r["hit_rate_selection"]["daily_ranks"]["top"]["1"]["combined"]["wins"],1)
        self.assertEqual(r["hit_rate_selection"]["daily_ranks"]["top"]["1"]["paired_standard"]["losses"],1)
