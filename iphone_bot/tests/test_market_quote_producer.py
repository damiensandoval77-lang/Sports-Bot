import copy
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from iphone_bot import market_quote_producer as producer
from iphone_bot import nba_odds_github_collector as collector
from iphone_bot import nba_prospective_comparisons as prospective
from iphone_bot.tests.test_nba_prospective_comparisons import quote
from iphone_bot.tests import test_nba_odds_github_collector as collector_fixtures


class MarketQuoteProducerTests(unittest.TestCase):
    def setUp(self):
        self.q=quote()
        self.now=producer.moment("2026-12-14T01:32:00Z")
        self.tip=producer.moment(self.q["event_start"])
        self.event=dict(id="a"*32,sport_key="basketball_nba",home_team="Sacramento Kings",
            away_team="New Orleans Pelicans",commence_time=self.tip.isoformat())
        self.game=dict(id=self.q["canonical_game_id"],start=self.tip.isoformat(),game_state="pre",
            home="Sacramento Kings",away="New Orleans Pelicans",home_abbreviation="SAC",away_abbreviation="NOP")
        self.schedule=dict(generated_at=self.now.isoformat(),coverage_complete=True,games=[self.game])
        self.market=dict(key="player_points",last_update=self.now.isoformat(),outcomes=[
            dict(name=side,description="Zion Williamson",point=line,price=price)
            for line in (10.5,11.5) for side,price in (("Over",-130),("Under",105))])
        self.payload=dict(self.event,bookmakers=[dict(key="fanduel",markets=[self.market])])

    def normalize(self,rows=None):
        return producer.normalize_response(self.payload,self.event,self.game["id"],self.schedule,
            [self.q] if rows is None else rows,self.now,["player_points"],
            {"x-requests-last":"1","apiKey":"do-not-save"})

    def test_two_sided_pairs_keep_each_real_threshold_and_canonical_identity(self):
        batch=self.normalize()
        self.assertEqual(batch["status"],"collected")
        self.assertEqual([q["line"] for q in batch["quotes"]],[10.5,11.5])
        q=batch["quotes"][0]
        self.assertEqual((q["game"],q["pid"],q["team"],q["stat"]),("401910103","1629627","NOP","PTS"))
        self.assertEqual((q["over_odds"],q["under_odds"]),(-130,105))
        self.assertTrue(q["identity_verified"])
        self.assertNotIn("probability",q)
        self.assertNotIn("push_probability",q)
        self.assertFalse(q["closing_window_observation"])
        self.assertNotIn("apiKey",json.dumps(batch))

    def test_event_mismatch_posttip_and_missing_identity_never_normalize(self):
        for field,value in (("id","b"*32),("home_team","Phoenix Suns"),
                            ("commence_time",(self.tip+dt.timedelta(minutes=1)).isoformat())):
            with self.subTest(field=field):
                old=self.payload[field];self.payload[field]=value
                self.assertEqual(self.normalize()["quotes"],[])
                self.payload[field]=old
        self.assertEqual(self.normalize([])["quotes"],[])
        self.now=self.tip
        self.assertEqual(self.normalize()["quotes"],[])

    def test_same_book_exact_side_pair_and_prices_are_required(self):
        original=copy.deepcopy(self.market)
        changes=[lambda m:m["outcomes"].pop(),
            lambda m:m["outcomes"].append(copy.deepcopy(m["outcomes"][0])),
            lambda m:m["outcomes"][0].update(price=1.9),
            lambda m:m["outcomes"][0].update(is_promo=True),
            lambda m:m["outcomes"][0].update(name="more")]
        for change in changes:
            with self.subTest(change=change):
                self.market.clear();self.market.update(copy.deepcopy(original));change(self.market)
                batch=self.normalize()
                self.assertEqual(len(batch["quotes"]),1)
        self.market.clear();self.market.update(original)
        self.market["last_update"]=(self.now-dt.timedelta(minutes=31)).isoformat()
        self.assertEqual(self.normalize()["quotes"],[])
        self.market["last_update"]=(self.now+dt.timedelta(seconds=1)).isoformat()
        self.assertEqual(self.normalize()["quotes"],[])

    def test_ambiguous_names_and_wrong_fixture_proof_do_not_join(self):
        other=copy.deepcopy(self.q)
        other["model_attachment"]["player_id"]="9999999"
        self.assertEqual(self.normalize([self.q,other])["quotes"],[])
        self.q["model_attachment"]["forecast_start"]=(self.tip+dt.timedelta(minutes=1)).isoformat()
        self.assertEqual(self.normalize()["quotes"],[])

    def test_no_push_mass_is_invented_for_integer_lines(self):
        for outcome in self.market["outcomes"]:
            outcome["point"]+=.5
        rows=self.normalize()["quotes"]
        self.assertEqual(len(rows),2)
        self.assertTrue(all(q["push_probability_source"]=="unavailable" for q in rows))
        self.assertTrue(all("push_probability" not in q for q in rows))

    def test_observation_and_capture_must_both_be_in_closing_window(self):
        self.now=self.tip-dt.timedelta(minutes=10)
        self.market["last_update"]=(self.tip-dt.timedelta(minutes=20)).isoformat()
        self.assertFalse(any(q["closing_window_observation"] for q in self.normalize()["quotes"]))
        self.market["last_update"]=(self.tip-dt.timedelta(minutes=12)).isoformat()
        self.assertTrue(all(q["closing_window_observation"] for q in self.normalize()["quotes"]))

    def test_provider_schedule_offset_is_preserved_not_used_as_canonical_start(self):
        self.event["commence_time"]=(self.tip+dt.timedelta(minutes=10)).isoformat()
        self.payload["commence_time"]=self.event["commence_time"]
        q=self.normalize()["quotes"][0]
        self.assertEqual(q["start"],self.tip.isoformat())
        self.assertEqual(q["provider_start"],self.event["commence_time"])
        self.event["commence_time"]=(self.tip+dt.timedelta(minutes=16)).isoformat()
        self.payload["commence_time"]=self.event["commence_time"]
        self.assertEqual(self.normalize()["quotes"],[])

    def test_frozen_source_identity_survives_current_pp_board_removal(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/prospective.ARCHIVE
            path.parent.mkdir(parents=True)
            frozen=prospective.freeze([self.q],now=self.now)
            path.write_text(json.dumps(frozen))
            rows=producer.read_frozen_identity_rows(directory,self.now)
            self.assertEqual(len(rows),1)
            self.assertEqual(len(self.normalize(rows)["quotes"]),2)
            frozen["records"][0]["quote"]["model_attachment"]["player_id"]="123456"
            path.write_text(json.dumps(frozen))
            self.assertEqual(producer.read_frozen_identity_rows(directory,self.now),[])

    def test_append_dedup_keeps_first_capture_and_public_status_is_explicit(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);batch=self.normalize()
            state=dict(attempts=[],_market_reference_batches=[batch],market_reference_collection={"status":"collected"})
            producer.save_collections(root,state,self.now)
            first=json.loads((root/producer.QUOTE_PATH).read_text())
            self.now+=dt.timedelta(minutes=2)
            state["_market_reference_batches"]=[self.normalize()]
            producer.save_collections(root,state,self.now)
            second=json.loads((root/producer.QUOTE_PATH).read_text())
            self.assertEqual(first["quotes"],second["quotes"])
            self.assertEqual(len(list((root/producer.RAW_FOLDER).glob("*/*.json"))),2)
            status=json.loads((root/producer.STATUS_PATH).read_text())
            self.assertEqual(status["NBA"]["normalized_quotes"],2)
            self.assertEqual(status["NFL"]["status"],"not_connected")
            self.assertEqual(status["budget"]["protected_daily_credits"],8)
            self.assertNotIn("_market_reference_batches",state)

    def test_malformed_prior_archive_and_posttip_first_save_fail_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);p=root/producer.QUOTE_PATH;p.parent.mkdir(parents=True)
            p.write_text('{"schema":"wrong","quotes":[]}')
            state=dict(attempts=[],_market_reference_batches=[self.normalize()])
            with self.assertRaises(ValueError):
                producer.save_collections(root,state,self.now)
            self.assertEqual(json.loads(p.read_text())["schema"],"wrong")
            p.unlink()
            producer.save_collections(root,state,self.tip)
            self.assertEqual(json.loads(p.read_text())["quotes"],[])


class OptionalReferenceCollectorTests(unittest.TestCase):
    def setUp(self):
        self.h=collector_fixtures.SharedCollectorTests("runTest");self.h.setUp()
        h=self.h
        h.fixture.update(home="Sacramento Kings",away="New Orleans Pelicans",home_abbreviation="SAC",away_abbreviation="NOP")
        for obj in (h.event,h.data):
            obj.update(home_team=h.fixture["home"],away_team=h.fixture["away"])
        q=quote();x=q["model_attachment"]
        old=(h.now-dt.timedelta(minutes=1)).isoformat()
        q.update(event_id=h.event["id"],canonical_game_id=h.fixture["id"],event_start=h.tip.isoformat(),
            observed_at=old,captured_at=old)
        x.update(event_id=q["event_id"],canonical_game_id=q["canonical_game_id"],event_start=q["event_start"],
            forecast_start=q["event_start"],quote_observed_at=old,quote_captured_at=old,attached_at=old,
            forecast_captured_at=(h.now-dt.timedelta(minutes=30)).isoformat(),probability=None)
        h.state["quotes"]=[q]
        self.book=dict(key="fanduel",markets=[dict(key="player_points",last_update=h.now.isoformat(),outcomes=[
            dict(name=s,description=q["player"],point=10.5,price=p) for s,p in (("Over",-110),("Under",-110))])])
        h.data["bookmakers"].append(self.book)
        self.covered={h.fixture["id"]:set(collector.STANDARD_MARKETS)}
        self.cover=patch.object(collector,"partner_markets",return_value=self.covered)
        self.cover.start();self.addCleanup(self.cover.stop)

    def test_complete_partner_board_can_fetch_references_within_same_caps(self):
        self.assertEqual(self.h.run_once(),"reference_collected")
        a=self.h.state["attempts"][-1]
        self.assertEqual(a["purpose"],"market_reference")
        self.assertEqual(a["requested_markets"],["player_points"])
        self.assertEqual(a["maximum_reserved"],1)
        self.assertEqual(a["maximum_region_groups"],1)
        self.assertEqual(a["reference_quote_count"],1)
        self.assertEqual(self.h.state["credit_upper_bounds"]["daily_cap"],12)
        self.assertEqual(self.h.state["credit_upper_bounds"]["monthly_cap"],450)
        self.assertGreaterEqual(12-self.h.state["credit_upper_bounds"]["daily"],8)

    def test_leave_eight_core_credits_and_do_not_request_after_exhaustion(self):
        self.h.used=4
        self.assertEqual(self.h.run_once(),"reference_budget_protected")
        self.assertFalse(any(p.endswith("/odds") for p in self.h.calls))
        self.assertEqual(self.h.state["attempts"],[])
        self.h.used=12
        self.assertEqual(self.h.run_once(),"internal_budget_blocked")
        self.assertFalse(any(p.endswith("/odds") for p in self.h.calls))

    def test_boundary_leaves_exactly_eight_and_monthly_cap_still_applies(self):
        self.h.used=3
        self.assertEqual(self.h.run_once(),"reference_collected")
        self.assertEqual(self.h.state["credit_upper_bounds"]["daily"],4)
        self.setUp()
        self.h.legacy["used_credits"]=449
        self.assertEqual(self.h.run_once(),"internal_budget_blocked")
        self.assertFalse(any(p.endswith("/odds") for p in self.h.calls))

    def test_larger_existing_future_core_reservation_is_also_preserved(self):
        h=self.h;h.used=2
        for i in range(10):
            h.schedule["games"].append(dict(h.fixture,id=str(401910200+i),home="Later Home "+str(i),
                away="Later Away "+str(i),start=(h.now+dt.timedelta(hours=7)).isoformat()))
        self.assertEqual(h.run_once(),"reference_budget_protected")
        self.assertEqual(h.state["attempts"],[])
        self.assertFalse(any(p.endswith("/odds") for p in h.calls))

    def test_core_capture_remains_first_and_shared_request_retains_references(self):
        self.covered.clear()
        self.assertEqual(self.h.run_once(),"verified")
        a=self.h.state["attempts"][-1]
        self.assertNotIn("purpose",a)
        self.assertEqual(a["requested_markets"],list(collector.STANDARD_MARKETS))
        self.assertEqual(a["reference_quote_count"],1)
        self.assertTrue(any(q["player"]=="Player A" for q in self.h.state["quotes"]))

    def test_initial_then_close_no_duplicate_call_and_hard_two_attempt_limit(self):
        h=self.h
        self.assertEqual(h.run_once(),"reference_collected")
        self.assertEqual(h.state["attempts"][-1]["reference_stage"],"initial")
        self.assertEqual(h.run_once(),"no_eligible_pregame_event")
        h.now=h.tip-dt.timedelta(minutes=13)
        self.book["markets"][0]["last_update"]=h.now.isoformat()
        self.assertEqual(h.run_once(),"reference_collected")
        self.assertEqual(h.state["attempts"][-1]["reference_stage"],"close")
        self.assertEqual(h.state["attempts"][-1]["reference_closing_quotes"],1)
        self.assertEqual(h.run_once(),"reference_daily_limit")
        self.assertEqual(sum(p.endswith("/odds") for p in h.calls),2)
        self.assertEqual(collector.previous_claims(h.state["attempts"],h.event["id"],h.fixture["id"]),[])

    def test_missing_identity_does_not_spend_optional_credits(self):
        self.h.state["quotes"]=[dict(self.h.state["quotes"][0],model_attachment=None)]
        self.assertEqual(self.h.run_once(),"no_eligible_pregame_event")
        self.assertEqual(self.h.calls,[])

    def test_reference_failure_never_discards_valid_core_quotes(self):
        self.covered.clear()
        with patch.object(collector,"normalize_response",side_effect=ValueError("bad reference payload")):
            self.assertEqual(self.h.run_once(),"verified")
        self.assertTrue(any(q["player"]=="Player A" for q in self.h.state["quotes"]))
        self.assertEqual(self.h.state["attempts"][-1]["reference_error"],"normalization_ValueError")

    def test_reference_archive_failure_preserves_core_publication_and_claim(self):
        h=self.h
        self.assertEqual(h.run_once(),"reference_collected")
        original=copy.deepcopy(h.state["quotes"])
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);board=root/"docs/nba_odds_github_board.json"
            bad=root/producer.QUOTE_PATH;bad.parent.mkdir(parents=True)
            bad.write_text('{"schema":"damaged","quotes":[]}')
            with patch.object(collector,"ROOT",root),patch.object(collector,"BOARD",board), \
                    patch.object(collector,"clock",return_value=h.now), \
                    patch.object(collector,"git",return_value=SimpleNamespace(returncode=0)) as git:
                collector.persist(h.state)
            saved=json.loads(board.read_text())
            self.assertEqual(saved["quotes"],original)
            self.assertEqual(saved["attempts"][-1]["credits"],1)
            self.assertNotIn("_market_reference_batches",saved)
            self.assertEqual(json.loads(bad.read_text())["schema"],"damaged")
            self.assertEqual(json.loads((root/producer.STATUS_PATH).read_text())["NBA"]["status"],"storage_unavailable")
            staged=git.call_args_list[0].args
            self.assertIn("docs/nba_odds_github_board.json",staged)
            self.assertIn("docs/market_quote_collection.json",staged)


class NflReferenceCollectorTests(unittest.TestCase):
    def setUp(self):
        self.base=OptionalReferenceCollectorTests("runTest");self.base.setUp()
        self.addCleanup(self.base.doCleanups)
        self.h=self.base.h
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.gid="2026_15_SEA_PHI"
        self.tip=self.h.now+dt.timedelta(minutes=20)
        self.schedule=dict(source="nflverse/nfldata games.csv",season=2026,
            generated_at=self.h.now.isoformat(),game_count=1,games=[dict(game_id=self.gid,home="PHI",away="SEA",
                kickoff_utc=self.tip.isoformat(),status="scheduled",home_score=None,away_score=None)])
        self.card=dict(sport="NFL",game=self.gid,start=self.tip.isoformat(),pid="00-0038543",team="SEA",opp="PHI",
            player="Jaxon Smith-Njigba",stat="REC_YDS",line=99.5,side=1,bookmaker="prizepicks",is_standard=True,
            period="full_game",source="PrizePicks",quote_id="12345",capture=self.h.now.isoformat(),observed=self.h.now.isoformat())
        self.report=dict(schema="DAMES_LEARNING_V1",generated=self.h.now.isoformat(),cards=[self.card])
        self.write_inputs()
        self.context=producer.read_nfl_context(self.root,self.h.now)
        self.event=dict(id="f"*32,sport_key="americanfootball_nfl",home_team="Philadelphia Eagles",away_team="Seattle Seahawks",
            commence_time=self.tip.isoformat())
        self.market=dict(key="player_reception_yds",last_update=self.h.now.isoformat(),outcomes=[
            dict(name=s,description="Jaxon Smith-Njigba",point=99.5,price=p) for s,p in (("Over",-115),("Under",-105))])
        self.payload=dict(self.event,bookmakers=[dict(key="draftkings",markets=[self.market])])
        self.calls=[]

    def write_inputs(self):
        for relative,payload in (("docs/nfl/data/schedule_2026.json",self.schedule),("docs/model_learning.json",self.report)):
            path=self.root/relative;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(payload))

    def get_nfl(self,path,params,key):
        self.calls.append(path)
        if path=="/events":
            return [self.event],{"x-requests-last":"0","x-requests-used":str(self.h.used),"x-requests-remaining":str(500-self.h.used)}
        claim=self.h.commits[-1]["attempts"][-1]
        self.assertEqual(claim["outcome"],"claimed")
        self.assertEqual(claim["sport"],"NFL")
        self.assertEqual(claim["requested_markets"],["player_reception_yds"])
        self.assertEqual(params,{"bookmakers":",".join(collector.BOOKMAKERS),"markets":"player_reception_yds","oddsFormat":"american"})
        self.h.used+=1
        return self.payload,{"x-requests-last":"1","x-requests-used":str(self.h.used),"x-requests-remaining":str(500-self.h.used)}

    def run_once(self):
        h=self.h
        return collector.once("fixture",h.state,h.schedule,h.persist,h.get,h.worker,lambda:h.now,
            nfl_context=self.context,nfl_get=self.get_nfl)

    def test_nfl_receiving_yards_uses_existing_shared_budget_and_exact_identity(self):
        self.assertEqual(self.context["status"],"ready")
        self.assertEqual(self.run_once(),"reference_collected")
        claim=self.h.state["attempts"][-1]
        self.assertEqual(claim["sport"],"NFL")
        self.assertEqual(claim["maximum_reserved"],1)
        q=self.h.state["_market_reference_batches"][-1]["quotes"][0]
        self.assertEqual((q["sport"],q["game"],q["start"],q["pid"],q["stat"]),
            ("NFL",self.gid,self.tip.isoformat(),self.card["pid"],"REC_YDS"))
        self.assertEqual(q["identity_proof"]["source_quote_digest"],producer.digest(self.card))
        self.assertFalse(any(p.endswith("/odds") for p in self.h.calls))
        producer.save_collections(self.root,self.h.state,self.h.now)
        status=json.loads((self.root/producer.STATUS_PATH).read_text())
        self.assertEqual(status["NFL"]["status"],"collected")
        self.assertEqual(status["NFL"]["normalized_quotes"],1)
        self.assertEqual(status["NBA"]["normalized_quotes"],0)

    def test_nfl_exact_start_and_home_away_must_match_without_tolerance(self):
        self.h.state["quotes"]=[]
        self.event["commence_time"]=(self.tip+dt.timedelta(seconds=1)).isoformat()
        self.assertEqual(self.run_once(),"no_eligible_pregame_event")
        self.assertEqual(self.calls,["/events"])
        self.assertEqual(self.h.calls,[])
        self.assertEqual(self.h.state["attempts"],[])

    def test_nfl_ambiguous_name_or_stale_source_schedule_disables_optional_request(self):
        other=dict(self.card,pid="00-0099999",team="PHI",opp="SEA")
        self.report["cards"].append(other);self.write_inputs()
        self.context=producer.read_nfl_context(self.root,self.h.now)
        self.assertEqual(self.context["status"],"unavailable_inputs")
        self.h.state["quotes"]=[]
        self.assertEqual(self.run_once(),"no_eligible_pregame_event")
        self.assertEqual(self.calls,[])
        self.schedule["generated_at"]=(self.h.now-dt.timedelta(hours=25)).isoformat();self.write_inputs()
        self.assertEqual(producer.read_nfl_context(self.root,self.h.now)["status"],"unavailable_inputs")

    def test_nba_core_work_precedes_nfl_even_when_nfl_starts_sooner(self):
        self.base.covered.clear()
        self.assertEqual(self.run_once(),"verified")
        self.assertEqual(self.h.state["attempts"][-1]["sport"],"NBA")
        self.assertEqual(self.calls,[])

    def test_close_priority_and_two_credit_limit_are_shared_between_sports(self):
        # An NFL close is chosen ahead of a later NBA initial observation.
        self.h.now=self.tip-dt.timedelta(minutes=10)
        self.market["last_update"]=self.h.now.isoformat()
        self.assertEqual(self.run_once(),"reference_collected")
        self.assertEqual(self.h.state["attempts"][-1]["sport"],"NFL")
        self.assertEqual(self.h.state["attempts"][-1]["reference_stage"],"close")
        self.assertEqual(self.run_once(),"reference_collected")
        self.assertEqual(self.h.state["attempts"][-1]["sport"],"NBA")
        self.assertEqual(self.run_once(),"reference_daily_limit")
        self.assertEqual(sum(a["maximum_reserved"] for a in self.h.state["attempts"]),2)
        self.assertEqual(sum(p.endswith("/odds") for p in self.calls+self.h.calls),2)

    def test_nfl_obeys_eight_credit_reserve(self):
        self.h.used=4
        self.assertEqual(self.run_once(),"reference_budget_protected")
        self.assertFalse(any(p.endswith("/odds") for p in self.calls))
        self.assertEqual(self.h.state["attempts"],[])

    def test_nfl_transport_failure_keeps_reservation_and_does_not_repeat_initial(self):
        def fail(path,params,key):
            if path.endswith("/odds"):
                self.calls.append(path)
                raise OSError("fixture transport failure")
            return self.get_nfl(path,params,key)
        h=self.h
        self.assertEqual(collector.once("fixture",h.state,h.schedule,h.persist,h.get,h.worker,lambda:h.now,
            nfl_context=self.context,nfl_get=fail),"transport_or_payload_OSError")
        claim=h.state["attempts"][-1]
        self.assertEqual(claim["maximum_reserved"],1)
        self.assertNotIn("credits",claim)
        # An uncertain NFL debit stays reserved and is never retried. The other
        # sport may still use the one remaining shared optional attempt.
        self.assertEqual(self.run_once(),"reference_collected")
        self.assertEqual(h.state["attempts"][-1]["sport"],"NBA")
        self.assertEqual(self.run_once(),"reference_daily_limit")
        self.assertEqual(sum(p.endswith("/odds") for p in self.calls),1)
        self.assertEqual(sum(a["maximum_reserved"] for a in h.state["attempts"]),2)

    def test_frozen_pass_identity_can_survive_current_nfl_card_removal(self):
        from learning.slip_learning import digest,_candidate_id
        leg=dict(self.card,model="A",model_revision="v1",cohort="NFL REC_YDS|source",probability_kind="raw")
        leg.pop("is_standard")
        record=dict(id=_candidate_id(leg),leg=leg,frozen_at=self.h.now.isoformat(),qualified_at_freeze=False,
            selected_at_freeze=False,qualification_reasons=["calibration pending"])
        record["selection_digest"]=digest(record)
        p=self.root/"data/model_lab/slips.json";p.parent.mkdir(parents=True)
        p.write_text(json.dumps(dict(schema="DAMES_PAPER_SLIPS_V1",candidate_records=[record])))
        self.report["cards"]=[];self.write_inputs()
        ctx=producer.read_nfl_context(self.root,self.h.now)
        self.assertEqual(ctx["status"],"ready")
        record["leg"]["pid"]="00-0099999"
        p.write_text(json.dumps(dict(schema="DAMES_PAPER_SLIPS_V1",candidate_records=[record])))
        self.assertEqual(producer.read_nfl_context(self.root,self.h.now)["status"],"unavailable_inputs")


class PilotContinuityTests(unittest.TestCase):
    def setUp(self):
        self.fixture=NflReferenceCollectorTests("runTest")
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.h=self.fixture.h

    def core_receipt(self, before=0, charge=4, **changes):
        now=self.h.now
        claim=dict(sport="NBA",event_id=format(before+1,"032x"),canonical_id=str(401900000+before),
            claimed_at=(now-dt.timedelta(hours=1)).isoformat(),cutoff=(now-dt.timedelta(minutes=20)).isoformat(),
            outcome="verified",maximum_reserved=charge,credits=charge,
            requested_markets=list(collector.STANDARD_MARKETS[:charge]),
            provider_used_before=before,provider_used_after=before+charge)
        claim.update(changes)
        return claim

    def test_each_sport_can_use_one_initial_attempt_under_shared_two_attempt_cap(self):
        # The NBA initial must not prohibit the NFL initial simply because both
        # pilots use the same optional-credit ledger.
        self.assertEqual(self.h.run_once(),"reference_collected")
        self.assertEqual(self.h.state["attempts"][-1]["sport"],"NBA")
        self.assertEqual(self.fixture.run_once(),"reference_collected")
        self.assertEqual(self.h.state["attempts"][-1]["sport"],"NFL")
        self.assertEqual(self.fixture.run_once(),"reference_daily_limit")
        self.assertEqual(sum(a["maximum_reserved"] for a in self.h.state["attempts"]),2)

    def test_unserved_sport_precedes_a_second_optional_observation_for_served_sport(self):
        self.assertEqual(self.h.run_once(),"reference_collected")
        # NBA is now inside its closing window; NFL still needs its first pair.
        tip=self.h.now+dt.timedelta(hours=1)
        self.fixture.context["schedule"]["games"][0]["start"]=tip.isoformat()
        self.fixture.context["identities"][0]["start"]=tip.isoformat()
        self.fixture.event["commence_time"]=tip.isoformat()
        self.fixture.payload["commence_time"]=tip.isoformat()
        self.h.now=self.h.tip-dt.timedelta(minutes=10)
        self.fixture.market["last_update"]=self.h.now.isoformat()
        self.fixture.base.book["markets"][0]["last_update"]=self.h.now.isoformat()
        self.assertEqual(self.fixture.run_once(),"reference_collected")
        self.assertEqual(self.h.state["attempts"][-1]["sport"],"NFL")
        self.assertEqual(self.h.state["attempts"][-1]["reference_stage"],"initial")

    def test_last_optional_slot_waits_for_known_later_sport_window(self):
        self.assertEqual(self.h.run_once(),"reference_collected")
        self.h.now=self.h.tip-dt.timedelta(minutes=10)
        later_tip=self.h.now+dt.timedelta(hours=7)
        context=self.fixture.context
        context["schedule"]["games"][0]["start"]=later_tip.isoformat()
        context["identities"][0]["start"]=later_tip.isoformat()
        self.fixture.event["commence_time"]=later_tip.isoformat()
        self.fixture.payload["commence_time"]=later_tip.isoformat()
        self.fixture.base.book["markets"][0]["last_update"]=self.h.now.isoformat()
        self.assertEqual(self.fixture.run_once(),"reference_later_sport_reserved")
        self.assertEqual(len(self.h.state["attempts"]),1)
        self.assertEqual(sum(p.endswith("/odds") for p in self.h.calls+self.fixture.calls),1)
        self.assertEqual(self.h.state["market_reference_collection"]["NFL"]["status"],"awaiting_window")
        self.h.now=later_tip-collector.COLLECTION_LOOKAHEAD
        self.fixture.market["last_update"]=self.h.now.isoformat()
        self.assertEqual(self.fixture.run_once(),"reference_collected")
        self.assertEqual(self.h.state["attempts"][-1]["sport"],"NFL")
        self.assertEqual(sum(a["maximum_reserved"] for a in self.h.state["attempts"]),2)
        self.assertEqual(self.fixture.run_once(),"reference_daily_limit")

    def test_later_window_reservations_need_current_identity_and_same_budget_day(self):
        context=self.fixture.context
        later_tip=self.h.now+dt.timedelta(hours=7)
        context["schedule"]["games"][0]["start"]=later_tip.isoformat()
        context["identities"][0]["start"]=later_tip.isoformat()
        args=(context["schedule"],self.h.now,context["identities"],"NFL")
        self.assertEqual(len(collector.later_reference_windows(*args)),1)
        self.assertEqual(collector.later_reference_windows(context["schedule"],self.h.now,[],"NFL"),[])
        context["schedule"]["generated_at"]=(self.h.now-dt.timedelta(hours=25)).isoformat()
        self.assertEqual(collector.later_reference_windows(*args),[])
        context["schedule"]["generated_at"]=self.h.now.isoformat()
        tomorrow_tip=self.h.now+dt.timedelta(days=1)
        context["schedule"]["games"][0]["start"]=tomorrow_tip.isoformat()
        context["identities"][0]["start"]=tomorrow_tip.isoformat()
        self.assertEqual(collector.later_reference_windows(*args),[])

    def test_confirmed_core_spend_counts_toward_protected_daily_core_allocation(self):
        self.h.state["attempts"]=[self.core_receipt(),self.core_receipt(4)]
        self.h.used=8
        self.assertEqual(self.fixture.run_once(),"reference_collected")
        claim=self.h.state["attempts"][-1]
        self.assertEqual(claim["sport"],"NFL")
        self.assertEqual(claim["protected_daily_credits"],8)
        self.assertEqual(claim["verified_daily_core_credits"],8)
        self.assertEqual(claim["protected_remaining_core_credits"],0)
        self.assertEqual(self.h.state["credit_upper_bounds"]["daily"],9)
        self.assertEqual(self.h.state["credit_upper_bounds"]["daily_cap"],12)

    def test_later_windows_use_the_same_utc_budget_day_for_equivalent_offsets(self):
        context=self.fixture.context
        now=(self.h.now+dt.timedelta(days=1)).replace(hour=1,minute=30)
        tip=now+dt.timedelta(hours=7)
        context["schedule"]["generated_at"]=now.isoformat()
        results=[]
        for zone in (dt.timezone.utc,dt.timezone(dt.timedelta(hours=-5))):
            encoded=tip.astimezone(zone).isoformat()
            context["schedule"]["games"][0]["start"]=encoded
            context["identities"][0]["start"]=encoded
            results.append(collector.later_reference_windows(
                context["schedule"],now.astimezone(zone),context["identities"],"NFL"))
        self.assertEqual(len(results[0]),1)
        self.assertEqual(results[0],results[1])
        self.assertEqual(results[0][0]["opens_at"],(now+dt.timedelta(hours=1)).isoformat())

    def test_unverified_optional_or_duplicate_debits_cannot_release_core_reserve(self):
        first=self.core_receipt(charge=2)
        self.h.state["attempts"]=[first,copy.deepcopy(first),
            self.core_receipt(2,charge=2,provider_used_after=None),
            self.core_receipt(4,charge=2,purpose="market_reference")]
        self.assertEqual(collector.reference_core_budget(self.h.state,self.h.now),
            {"verified_daily_core_credits":2,"protected_remaining_core_credits":6})
        first["claimed_at"]=(self.h.now+dt.timedelta(seconds=1)).isoformat()
        self.h.state["attempts"]=[first]
        self.assertEqual(collector.reference_core_budget(self.h.state,self.h.now)["protected_remaining_core_credits"],8)

    def test_actual_remaining_scheduled_core_work_is_still_reserved_after_core_spend(self):
        self.h.state["attempts"]=[self.core_receipt(),self.core_receipt(4)]
        self.h.used=8
        for i in range(4):
            self.h.schedule["games"].append(dict(self.h.fixture,id=str(401910200+i),home="Later Home "+str(i),
                away="Later Away "+str(i),start=(self.h.now+dt.timedelta(hours=7)).isoformat()))
        self.assertEqual(self.fixture.run_once(),"reference_budget_protected")
        self.assertFalse(any(p.endswith("/odds") for p in self.fixture.calls+self.h.calls))

    def test_outside_nfl_window_refreshes_reason_without_changing_last_capture_clock(self):
        tip=self.h.now+dt.timedelta(days=1)
        self.fixture.context["schedule"]["games"][0]["start"]=tip.isoformat()
        self.fixture.context["identities"][0]["start"]=tip.isoformat()
        old=(self.h.now-dt.timedelta(hours=3)).isoformat()
        self.h.state["market_reference_collection"]={"NFL":dict(status="skipped",
            reason="Core NBA PrizePicks capture has priority",checked_at=old,last_capture_at=old)}
        self.h.state["quotes"]=[]
        self.assertEqual(self.fixture.run_once(),"no_eligible_pregame_event")
        info=self.h.state["market_reference_collection"]["NFL"]
        self.assertEqual(info["reason"],"reference_not_due")
        self.assertEqual(info["checked_at"],self.h.now.isoformat())
        self.assertEqual(info["last_capture_at"],old)
        self.assertEqual(self.fixture.calls,[])
        self.assertEqual(self.h.calls,[])

    def test_unavailable_nfl_inputs_override_a_previous_success_status(self):
        self.fixture.context=dict(status="unavailable_inputs",reason="NFL schedule is stale",schedule=None,identities=[])
        self.h.state["market_reference_collection"]={"NFL":dict(status="collected",reason="old success")}
        self.h.state["quotes"]=[]
        self.assertEqual(self.fixture.run_once(),"no_eligible_pregame_event")
        info=self.h.state["market_reference_collection"]["NFL"]
        self.assertEqual(info["status"],"unavailable_inputs")
        self.assertEqual(info["reason"],"NFL schedule is stale")
        self.assertEqual(self.fixture.calls,[])

    def test_both_pilots_freeze_and_settle_after_current_references_expire(self):
        from learning import market_learning
        self.assertEqual(self.h.run_once(),"reference_collected")
        self.assertEqual(self.fixture.run_once(),"reference_collected")
        producer.save_collections(self.fixture.root,self.h.state,self.h.now)
        saved=json.loads((self.fixture.root/producer.QUOTE_PATH).read_text())
        cards=[]
        for q in saved["quotes"]:
            cohort=f"v1|{q['sport']} {q['stat']}|A"
            card={k:q[k] for k in ("sport","game","start","pid","team","stat","line","period")}
            card.update(player=q["player"],side=1,is_standard=True,bookmaker="prizepicks",source="prizepicks_partner",
                quote_id="pp-"+q["quote_id"],observed=self.h.now.isoformat(),capture=self.h.now.isoformat(),
                chosen="A",models={"A":q["line"]+2},revision="memory_1",cohort=cohort,
                probability_cohort=cohort,probability_side=1,probability_line=q["line"],probability_model="A",
                p=.7,push_probability=0.,calibrated=None,reasons=["calibration pending"],context={"flags":[]})
            cards.append(card)
        report=dict(schema="DAMES_LEARNING_V1",generated=self.h.now.isoformat(),cards=cards,calibration={})
        state,public=market_learning.build(self.h.now,report,market_quotes=saved)
        self.assertEqual({c["sport"] for c in cards},{"NBA","NFL"})
        self.assertEqual(len(state["records"]),2)
        frozen={r["id"]:copy.deepcopy(market_learning._selection(r)) for r in state["records"]}
        later=max(dt.datetime.fromisoformat(c["start"]) for c in cards)+dt.timedelta(hours=3)
        empty=dict(report,generated=later.isoformat(),cards=[])
        state,pending=market_learning.build(later,empty,state)
        self.assertEqual(sum(x["coverage"]["paired_settled"] for x in pending["sports"].values()),0)
        finals={(c["sport"],c["game"],dt.datetime.fromisoformat(c["start"]),c["team"],c["pid"],c["stat"]):
            c["line"]+(1 if c["sport"]=="NBA" else -1) for c in cards}
        state,settled=market_learning.build(later,empty,state,finals=finals)
        for sport in ("NBA","NFL"):
            self.assertEqual(settled["sports"][sport]["coverage"]["paired_settled"],1)
            self.assertFalse(settled["sports"][sport]["experiment"]["validated"])
        self.assertEqual({r["sport"]:r["settlement_history"][-1]["outcome"] for r in state["records"]},
            {"NBA":"win","NFL":"loss"})
        self.assertEqual({r["id"]:market_learning._selection(r) for r in state["records"]},frozen)


if __name__=="__main__":
    unittest.main()
