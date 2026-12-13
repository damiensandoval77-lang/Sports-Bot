import datetime as dt
import unittest
from copy import deepcopy
from unittest.mock import patch
from iphone_bot.nba_odds_github_collector import once,match,eligible_rows,handoff,quota,read_worker,WORKER_USER_AGENT,NoRedirect

class SharedCollectorTests(unittest.TestCase):
    def setUp(self):
        self.now=dt.datetime(2026,12,13,19,30,tzinfo=dt.timezone.utc)
        self.tip=self.now+dt.timedelta(minutes=30)
        self.event={"id":"a"*32,"sport_key":"basketball_nba","home_team":"Home","away_team":"Away",
                    "commence_time":(self.tip+dt.timedelta(minutes=10)).isoformat()}
        self.fixture={"id":"401910098","home":"Home","away":"Away","start":self.tip.isoformat(),"game_state":"pre"}
        self.schedule={"generated_at":self.now.isoformat(),"coverage_complete":True,"games":[self.fixture]}
        self.health={"paid_provider_calls":"disabled","provider_collection_configured":False,
            "github_handoff":{"enabled":True,"worker_version":"fixture-version",
             "receipt_mode":"github-shared-nba-v1","cron_worker_versions":["asset-build-b","asset-build-a"],
             "cron_disabled_receipts":[(self.now-dt.timedelta(minutes=1)).isoformat(),(self.now-dt.timedelta(minutes=16)).isoformat()]}}
        self.budget={"status":"ok","config":{"collection_enabled":False,"monthly_cap":100,"daily_cap":12},
            "usage":{"month_utc":"2026-12","day_utc":"2026-12-13","used_credits":97,"daily_used":0,
                     "reserved_credits":0,"daily_reserved":0}}
        self.data={**self.event,"bookmakers":[{"key":"prizepicks","markets":[{"key":"player_points",
            "last_update":self.now.isoformat(),"outcomes":[
            {"name":"Over","description":"Player A","point":15.5},
            {"name":"Under","description":"Player A","point":15.5},
            {"name":"Over","description":"Promo","point":12.5,"multiplier":1.2},
            {"name":"Under","description":"Promo","point":12.5,"multiplier":1.2}]}]}]}
        self.state={"schema":1,"attempts":[],"quotes":[]}
        self.calls=[]
        self.commits=[]
    def worker(self,path):
        return self.health if path=="/healthz" else self.budget
    def persist(self,state):
        self.commits.append(deepcopy(state))
    def get(self,path,params,key):
        self.calls.append(path)
        if path=="/events":
            return [self.event],{"x-requests-last":"0","x-requests-used":"97","x-requests-remaining":"403"}
        self.assertEqual(self.commits[-1]["attempts"][-1]["outcome"],"claimed")
        self.assertEqual(params,{"bookmakers":"prizepicks","markets":"player_points"})
        return self.data,{"x-requests-last":"1","x-requests-used":"98","x-requests-remaining":"402"}
    def run_once(self):
        return once("fixture",self.state,self.schedule,self.persist,self.get,self.worker,lambda:self.now)
    def test_same_transport_persists_claim_before_request_and_never_rebuys(self):
        self.assertEqual(self.run_once(),"verified")
        self.assertEqual(len(self.state["quotes"]),1)
        q=self.state["quotes"][0]
        self.assertEqual(q["event_start"],self.tip.isoformat())
        self.assertIsNone(q["hit_estimate"])
        self.assertIsNone(q["grade"])
        self.assertEqual(q["source"],"the_odds_api")
        self.assertEqual(self.run_once(),"no_eligible_pregame_event")
        self.assertEqual(sum(x.endswith("/odds") for x in self.calls),1)
    def test_handoff_fails_closed_without_two_disabled_crons(self):
        self.health["github_handoff"]["cron_disabled_receipts"].pop()
        self.assertEqual(self.run_once(),"worker_handoff_not_verified")
        self.assertEqual(self.calls,[])
    def test_pending_d1_reservation_prevents_handoff(self):
        self.budget["usage"]["reserved_credits"]=1
        self.assertEqual(self.run_once(),"worker_handoff_not_verified")
        self.assertEqual(self.calls,[])
    def test_wrong_handoff_mode_or_missing_cron_versions_prevents_requests(self):
        self.health["github_handoff"]["receipt_mode"]="different-collection-mode"
        self.assertEqual(self.run_once(),"worker_handoff_not_verified")
        self.assertEqual(self.calls,[])
        self.health["github_handoff"]["receipt_mode"]="github-shared-nba-v1"
        self.health["github_handoff"]["cron_worker_versions"]=["asset-build-a"]
        self.assertEqual(self.run_once(),"worker_handoff_not_verified")
        self.assertEqual(self.calls,[])
    def test_existing_budget_not_reset_by_migration(self):
        self.budget["usage"]["used_credits"]=100
        self.assertEqual(self.run_once(),"internal_budget_blocked")
        self.assertEqual(self.calls,[])
    def test_missing_schedule_or_stale_schedule_never_spends(self):
        self.schedule["generated_at"]=(self.now-dt.timedelta(hours=13)).isoformat()
        self.assertEqual(self.run_once(),"trusted_schedule_stale_or_invalid")
        self.assertEqual(self.calls,[])
    def test_failed_durable_claim_never_spends(self):
        def fail(_): raise RuntimeError("fixture commit failed")
        with self.assertRaises(RuntimeError):
            once("fixture",self.state,self.schedule,fail,self.get,self.worker,lambda:self.now)
        self.assertEqual(self.calls,["/events"])
    def test_no_posttip_or_ambiguous_pairs(self):
        self.assertEqual(eligible_rows(self.data,self.event,self.fixture["id"],self.tip,self.tip),[])
        self.data["bookmakers"][0]["markets"][0]["outcomes"].extend([
            {"name":"Over","description":"Player A","point":17.5},
            {"name":"Under","description":"Player A","point":17.5}])
        self.assertEqual(eligible_rows(self.data,self.event,self.fixture["id"],self.tip,self.now),[])
    def test_quota_wrong_plan_or_nonzero_discovery_cost_rejected(self):
        self.assertIsNone(quota({"x-requests-used":"1","x-requests-remaining":"9999","x-requests-last":"0"}))
        self.assertIsNone(quota({"x-requests-used":"1","x-requests-remaining":"499","x-requests-last":"1"}))
    def test_ambiguous_schedule_fails(self):
        self.schedule["games"].append({**self.fixture,"id":"401910099"})
        self.assertEqual(match([self.event],self.schedule,self.now,[]),[])
    def test_worker_read_identifies_application_without_changing_provider_transport(self):
        with patch("iphone_bot.nba_odds_github_collector.build_opener") as opener:
            response=opener.return_value.open.return_value.__enter__.return_value
            response.read.return_value=b'{"paid_provider_calls":"disabled"}'
            self.assertEqual(read_worker("/healthz"),{"paid_provider_calls":"disabled"})
            self.assertIsInstance(opener.call_args.args[0],NoRedirect)
            args,kwargs=opener.return_value.open.call_args
            req=args[0]
            self.assertEqual(req.full_url,"https://dames-picks-staging.damiensandoval77.workers.dev/healthz")
            self.assertEqual(req.get_header("User-agent"),WORKER_USER_AGENT)
            self.assertEqual(req.get_header("Accept"),"application/json")
            self.assertEqual(req.get_header("Cache-control"),"no-cache")
            self.assertEqual(kwargs["timeout"],15)
            response.read.assert_called_once_with(250_001)
    def test_clippers_exact_alias_matches_but_lakers_and_ambiguous_aliases_do_not(self):
        self.event.update(home_team="San Antonio Spurs",away_team="Los Angeles Clippers")
        self.fixture.update(home="San Antonio Spurs",away="LA Clippers")
        self.assertEqual(len(match([self.event],self.schedule,self.now,[])),1)
        self.assertEqual(match([{**self.event,"away_team":"Los Angeles Lakers"}],self.schedule,self.now,[]),[])
        self.schedule["games"].append({**self.fixture,"id":"401910099","away":"Los Angeles Clippers"})
        self.assertEqual(match([self.event],self.schedule,self.now,[]),[])

if __name__=="__main__":
    unittest.main()
