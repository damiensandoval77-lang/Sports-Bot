import datetime as dt
import io
import json
import unittest
import tempfile
from contextlib import redirect_stdout
from copy import deepcopy
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch
from iphone_bot import nba_odds_github_collector as collector
from iphone_bot.nba_market_projection_join import attach_published_models
from iphone_bot.nba_odds_github_collector import once,match,eligible_rows,handoff,quota,read_worker,WORKER_USER_AGENT,NoRedirect,observe_handoff,observe_quota,credit_upper_bounds,allocate_markets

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
             "receipt_mode":"github-shared-nba-v1","credit_caps":{"monthly":450,"daily":12}}}
        self.legacy={"status":"verified_cutover_budget","source":"cloudflare_d1_audit",
            "observed_at":(self.now-dt.timedelta(hours=1)).isoformat(),
            "evidence_url":"https://github.com/damiensandoval77-lang/Sports-Bot/actions/runs/1",
            "month_utc":"2026-12","day_utc":"2026-12-09","used_credits":97,"daily_used":4,
            "reserved_credits":0,"daily_reserved":0}
        self.data={**self.event,"bookmakers":[{"key":"prizepicks","markets":[{"key":"player_points",
            "last_update":self.now.isoformat(),"outcomes":[
            {"name":"Over","description":"Player A","point":15.5},
            {"name":"Under","description":"Player A","point":15.5},
            {"name":"Over","description":"Promo","point":12.5,"multiplier":1.2},
            {"name":"Under","description":"Promo","point":12.5,"multiplier":1.2}]}]}]}
        self.state={"schema":1,"attempts":[],"quotes":[],"legacy_budget":self.legacy,
            "handoff_observation":{"method":"http_disabled_observations","mode":"github-shared-nba-v1",
                "first_observed_at":(self.now-dt.timedelta(minutes=21)).isoformat(),
                "last_observed_at":(self.now-dt.timedelta(minutes=1)).isoformat(),
                "credit_caps":{"monthly":450,"daily":12},
                "first_worker_version":"first-disabled-version"}}
        self.used=1
        self.calls=[]
        self.commits=[]
    def worker(self,path):
        self.assertEqual(path,"/healthz","The shared collector must not depend on D1 reads")
        return self.health
    def persist(self,state):
        self.commits.append(deepcopy(state))
    def get(self,path,params,key):
        self.calls.append(path)
        if path=="/events":
            return [self.event],{"x-requests-last":"0","x-requests-used":str(self.used),"x-requests-remaining":str(500-self.used)}
        self.assertEqual(self.commits[-1]["attempts"][-1]["outcome"],"claimed")
        claim=self.commits[-1]["attempts"][-1]
        self.assertEqual(params,{"bookmakers":",".join(collector.BOOKMAKERS),
            "markets":",".join(claim["requested_markets"]),"oddsFormat":"american"})
        self.assertEqual(claim["maximum_reserved"],len(claim["requested_markets"]))
        self.used+=1
        return self.data,{"x-requests-last":"1","x-requests-used":str(self.used),"x-requests-remaining":str(500-self.used)}
    def run_once(self):
        return once("fixture",self.state,self.schedule,self.persist,self.get,self.worker,lambda:self.now)
    def test_dec13_missed_windows_survive_one_dropped_wake(self):
        # Replay observed UTC checkpoints against synthetic available offers.
        # This verifies eligibility without asserting historical market supply.
        for away,home,gid,h,m,tip in [
            ("Toronto Raptors","Oklahoma City Thunder","401910099",19,47,"20:30"),
            ("Houston Rockets","Chicago Bulls","401910101",21,34,"23:00")]:
            with self.subTest(game=gid):
                self.setUp()
                self.now=self.now.replace(hour=h,minute=m)
                self.tip=dt.datetime.fromisoformat("2026-12-13T"+tip+":00+00:00")
                self.state["handoff_observation"].update(
                    first_observed_at=(self.now-45*collector.MIN).isoformat(),
                    last_observed_at=(self.now-30*collector.MIN).isoformat())
                self.fixture.update(id=gid,start=self.tip.isoformat(),home=home,away=away)
                self.schedule["generated_at"]=self.now.isoformat()
                for obj in (self.event,self.data):
                    obj.update(home_team=home,away_team=away,commence_time=self.tip.isoformat())
                self.data["bookmakers"][0]["markets"][0]["last_update"]=self.now.isoformat()
                self.assertEqual(self.run_once(),"verified")
                self.assertEqual(self.state["quotes"][0]["canonical_game_id"],gid)
                self.now+=30*collector.MIN
                self.assertEqual(self.run_once(),"no_eligible_pregame_event")
                self.assertEqual(sum(p.endswith("/odds") for p in self.calls),1)
    def early_then_late(self):
        self.tip=self.now+dt.timedelta(hours=3)
        self.fixture["start"]=self.tip.isoformat()
        for obj in (self.event,self.data):
            obj["commence_time"]=self.tip.isoformat()
        self.assertEqual(self.run_once(),"verified")
        self.now=self.tip-46*collector.MIN
        self.state["handoff_observation"]["last_observed_at"]=self.now.isoformat()
        self.assertEqual(self.run_once(),"no_eligible_pregame_event")
        self.now+=collector.MIN
        self.data["bookmakers"][0]["markets"][0]["last_update"]=self.now.isoformat()

    def test_one_late_refresh_moved_and_new_lines_keep_previous_unreturned_rows(self):
        self.early_then_late()
        original=deepcopy(self.state["quotes"][0])
        market=self.data["bookmakers"][0]["markets"][0]
        market["outcomes"]=[dict(name=s,description="Second Player",point=6.5) for s in ("Over","Under")]
        self.assertEqual(self.run_once(),"verified")
        self.assertTrue(self.commits[-2]["attempts"][-1]["late_refresh"])
        self.assertEqual(self.state["attempts"][-1]["source_pairs_by_market"]["player_points"],1)
        self.assertEqual(self.state["quotes"][0],original)
        self.assertEqual(self.state["quotes"][1]["player"],"Second Player")
        self.assertEqual(self.run_once(),"no_eligible_pregame_event")
        self.assertEqual(len(self.state["attempts"]),2)
        new=dict(original,line=17.5,observed_at=self.now.isoformat(),captured_at=self.now.isoformat())
        self.assertEqual(collector.merge_snapshot([original],[new],self.now),[new])
        self.assertEqual(collector.merge_snapshot([new],[original],self.now),[new])

    def test_empty_or_failed_late_capture_never_erases_board_or_repeats(self):
        for mode in ("empty","transport"):
            self.setUp()
            self.early_then_late()
            original=deepcopy(self.state["quotes"])
            if mode=="empty":
                self.data["bookmakers"]=[]
                self.assertEqual(self.run_once(),"no_verified_rows")
            else:
                real=self.get
                def fail(path,*args):
                    if path.endswith("/odds"): raise OSError()
                    return real(path,*args)
                self.get=fail
                self.assertEqual(self.run_once(),"transport_or_payload_OSError")
            self.assertEqual(self.run_once(),"no_eligible_pregame_event")
            self.assertEqual(self.state["quotes"],original)

    def test_refresh_reserves_first_pass_and_refuses_changed_event_or_uncertain_cost(self):
        self.early_then_late()
        self.used=11
        self.schedule["games"].append(dict(self.fixture,id="401910099",home="Later"))
        self.assertEqual(self.run_once(),"internal_budget_blocked")
        self.assertEqual(len(self.state["attempts"]),1)
        self.schedule["games"].pop()
        self.event["id"]="b"*32
        self.assertEqual(self.run_once(),"no_eligible_pregame_event")
        self.event["id"]="a"*32
        prior=self.state["attempts"][0]
        prior.pop("credits")
        self.assertEqual(self.run_once(),"no_eligible_pregame_event")
        prior["credits"]=1
        self.data["bookmakers"][0]["markets"][0]["key"]="player_rebounds"
        self.assertEqual(self.run_once(),"verified")
        self.assertEqual(self.state["attempts"][-1]["requested_markets"],["player_rebounds"])
        self.assertEqual(self.state["credit_upper_bounds"]["daily"],12)

    def test_claim_checkpoint_publishes_full_reserved_upper_bounds_before_transport(self):
        def interrupted_after_claim(state):
            self.persist(state)
            if state["attempts"]:
                raise RuntimeError("fixture canceled after durable claim")
        with self.assertRaisesRegex(RuntimeError,"fixture canceled"):
            once("fixture",self.state,self.schedule,interrupted_after_claim,self.get,self.worker,lambda:self.now)
        saved=self.commits[-1]
        claim=saved["attempts"][-1]
        self.assertNotIn("credits",claim)
        self.assertEqual(claim["outcome"],"claimed")
        expected=collector.credit_upper_bounds(saved,self.used,self.now)
        self.assertEqual((saved["credit_upper_bounds"]["monthly"],saved["credit_upper_bounds"]["daily"]),expected)
        self.assertEqual(expected,(self.legacy["used_credits"]+self.used+claim["maximum_reserved"],
                                   self.used+claim["maximum_reserved"]))
        self.assertEqual(self.calls,["/events"])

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
    def test_malformed_local_model_files_never_discard_paid_valid_quotes(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/"docs").mkdir()
            for filename,payload in (("ai_projection_fallback.json",'{"status":"PREGAME_PROJECTIONS_NO_LINES","predictions":null}'),
                    ("ai_no_line_pregame_archive.json",'{invalid json'),("injury_context.json",'{"players":null}')):
                (root/"docs"/filename).write_text(payload)
            with patch.object(collector,"attach_published_models",side_effect=lambda rows,schedule,now:attach_published_models(rows,schedule,now,root)):
                self.assertEqual(self.run_once(),"verified")
        self.assertEqual(len(self.state["quotes"]),1)
        self.assertNotIn("model_attachment",self.state["quotes"][0])
        self.assertEqual(self.state["attempts"][-1]["credits"],1)
        self.assertEqual(self.state["attempts"][-1]["model_comparisons"],0)
        self.assertEqual(self.state["credit_upper_bounds"]["monthly"],99)
        self.assertEqual(sum(x.endswith("/odds") for x in self.calls),1)
    def test_handoff_fails_closed_without_real_elapsed_observations(self):
        self.state.pop("handoff_observation")
        self.assertEqual(self.run_once(),"worker_handoff_waiting_for_elapsed_time")
        self.assertEqual(self.calls,[])
        self.assertEqual(self.state["handoff_observation"]["first_observed_at"],self.now.isoformat())
    def test_pending_legacy_reservation_prevents_new_spend(self):
        self.legacy["reserved_credits"]=1
        self.assertEqual(self.run_once(),"legacy_budget_not_verified")
        self.assertEqual(self.calls,[])
    def test_wrong_handoff_mode_or_caps_prevents_requests(self):
        self.health["github_handoff"]["receipt_mode"]="different-collection-mode"
        self.assertEqual(self.run_once(),"worker_collection_not_disabled")
        self.assertEqual(self.calls,[])
        self.health["github_handoff"]["receipt_mode"]="github-shared-nba-v1"
        self.health["github_handoff"]["credit_caps"]["monthly"]=451
        self.assertEqual(self.run_once(),"worker_collection_not_disabled")
        self.assertEqual(self.calls,[])
    def test_existing_budget_not_reset_by_migration(self):
        self.legacy["used_credits"]=450
        self.assertEqual(self.run_once(),"internal_budget_blocked")
        self.assertEqual(self.commits[-1]["status"],"internal_budget_blocked")
        self.assertEqual(self.calls,[])
    def test_higher_monthly_cap_preserves_legacy_97_and_all_manual_and_automatic_usage(self):
        self.assertEqual(self.run_once(),"verified")
        self.assertEqual(self.state["credit_upper_bounds"]["monthly"],99)
        self.event["id"]="b"*32
        self.fixture["id"]="401910099"
        self.data["id"]=self.event["id"]
        self.assertEqual(self.run_once(),"verified")
        self.assertEqual(self.state["credit_upper_bounds"]["monthly"],100)
        self.event["id"]="c"*32
        self.fixture["id"]="401910100"
        self.data["id"]=self.event["id"]
        self.assertEqual(self.run_once(),"verified")
        self.assertEqual(self.state["credit_upper_bounds"],{
            "month_utc":"2026-12","day_utc":"2026-12-13","monthly":101,"daily":4,
            "monthly_cap":450,"daily_cap":12})
        self.assertEqual(self.legacy["used_credits"],97)
        self.assertEqual(sum(x.endswith("/odds") for x in self.calls),3)
    def test_monthly_450_composite_cap_blocks_next_request_without_resetting_legacy_usage(self):
        self.legacy["used_credits"]=447
        self.assertEqual(self.run_once(),"verified")
        self.assertEqual(self.state["credit_upper_bounds"]["monthly"],449)
        self.event["id"]="b"*32
        self.fixture["id"]="401910099"
        self.data["id"]=self.event["id"]
        self.assertEqual(self.run_once(),"verified")
        self.assertEqual(self.state["credit_upper_bounds"]["monthly"],450)
        self.event["id"]="c"*32
        self.fixture["id"]="401910100"
        self.data["id"]=self.event["id"]
        self.assertEqual(self.run_once(),"internal_budget_blocked")
        self.assertEqual(sum(x.endswith("/odds") for x in self.calls),2)
    def test_missing_legacy_receipt_never_assumes_zero(self):
        self.state.pop("legacy_budget")
        self.assertEqual(self.run_once(),"legacy_budget_not_verified")
        self.assertEqual(self.calls,[])
    def test_pending_unknown_credit_is_retained_in_month_and_later_days(self):
        self.legacy["used_credits"]=447
        self.state["attempts"].append({"event_id":"d"*32,"canonical_id":"401910101",
            "claimed_at":(self.now-dt.timedelta(days=1)).isoformat(),"outcome":"claimed"})
        observe_quota(self.state,2,498,self.now)
        self.assertEqual(credit_upper_bounds(self.state,2,self.now),(450,3))
        self.used=2
        self.assertEqual(self.run_once(),"internal_budget_blocked")
        self.assertFalse(any(x.endswith("/odds") for x in self.calls))
    def test_first_day_counts_all_provider_usage_and_day_rollover_uses_previous_lower_bound(self):
        self.legacy["used_credits"]=0
        self.used=12
        self.assertEqual(self.run_once(),"internal_budget_blocked")
        self.assertFalse(any(x.endswith("/odds") for x in self.calls))
        tomorrow=self.now+dt.timedelta(days=1)
        observe_quota(self.state,15,485,tomorrow)
        self.assertEqual(credit_upper_bounds(self.state,15,tomorrow),(15,3))

    def test_no_due_rollover_verifies_free_counter_without_releasing_pending_claim(self):
        self.legacy["used_credits"]=97
        yesterday=self.now-dt.timedelta(days=1)
        self.state["attempts"].append({"event_id":"d"*32,"canonical_id":"401910101",
            "claimed_at":yesterday.isoformat(),"outcome":"claimed","maximum_reserved":4})
        self.state["credit_upper_bounds"]={"day_utc":yesterday.date().isoformat(),"month_utc":"2026-12",
            "daily":16,"monthly":170,"daily_cap":12,"monthly_cap":450}
        self.state["provider_ledger"]={"2026-12":{"last_used":69,"last_remaining":431,
            "last_observed_at":yesterday.isoformat(),"daily_baselines":{yesterday.date().isoformat():57}}}
        self.schedule["games"]=[]
        self.used=69
        original=deepcopy(self.state["attempts"])
        self.assertEqual(self.run_once(),"no_eligible_pregame_event")
        self.assertEqual(self.calls,["/events"])
        self.assertEqual(self.state["attempts"],original)
        self.assertEqual(self.state["credit_upper_bounds"],{"day_utc":self.now.date().isoformat(),
            "month_utc":"2026-12","daily":4,"monthly":170,"daily_cap":12,"monthly_cap":450})
        self.assertEqual(self.run_once(),"no_eligible_pregame_event")
        self.assertEqual(self.calls,["/events"],"Do not repeat a successful no-due observation on the same date")

    def test_rollover_unverified_counter_does_not_relabel_prior_receipt(self):
        self.schedule["games"]=[]
        yesterday=self.now-dt.timedelta(days=1)
        caps={"day_utc":yesterday.date().isoformat(),"month_utc":"2026-12","daily":16,
              "monthly":170,"daily_cap":12,"monthly_cap":450}
        self.state["credit_upper_bounds"]=deepcopy(caps)
        def invalid(path,params,key):
            self.assertEqual(path,"/events")
            return [],{"x-requests-last":"1","x-requests-used":"69","x-requests-remaining":"431"}
        result=once("fixture",self.state,self.schedule,self.persist,invalid,self.worker,lambda:self.now)
        self.assertEqual(result,"starter_quota_not_verified_or_capped")
        self.assertEqual(self.state["credit_upper_bounds"],caps)
        self.assertFalse(self.state["attempts"])

    def test_owner_daily_14_allows_one_remaining_credit_without_changing_worker_proof(self):
        self.now=self.now.replace(day=26,hour=22)
        self.tip=self.now+30*collector.MIN
        self.fixture["start"]=self.tip.isoformat()
        self.schedule["generated_at"]=self.now.isoformat()
        self.event["commence_time"]=self.tip.isoformat()
        self.data["commence_time"]=self.tip.isoformat()
        self.data["bookmakers"][0]["markets"][0]["last_update"]=self.now.isoformat()
        self.state["handoff_observation"].update(
            first_observed_at=(self.now-21*collector.MIN).isoformat(),
            last_observed_at=(self.now-collector.MIN).isoformat())
        self.legacy["used_credits"]=0
        self.used=13
        self.assertEqual(self.run_once(),"verified")
        self.assertEqual(self.state["credit_upper_bounds"]["daily"],14)
        self.assertEqual(self.state["credit_upper_bounds"]["daily_cap"],14)
        self.assertEqual(self.state["credit_upper_bounds"]["monthly_cap"],450)
        self.assertEqual(self.state["attempts"][-1]["maximum_reserved"],1)
        self.assertEqual(self.state["attempts"][-1]["budget_policy_id"],collector.POLICY_ID)
        self.assertEqual(self.health["github_handoff"]["credit_caps"]["daily"],12)
        self.event["id"]="b"*32
        self.fixture["id"]="401910099"
        self.data["id"]=self.event["id"]
        self.assertEqual(self.run_once(),"internal_budget_blocked")
        self.assertEqual(sum("/odds" in path for path in self.calls),1)

    def test_owner_freshness_window_prioritizes_one_pretip_refresh(self):
        now=dt.datetime(2026,12,26,22,tzinfo=dt.timezone.utc)
        cutoff=now+30*collector.MIN
        old=dict(outcome="verified", rows=1, credits=1, maximum_reserved=1,
                 provider_used_before=10,provider_used_after=11,
                 claimed_at=(now-61*collector.MIN).isoformat(),
                 cutoff=cutoff.isoformat())
        self.assertTrue(collector.late_refresh([old],now,cutoff))
        self.assertFalse(collector.late_refresh([{**old,"claimed_at":(now-59*collector.MIN).isoformat()}],now,cutoff))
        self.assertFalse(collector.late_refresh([{**old,"late_refresh":True}],now,cutoff))
        self.assertFalse(collector.late_refresh([old],now+30*collector.MIN,cutoff))
        self.assertEqual(collector.effective_daily_cap(now),14)
        self.assertEqual(collector.effective_daily_cap(now.replace(day=25)),12)

    def test_daily_12_cap_still_allows_only_one_request_when_11_credits_are_used(self):
        self.legacy["used_credits"]=0
        self.used=11
        self.assertEqual(self.run_once(),"verified")
        self.assertEqual(self.state["credit_upper_bounds"]["daily"],12)
        self.assertEqual(self.state["credit_upper_bounds"]["monthly_cap"],450)
        self.event["id"]="b"*32
        self.fixture["id"]="401910099"
        self.data["id"]=self.event["id"]
        self.assertEqual(self.run_once(),"internal_budget_blocked")
        self.assertEqual(sum(x.endswith("/odds") for x in self.calls),1)
    def setup_owner_extension(self):
        # Fixture: ordinary daily budget already exhausted; real handoff cap stays 12.
        self.now=self.now.replace(day=14)
        self.tip=self.now+dt.timedelta(minutes=30)
        self.event["commence_time"]=self.tip.isoformat()
        self.fixture.update(id="401910113",start=self.tip.isoformat())
        self.schedule["generated_at"]=self.now.isoformat()
        self.data["commence_time"]=self.event["commence_time"]
        self.data["bookmakers"][0]["markets"][0]["last_update"]=self.now.isoformat()
        self.state["handoff_observation"].update(
            first_observed_at=(self.now-dt.timedelta(minutes=21)).isoformat(),
            last_observed_at=(self.now-dt.timedelta(minutes=1)).isoformat())
        self.used=12

    def test_owner_extension_spends_only_two_single_market_credits(self):
        self.setup_owner_extension()
        self.assertEqual(self.run_once(),"verified")
        self.assertEqual(self.state["credit_upper_bounds"]["daily_cap"],14)
        self.assertEqual(self.state["attempts"][-1]["requested_markets"],["player_points"])
        self.assertEqual(self.state["attempts"][-1]["budget_authorization"],"owner-approved-2026-12-14-two-game-extension")
        self.event["id"]="b"*32
        self.fixture["id"]="401910114"
        self.data["id"]=self.event["id"]
        self.assertEqual(self.run_once(),"verified")
        self.assertEqual(self.state["credit_upper_bounds"]["daily"],14)
        self.assertEqual(self.state["credit_upper_bounds"]["monthly_cap"],450)
        # Use a new unclaimed game to test the exhausted cap, not a game
        # that is already blocked by the no-repurchase guard.
        self.event["id"]="c"*32
        self.fixture["id"]="401910115"
        self.data["id"]=self.event["id"]
        self.assertEqual(self.run_once(),"internal_budget_blocked")
        self.assertEqual(sum(x.endswith("/odds") for x in self.calls),2)
        self.assertEqual(self.health["github_handoff"]["credit_caps"]["daily"],12)

    def test_owner_extension_cannot_fund_unapproved_game(self):
        self.setup_owner_extension()
        self.fixture["id"]="401910115"
        self.assertEqual(self.run_once(),"no_eligible_pregame_event")
        self.assertEqual(self.calls,["/events"])

    def test_owner_extension_expires_at_utc_day_boundary_and_monthly_cap_wins(self):
        self.setup_owner_extension()
        self.assertEqual(collector.effective_daily_cap(self.now),14)
        self.assertEqual(collector.effective_daily_cap(self.now+dt.timedelta(days=1)),12)
        self.assertEqual(collector.effective_daily_cap(self.now-dt.timedelta(days=1)),12)
        self.legacy["used_credits"]=438
        self.assertEqual(self.run_once(),"internal_budget_blocked")
        self.assertFalse(any(x.endswith("/odds") for x in self.calls))


    def setup_recovery_extension(self):
        self.now=self.now.replace(day=19,hour=18)
        self.tip=self.now+dt.timedelta(minutes=30)
        self.event["commence_time"]=self.tip.isoformat()
        self.fixture.update(id="401910145",start=self.tip.isoformat())
        self.schedule["generated_at"]=self.now.isoformat()
        self.data["commence_time"]=self.tip.isoformat()
        self.data["bookmakers"][0]["markets"][0]["last_update"]=self.now.isoformat()
        self.state["handoff_observation"].update(
            first_observed_at=(self.now-dt.timedelta(minutes=21)).isoformat(),
            last_observed_at=(self.now-dt.timedelta(minutes=1)).isoformat())
        self.used=69
        self.state["provider_ledger"]={"2026-12":{"last_used":69,"last_remaining":431,
            "last_observed_at":(self.now-dt.timedelta(minutes=1)).isoformat(),
            "daily_baselines":{"2026-12-19":57}}}
        self.state["attempts"].append({"event_id":collector.RECOVERY_INCIDENT_EVENT,
            "canonical_id":"401910141","claimed_at":collector.RECOVERY_INCIDENT_CLAIM,
            "outcome":"claimed","maximum_reserved":4,"provider_used_before":65,
            "requested_markets":list(collector.STANDARD_MARKETS)})
        self.state["partner_coverage"]={"status":"observed","checked_at":self.now.isoformat(),
            "pages":1,"games":{self.fixture["id"]:{"start":self.tip.isoformat(),
                "markets":dict.fromkeys(collector.STANDARD_MARKETS,0)}}}

    def test_recovery_uses_at_most_four_single_missing_market_attempts_and_expires(self):
        self.setup_recovery_extension()
        self.assertEqual(collector.effective_daily_cap(self.now,self.state),20)
        self.assertEqual(collector.effective_daily_cap(self.now+dt.timedelta(days=1),self.state),12)
        incident=deepcopy(self.state["attempts"][0])
        for index,gid in enumerate(sorted(collector.RECOVERY_GAMES),1):
            self.fixture["id"]=gid
            self.event["id"]=self.data["id"]=format(index,"032x")
            self.state["partner_coverage"]["games"][gid]={"start":self.tip.isoformat(),
                "markets":dict.fromkeys(collector.STANDARD_MARKETS,0)}
            self.assertEqual(self.run_once(),"verified")
            claim=self.state["attempts"][-1]
            self.assertEqual(claim["budget_authorization"],collector.RECOVERY_AUTH)
            self.assertEqual(claim["maximum_reserved"],1)
        self.assertEqual(self.state["attempts"][0],incident)
        self.assertEqual(self.state["credit_upper_bounds"]["daily"],20)
        self.assertEqual(self.state["credit_upper_bounds"]["monthly"],174)
        self.assertEqual(sum(x.endswith("/odds") for x in self.calls),4)
        # Rechecking the already served fourth fixture correctly exits before
        # discovery, rather than reaching the budget gate.
        self.assertEqual(self.run_once(),"no_eligible_pregame_event")
        self.assertEqual(sum(x.endswith("/odds") for x in self.calls),4)
        # Exercise the exhausted budget independently with a genuinely new
        # eligible fixture; it must still refuse a fifth paid attempt.
        self.fixture["id"]="401910149"
        self.event["id"]=self.data["id"]="e"*32
        self.state["partner_coverage"]["games"][self.fixture["id"]]={
            "start":self.tip.isoformat(),"markets":dict.fromkeys(collector.STANDARD_MARKETS,0)}
        self.assertEqual(self.run_once(),"internal_budget_blocked")
        self.assertEqual(sum(x.endswith("/odds") for x in self.calls),4)
        self.assertEqual(self.state["attempts"][0],incident)

    def test_recovery_rejects_unapproved_game_full_board_or_stale_partner(self):
        for kind in ("unapproved","full","stale"):
            with self.subTest(kind=kind):
                self.setUp()
                self.setup_recovery_extension()
                if kind=="unapproved":
                    self.fixture["id"]="401910149"
                    self.state["partner_coverage"]["games"][self.fixture["id"]]={"start":self.tip.isoformat(),
                        "markets":dict.fromkeys(collector.STANDARD_MARKETS,0)}
                elif kind=="full":
                    self.state["partner_coverage"]["games"][self.fixture["id"]]["markets"]=dict.fromkeys(collector.STANDARD_MARKETS,5)
                else:
                    self.state["partner_coverage"]["checked_at"]=(self.now-dt.timedelta(hours=1)).isoformat()
                self.run_once()
                self.assertFalse(any(x.endswith("/odds") for x in self.calls))
        self.setUp()
        self.setup_recovery_extension()
        self.state["attempts"][0]["maximum_reserved"]=3
        self.assertEqual(collector.effective_daily_cap(self.now,self.state),12)
        self.run_once()
        self.assertFalse(any(x.endswith("/odds") for x in self.calls))

    def test_recovery_refreshes_same_day_cap_without_paid_request(self):
        self.setup_recovery_extension()
        self.schedule["games"]=[]
        self.state["credit_upper_bounds"]={"day_utc":"2026-12-19","month_utc":"2026-12",
            "monthly":170,"daily":16,"monthly_cap":450,"daily_cap":12}
        self.assertEqual(self.run_once(),"no_eligible_pregame_event")
        self.assertEqual(self.calls,["/events"])
        self.assertEqual(self.state["credit_upper_bounds"]["daily"],16)
        self.assertEqual(self.state["credit_upper_bounds"]["daily_cap"],20)
        self.assertNotIn("credits",self.state["attempts"][0])

    def test_provider_counter_drop_within_month_halts_without_spending_or_forgetting_history(self):
        observe_quota(self.state,2,498,self.now-dt.timedelta(minutes=1))
        self.assertEqual(self.run_once(),"provider_counter_regressed")
        self.assertEqual(self.state["provider_ledger"]["2026-12"]["last_used"],2)
        self.used=3
        self.assertEqual(self.run_once(),"provider_counter_regressed")
        self.assertEqual(self.calls,["/events"])
    def test_documented_monthly_reset_retains_old_month_and_starts_current_counter(self):
        observe_quota(self.state,2,498,self.now)
        january=dt.datetime(2027,1,1,1,tzinfo=dt.timezone.utc)
        self.assertEqual(observe_quota(self.state,1,499,january),"quota_observed")
        self.assertEqual(self.state["provider_ledger"]["2026-12"]["last_used"],2)
        self.assertEqual(credit_upper_bounds(self.state,1,january),(1,1))
    def test_keyless_observation_uses_actual_elapsed_time_and_survives_asset_deploy(self):
        self.state.pop("handoff_observation")
        self.assertEqual(observe_handoff(self.state,self.persist,self.worker,lambda:self.now),"worker_handoff_waiting_for_elapsed_time")
        self.health["github_handoff"]["worker_version"]="new-asset-version"
        at=self.now+dt.timedelta(minutes=19)
        self.assertEqual(observe_handoff(self.state,self.persist,self.worker,lambda:at),"worker_handoff_waiting_for_elapsed_time")
        at=self.now+dt.timedelta(minutes=20)
        self.assertEqual(observe_handoff(self.state,self.persist,self.worker,lambda:at),"worker_handoff_verified")
        self.assertEqual(self.state["handoff_observation"]["first_observed_at"],self.now.isoformat())
        self.assertNotIn("cron_disabled_receipts",self.state["handoff_observation"])
        self.assertEqual(self.calls,[])
    def test_observation_gap_or_reenabled_worker_restarts_cutover_wait(self):
        self.state["handoff_observation"]["last_observed_at"]=(self.now-dt.timedelta(minutes=61)).isoformat()
        self.state["handoff_observation"]["first_observed_at"]=(self.now-dt.timedelta(minutes=90)).isoformat()
        self.assertEqual(self.run_once(),"worker_handoff_waiting_for_elapsed_time")
        self.health["provider_collection_configured"]=True
        self.assertEqual(self.run_once(),"worker_collection_not_disabled")
        self.assertEqual(self.state["handoff_observation"],{})
        self.assertEqual(self.calls,[])
    def test_main_publishes_successful_rows_when_a_following_loop_reaches_expected_stop(self):
        for stopped in ("internal_budget_blocked","no_eligible_pregame_event","worker_handoff_waiting_for_elapsed_time"):
            seen=[]
            def run(key,state,schedule,persist,**kwargs):
                if not seen:
                    state["quotes"]=[{"player":"Verified source player"}]
                    state["status"]="verified"
                else:state["status"]=stopped
                seen.append(deepcopy(state))
                return state["status"]
            with patch.object(collector,"BOARD",SimpleNamespace(read_text=lambda:json.dumps(self.state))), \
                 patch.object(collector,"SCHEDULE",SimpleNamespace(read_text=lambda:json.dumps(self.schedule))), \
                 patch.object(collector,"once",side_effect=run),patch("sys.argv",["collector"]), \
                 patch.dict("os.environ",{"ODDS_API_KEY":"fixture"}),redirect_stdout(io.StringIO()):
                self.assertEqual(collector.main(),0)
            self.assertEqual(len(seen),2)
            self.assertEqual(seen[-1]["status"],stopped)
            self.assertEqual(seen[-1]["quotes"],[{"player":"Verified source player"}])
    def test_main_continues_after_no_verified_rows_without_retrying_claimed_event(self):
        with patch.object(collector.argparse.ArgumentParser,"parse_args",
            return_value=SimpleNamespace(observe_handoff=False)), patch.object(collector.BOARD.__class__,"read_text",
            side_effect=[json.dumps(self.state),json.dumps(self.schedule)]), patch.dict(collector.os.environ,{"ODDS_API_KEY":"fixture"}), \
            patch.object(collector,"read_frozen_identity_rows",return_value=[]), \
            patch.object(collector,"read_nfl_context",return_value={}), \
            patch.object(collector,"once",side_effect=["no_verified_rows","verified","no_eligible_pregame_event"]) as run, \
            redirect_stdout(io.StringIO()):
            self.assertEqual(collector.main(),0)
            self.assertEqual(run.call_count,3)

    def test_main_keeps_unverified_auth_or_accounting_failures_as_failures(self):
        for failed in ("legacy_budget_not_verified","provider_counter_regressed","quota_receipt_uncertain","provider_http_401"):
            with patch.object(collector,"BOARD",SimpleNamespace(read_text=lambda:json.dumps(self.state))), \
                 patch.object(collector,"SCHEDULE",SimpleNamespace(read_text=lambda:json.dumps(self.schedule))), \
                 patch.object(collector,"once",return_value=failed),patch("sys.argv",["collector"]), \
                 patch.dict("os.environ",{"ODDS_API_KEY":"fixture"}),redirect_stdout(io.StringIO()):
                self.assertEqual(collector.main(),1)
    def test_missing_schedule_or_stale_schedule_never_spends(self):
        self.schedule["generated_at"]=(self.now-dt.timedelta(hours=13)).isoformat()
        self.assertEqual(self.run_once(),"trusted_schedule_stale_or_invalid")
        self.assertEqual(self.calls,[])
    def test_decisions_explain_missing_provider_event_without_paid_request(self):
        def get(path,params,key):
            self.assertEqual(path,"/events")
            return [],{"x-requests-last":"0","x-requests-used":"1","x-requests-remaining":"499"}
        self.assertEqual(once("fixture",self.state,self.schedule,self.persist,get,self.worker,lambda:self.now),
                         "no_eligible_pregame_event")
        history=self.state["capture_diagnostics"]["games"][self.fixture["id"]]["history"]
        self.assertEqual(history[-1]["reason"],"PROVIDER_EVENT_NOT_FOUND")
        self.assertTrue(history[-1]["event_discovery_observed"])
        self.assertFalse(self.state["attempts"])
    def test_handoff_and_budget_stops_are_not_reported_as_missing_provider_event(self):
        self.state.pop("handoff_observation")
        self.assertEqual(self.run_once(),"worker_handoff_waiting_for_elapsed_time")
        history=self.state["capture_diagnostics"]["games"][self.fixture["id"]]["history"]
        self.assertEqual(history[-1]["reason"],"HANDOFF_OR_HEALTH_GUARD")
        self.assertFalse(history[-1]["event_discovery_observed"])
        self.assertFalse(self.calls)
    def test_known_pre_request_cancel_can_retry_but_uncertain_cannot(self):
        old={"event_id":self.event["id"],"canonical_id":self.fixture["id"],
             "claimed_at":(self.now-dt.timedelta(minutes=3)).isoformat(),
             "outcome":"cutoff_or_handoff_changed_before_request","credits":0,"maximum_reserved":1}
        self.state["attempts"].append(old)
        self.assertEqual(self.run_once(),"verified")
        self.assertEqual(sum(x.endswith("/odds") for x in self.calls),1)
        for outcome in ("claimed","transport_or_payload_OSError","provider_http_429"):
            row={**old,"outcome":outcome}
            self.assertTrue(collector.claim_blocks([row],self.now,self.tip))
        self.assertTrue(collector.claim_blocks([old]*3,self.now,self.tip))
    def test_diagnostics_distinguish_selected_and_deferred_games(self):
        other={**self.fixture,"id":"401910099","home":"Other","start":(self.tip+dt.timedelta(minutes=10)).isoformat()}
        other_event={**self.event,"id":"b"*32,"home_team":"Other","commence_time":other["start"]}
        self.schedule["games"].append(other)
        def get(path,params,key):
            if path=="/events":
                return [self.event,other_event],{"x-requests-last":"0","x-requests-used":"1","x-requests-remaining":"499"}
            return self.get(path,params,key)
        self.assertEqual(once("fixture",self.state,self.schedule,self.persist,get,self.worker,lambda:self.now),"verified")
        h=self.state["capture_diagnostics"]["games"]
        self.assertEqual(h[self.fixture["id"]]["history"][-1]["reason"],"VERIFIED_SOURCE_QUOTE_PRESENT")
        self.assertEqual(h[other["id"]]["history"][-1]["reason"],"ELIGIBLE_NOT_SELECTED_THIS_ITERATION")
    def test_failed_durable_claim_never_spends(self):
        def fail(state):
            if state["attempts"]:raise RuntimeError("fixture commit failed")
            self.persist(state)
        with self.assertRaises(RuntimeError):
            once("fixture",self.state,self.schedule,fail,self.get,self.worker,lambda:self.now)
        self.assertEqual(self.calls,["/events"])
    def test_disabled_worker_is_rechecked_after_claim_before_any_paid_request(self):
        checks=0
        def worker(path):
            nonlocal checks
            checks+=1
            if checks==2:self.health["provider_collection_configured"]=True
            return self.worker(path)
        result=once("fixture",self.state,self.schedule,self.persist,self.get,worker,lambda:self.now)
        self.assertEqual(result,"cutoff_or_handoff_changed_before_request")
        self.assertEqual(self.calls,["/events"])
        self.assertEqual(self.state["attempts"][0]["credits"],0)

    def test_runner_deadline_stops_before_paid_claim(self):
        result=once("fixture",self.state,self.schedule,self.persist,self.get,self.worker,
                    lambda:self.now,job_deadline=self.now+dt.timedelta(seconds=119))
        self.assertEqual(result,"workflow_deadline_reserve")
        self.assertEqual(self.calls,[])
        self.assertFalse(self.state["attempts"])
        self.assertEqual(self.state["capture_diagnostics"]["games"][self.fixture["id"]]["history"][-1]["reason"],
                         "RUNNER_DEADLINE_PUBLICATION_GUARD")

    def test_deadline_after_durable_claim_closes_only_unspent_reservation(self):
        deadline=self.now+dt.timedelta(minutes=3)
        def persist(state):
            self.persist(state)
            if state["attempts"] and state["attempts"][-1]["outcome"]=="claimed":
                self.now+=dt.timedelta(minutes=2)
        result=once("fixture",self.state,self.schedule,persist,self.get,self.worker,
                    lambda:self.now,job_deadline=deadline)
        self.assertEqual(result,"cutoff_or_handoff_changed_before_request")
        self.assertEqual(self.calls,["/events"])
        self.assertEqual(self.state["attempts"][-1]["credits"],0)
        self.assertTrue(self.state["attempts"][-1]["pre_request_deadline_exceeded"])
        self.assertTrue(collector.retryable_no_request_claims(self.state["attempts"]))

    def test_verified_debit_receipt_is_logged_before_publication_failure(self):
        output=io.StringIO()
        def persist(state):
            self.persist(state)
            if state["attempts"] and "credits" in state["attempts"][-1]:
                raise RuntimeError("fixture publication failure")
        with redirect_stdout(output),self.assertRaises(RuntimeError):
            once("fixture",self.state,self.schedule,persist,self.get,self.worker,lambda:self.now)
        logs=[json.loads(line.split(" ",1)[1]) for line in output.getvalue().splitlines()
              if line.startswith("NBA_DEBIT_RECEIPT ")]
        self.assertEqual(len(logs),1)
        self.assertEqual(logs[0]["credits"],1)
        self.assertEqual(logs[0]["provider_used_before"],1)
        self.assertEqual(logs[0]["provider_used_after"],2)
        self.assertEqual(logs[0]["claimed_at"],self.state["attempts"][0]["claimed_at"])
        self.assertEqual(logs[0]["event_id"],self.event["id"])
        self.assertNotIn("ODDS_API_KEY",output.getvalue())

    def test_source_push_runs_checks_without_starting_or_displacing_collection(self):
        root=Path(__file__).resolve().parents[2]
        workflow=(root/".github/workflows/nba-odds-github-collector.yml").read_text(encoding="utf-8")
        production=workflow.split("\n  collect:\n",1)[1].split("    runs-on:",1)[0]
        self.assertIn("\n  push:\n",workflow)
        self.assertNotIn("github.event_name == 'push'",production)
        for event in ("schedule","workflow_dispatch","workflow_run"):
            self.assertIn("github.event_name == '"+event+"'",production)
        self.assertIn("github.event_name == 'push' && format('shared-nba-verification-{0}', github.run_id)",workflow)

    def test_failed_health_recheck_closes_claim_before_any_odds_request(self):
        for failure in (TimeoutError("fixture timeout"),ValueError("fixture malformed health")):
            with self.subTest(kind=type(failure).__name__):
                self.setUp()
                checks=0
                def worker(path):
                    nonlocal checks
                    checks+=1
                    if checks==2:
                        raise failure
                    return self.worker(path)
                result=once("fixture",self.state,self.schedule,self.persist,self.get,worker,lambda:self.now)
                self.assertEqual(result,"cutoff_or_handoff_changed_before_request")
                self.assertEqual(self.calls,["/events"])
                self.assertEqual(self.used,1)
                claim=self.commits[-1]["attempts"][-1]
                self.assertEqual(claim["credits"],0)
                self.assertEqual(claim["pre_request_health_error"],type(failure).__name__)
                self.assertEqual(self.commits[-1]["handoff_observation"],{})
                self.assertEqual(collector.credit_upper_bounds(self.state,self.used,self.now),(98,1))
                self.assertEqual((self.state["credit_upper_bounds"]["monthly"],self.state["credit_upper_bounds"]["daily"]),(98,1))
                self.assertTrue(collector.retryable_no_request_claims([claim]))

    def test_delayed_handoff_read_cannot_spend_after_tipoff(self):
        times=iter([self.now,self.now,self.now,self.tip])
        result=once("fixture",self.state,self.schedule,self.persist,self.get,self.worker,lambda:next(times))
        self.assertEqual(result,"cutoff_or_handoff_changed_before_request")
        self.assertEqual(self.calls,["/events"])
    def test_uncertain_transport_keeps_claim_and_never_retries_same_game(self):
        def get(path,params,key):
            if path=="/events":return self.get(path,params,key)
            self.calls.append(path)
            raise OSError("private credential in an upstream URL must not be saved")
        result=once("fixture",self.state,self.schedule,self.persist,get,self.worker,lambda:self.now)
        self.assertEqual(result,"transport_or_payload_OSError")
        self.assertNotIn("credits",self.state["attempts"][0])
        self.assertNotIn("private credential",str(self.state))
        self.assertEqual(self.run_once(),"no_eligible_pregame_event")
        self.assertEqual(credit_upper_bounds(self.state,1,self.now),(102,5))
        self.assertEqual((self.state["credit_upper_bounds"]["monthly"],self.state["credit_upper_bounds"]["daily"]),(102,5))
        self.assertEqual(sum(x.endswith("/odds") for x in self.calls),1)
    def test_unexpected_provider_charge_halts_all_later_collection(self):
        def get(path,params,key):
            payload,headers=self.get(path,params,key)
            if path.endswith("/odds"):
                headers.update({"x-requests-last":"5","x-requests-used":"6","x-requests-remaining":"494"})
            return payload,headers
        result=once("fixture",self.state,self.schedule,self.persist,get,self.worker,lambda:self.now)
        self.assertEqual(result,"quota_receipt_uncertain")
        self.assertEqual(self.run_once(),"quota_receipt_uncertain")
        self.assertEqual(sum(x.endswith("/odds") for x in self.calls),1)
        self.assertEqual(self.state["quotes"],[])
    def test_all_four_market_quotes_and_receipt_keep_exact_market_keys(self):
        original=self.data["bookmakers"][0]["markets"][0]
        for key in ("player_rebounds","player_assists","player_points_rebounds_assists"):
            self.data["bookmakers"][0]["markets"].append({**deepcopy(original),"key":key})
        def get(path,params,key):
            if path=="/events": return self.get(path,params,key)
            self.calls.append(path)
            claim=self.commits[-1]["attempts"][-1]
            self.assertEqual(claim["maximum_reserved"],4)
            self.assertEqual(params["markets"],",".join(claim["requested_markets"]))
            return self.data,{"x-requests-last":"4","x-requests-used":"5","x-requests-remaining":"495"}
        self.assertEqual(once("fixture",self.state,self.schedule,self.persist,get,self.worker,lambda:self.now),"verified")
        claim=self.state["attempts"][0]
        self.assertEqual(claim["credits"],4)
        self.assertEqual(set(claim["verified_rows_by_market"].values()),{1})
        self.assertEqual(len({q["market_key"] for q in self.state["quotes"]}),4)
        self.assertTrue(all(q["hit_estimate"] is None for q in self.state["quotes"]))

    def test_slate_shares_daily_budget_before_requesting_more_markets(self):
        for delta in (60,75,90,105,120):
            self.schedule["games"].append({**self.fixture,"id":str(401900000+delta),
                "start":(self.now+dt.timedelta(minutes=delta)).isoformat()})
        self.assertEqual(self.run_once(),"verified")
        claim=self.state["attempts"][0]
        self.assertEqual(claim["maximum_reserved"],1)
        self.assertEqual(claim["requested_markets"],["player_points"])

    def test_slate_reservation_includes_later_tips_across_utc_midnight(self):
        now=self.now.replace(hour=23,minute=25)
        self.schedule["games"]=[{**self.fixture,"start":(now+dt.timedelta(minutes=20)).isoformat()},
            {**self.fixture,"id":"401999999","start":(now+dt.timedelta(minutes=35)).isoformat()},
            {**self.fixture,"id":"401999998","start":(now+dt.timedelta(minutes=60)).isoformat()}]
        self.assertEqual(len(allocate_markets(self.schedule,[],now,4)),1)

    def test_six_hour_window_and_late_runner_keep_strict_pretip_cutoff(self):
        for minutes,expected in ((361,0),(360,1),(120,1),(4,1),(2,1),(1,0),(0,0),(-1,0)):
            with self.subTest(minutes=minutes):
                tip=self.now+dt.timedelta(minutes=minutes)
                event={**self.event,"commence_time":tip.isoformat()}
                schedule={**self.schedule,"games":[{**self.fixture,"start":tip.isoformat()}]}
                self.assertEqual(len(match([event],schedule,self.now,[])),expected)

    def test_four_minute_late_wake_can_collect_but_original_timing_is_preserved(self):
        self.tip=self.now+dt.timedelta(minutes=4)
        self.fixture["start"]=self.tip.isoformat()
        self.event["commence_time"]=self.tip.isoformat()
        self.data["commence_time"]=self.tip.isoformat()
        self.assertEqual(self.run_once(),"verified")
        self.assertEqual(self.state["quotes"][0]["captured_at"],self.now.isoformat())
        self.assertLess(self.now,self.tip)

    def test_next_game_collection_preserves_started_game_source_quotes(self):
        self.assertEqual(self.run_once(),"verified")
        original=deepcopy(self.state["quotes"][0])
        self.now+=dt.timedelta(minutes=45)
        self.tip=self.now+dt.timedelta(minutes=30)
        self.event.update(id="b"*32,commence_time=self.tip.isoformat())
        self.fixture.update(id="401910099",start=self.tip.isoformat())
        self.data.update(id="b"*32,commence_time=self.tip.isoformat())
        self.data["bookmakers"][0]["markets"][0]["last_update"]=self.now.isoformat()
        self.assertEqual(self.run_once(),"verified")
        self.assertEqual(len(self.state["quotes"]),2)
        self.assertEqual(self.state["quotes"][0],original)
        self.assertIsNone(original["model_projection"])
        self.assertIsNone(original["hit_estimate"])
        self.assertIsNone(original["grade"])

    def test_only_confirmed_zero_charge_empty_responses_get_bounded_late_retries(self):
        self.tip=self.now+dt.timedelta(hours=3)
        self.fixture["start"]=self.tip.isoformat()
        self.event["commence_time"]=self.tip.isoformat()
        empty={**self.event,"bookmakers":[]}
        def get(path,params,key):
            if path=="/events":return self.get(path,params,key)
            self.calls.append(path)
            self.assertEqual(self.commits[-1]["attempts"][-1]["outcome"],"claimed")
            return empty,{"x-requests-last":"0","x-requests-used":"1","x-requests-remaining":"499"}
        run=lambda:once("fixture",self.state,self.schedule,self.persist,get,self.worker,lambda:self.now)
        self.assertEqual(run(),"no_verified_rows")
        self.assertEqual(run(),"no_eligible_pregame_event")
        self.assertEqual(len(self.state["attempts"]),1)
        self.now=self.tip-dt.timedelta(minutes=90)
        self.state["handoff_observation"]["last_observed_at"]=(self.now-dt.timedelta(minutes=1)).isoformat()
        self.assertEqual(run(),"no_verified_rows")
        self.now=self.tip-dt.timedelta(minutes=20)
        self.state["handoff_observation"]["last_observed_at"]=(self.now-dt.timedelta(minutes=1)).isoformat()
        self.assertEqual(run(),"no_verified_rows")
        self.now+=dt.timedelta(minutes=15)
        self.assertEqual(run(),"no_eligible_pregame_event")
        self.assertEqual(len(self.state["attempts"]),3)
        self.assertTrue(all(a["credits"]==0 for a in self.state["attempts"]))
        self.assertEqual(self.state["credit_upper_bounds"]["daily"],1)
        self.assertEqual(sum(x.endswith("/odds") for x in self.calls),3)

    def test_paid_empty_response_is_not_rebought_just_because_quotes_are_missing(self):
        self.data["bookmakers"]=[]
        self.assertEqual(self.run_once(),"no_verified_rows")
        self.now+=dt.timedelta(minutes=15)
        self.assertEqual(self.run_once(),"no_eligible_pregame_event")
        self.assertEqual(sum(x.endswith("/odds") for x in self.calls),1)

    def test_eleven_game_slate_reserves_one_market_per_game_before_extra_categories(self):
        self.schedule["games"]=[{**self.fixture,"id":str(401910100+i),
            "start":(self.now+dt.timedelta(minutes=30+i*30)).isoformat()} for i in range(11)]
        self.assertEqual(allocate_markets(self.schedule,[],self.now,12),('player_points',))
        self.assertEqual(allocate_markets(self.schedule,[],self.now,9),('player_points',))

    def test_eleven_games_each_get_a_source_line_without_exceeding_twelve_daily_credits(self):
        self.used=0
        self.schedule["games"]=[{**self.fixture,"id":str(401910100+i),
            "start":(self.now+dt.timedelta(minutes=30+i*30)).isoformat()} for i in range(11)]
        events=[{**self.event,"id":format(i+1,"032x"),"commence_time":g["start"]}
                for i,g in enumerate(self.schedule["games"])]
        def get(path,params,key):
            if path=="/events":
                return events,{"x-requests-last":"0","x-requests-used":str(self.used),
                               "x-requests-remaining":str(500-self.used)}
            event=next(e for e in events if e["id"]==path.split("/")[2])
            markets=params["markets"].split(",")
            self.assertEqual(self.commits[-1]["attempts"][-1]["maximum_reserved"],len(markets))
            data={**event,"bookmakers":[{"key":"prizepicks","markets":[
                {"key":market,"last_update":self.now.isoformat(),"outcomes":[
                    {"name":"Over","description":"Player "+event["id"],"point":15.5},
                    {"name":"Under","description":"Player "+event["id"],"point":15.5}]} for market in markets]}]}
            self.used+=len(markets)
            self.assertLessEqual(self.used,12)
            return data,{"x-requests-last":str(len(markets)),"x-requests-used":str(self.used),
                         "x-requests-remaining":str(500-self.used)}
        for _ in events:
            self.assertEqual(once("fixture",self.state,self.schedule,self.persist,get,self.worker,lambda:self.now),"verified")
        self.assertEqual(len(self.state["attempts"]),11)
        self.assertEqual(len({q["canonical_game_id"] for q in self.state["quotes"]}),11)
        self.assertTrue(all("player_points" in a["requested_markets"] for a in self.state["attempts"]))
        self.assertEqual(self.state["credit_upper_bounds"]["daily"],12)
        self.assertEqual(self.state["credit_upper_bounds"]["monthly"],109)

    def test_stale_market_does_not_discard_other_verified_markets(self):
        original=self.data["bookmakers"][0]["markets"][0]
        self.data["bookmakers"][0]["markets"].append({**deepcopy(original),"key":"player_assists",
            "last_update":(self.now-dt.timedelta(minutes=31)).isoformat()})
        self.assertEqual(self.run_once(),"verified")
        self.assertEqual(self.state["attempts"][0]["verified_rows_by_market"],
            {"player_points":1,"player_rebounds":0,"player_assists":0,"player_points_rebounds_assists":0})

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
