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
        self.assertEqual(self.run_once(),"no_eligible_pregame_event")
        self.assertEqual(sum(p.endswith("/odds") for p in self.calls+h.calls),1)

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


if __name__=="__main__":
    unittest.main()
