"""Partner fixture, transport, provenance, merge and credit fallback tests."""
from copy import deepcopy
from datetime import timedelta
from unittest import TestCase
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError

from iphone_bot import nba_partner_board as board
from iphone_bot import nba_odds_github_collector as c
from iphone_bot import nba_market_projection_join as join
from iphone_bot import nba_prospective_comparisons as compare
from iphone_bot import nba_standard_quote_archive as archive
from iphone_bot.tests import test_nba_market_projection_join as model
from iphone_bot.tests import test_nba_odds_github_collector as paid


def ref(kind, key):
    return dict(data=dict(type=kind, id=key))


class Partner(TestCase):
    def setUp(self):
        self.model = m = model.ProjectionJoinTests()
        m.setUp()
        self.now = m.now
        m.game["game_state"] = "pre"
        m.schedule["generated_at"] = self.now.isoformat()
        self.games = board.fixtures(m.schedule, self.now)
        self.row = dict(type="projection", id="1002", attributes=dict(
            odds_type="standard", allowed_wager_types="under_or_over", stat_type="Points",
            is_live=False, in_game=False, is_promo=False, status="pre_game", event_type="team",
            projection_type="Single Stat", description="SAC", line_score=10,
            start_time=m.game["start"], updated_at=m.quote["observed_at"]),
            relationships=dict(game=ref("game", "501"), new_player=ref("new_player", "999"),
                               duration=ref("duration", "11"), league=ref("league", "7")))
        self.body = dict(data=[self.row], meta=dict(current_page=1, total_pages=1), included=[
            dict(type="league", id="7"), dict(type="duration", id="11", attributes=dict(name="Full")),
            dict(type="game", id="501", attributes=dict(is_live=False, status="scheduled", start_time=m.game["start"]),
                 relationships=dict(away_team_data=ref("team","40"), home_team_data=ref("team","51"))),
            dict(type="team", id="40", attributes=dict(abbreviation="NOP")),
            dict(type="team", id="51", attributes=dict(abbreviation="SAC")),
            dict(type="new_player", id="999", attributes=dict(combo=False, league="NBA", name="Zion Williamson", team="NOP"))])

    def capture(self):
        return board.collect(self.games, lambda n:self.body, lambda:self.now)[0]

    def test_verified_offer_and_original_comparison(self):
        m = self.model
        q, = self.capture()
        self.assertEqual(q["source"], "prizepicks_partner")
        self.assertNotEqual(q["provider_updated_at"], q["observed_at"])
        row, = join.attach_rows([q], m.schedule, [m.report], m.injuries, self.now)
        self.assertTrue(compare.valid_comparison(row, self.now))
        self.assertTrue(archive.valid_quote(row, self.now))
        self.assertEqual(row["model_attachment"]["player_id"], "1629627")
        self.assertFalse(row["model_attachment"]["eligible_for_top_picks"])
        self.assertIsNone(join.attachment(dict(q,provider_team="SAC",provider_opponent="NOP"),
                                          m.schedule, [m.report], m.injuries, self.now))
        for change in (dict(source="the_odds_api"),dict(provider_projection_id=""),
                       dict(allowed_wager_types="over"),dict(event_id="a"*32),dict(duration="Half")):
            self.assertFalse(archive.valid_quote(dict(row,**change), self.now))
            self.assertFalse(compare.valid_comparison(dict(row,**change), self.now))

    def test_standard_only_full_game_never_started_or_mismatched(self):
        for change in (dict(is_live=True),dict(in_game=True),dict(status="closed"),dict(is_promo=True),
                       dict(discount_name="taco"),dict(odds_type="demon"),dict(allowed_wager_types=None),
                       dict(allowed_wager_types="over"),dict(description="POR"),dict(stat_type="Fantasy Score"),
                       dict(start_time=self.now.isoformat()),dict(line_score=float("nan"))):
            with patch.dict(self.row["attributes"],change):
                self.assertEqual(self.capture(), [], change)
        self.body["included"][1]["attributes"]["name"]="Half"
        self.assertFalse(self.capture())
        self.body["included"][1]["attributes"]["name"]="Full"
        self.body["included"][2]["attributes"]["start_time"]=self.now.isoformat()
        self.assertFalse(self.capture())

    def test_all_pages_or_nothing_and_conflicting_prices(self):
        page = deepcopy(self.body)
        self.body["meta"]["total_pages"]=2
        page["meta"]=dict(current_page=2,total_pages=2)
        fetch = lambda n: self.body if n==1 else page
        with self.assertRaises(ValueError):
            board.collect(self.games, fetch, lambda:self.now)
        page["data"][0]["id"]="1003"
        page["data"][0]["attributes"]["line_score"]=12.5
        self.assertFalse(board.collect(self.games,fetch,lambda:self.now)[0])
        page["data"][0]["attributes"]["stat_type"]="Assists"
        self.assertEqual(len(board.collect(self.games,fetch,lambda:self.now)[0]),2)
        page["meta"]["total_pages"]=3
        with self.assertRaises(ValueError):
            board.collect(self.games,fetch,lambda:self.now)

    def test_returned_scope_accounts_for_unmodeled_standard_offers_without_modeling_them(self):
        from iphone_bot.nba_partner_scope import audit
        extra=deepcopy(self.row)
        extra["id"]="1003"
        extra["attributes"]["stat_type"]="Fantasy Score"
        extra["attributes"]["line_score"]=31.5
        self.body["data"].append(extra)
        self.body["meta"]["total_count"]=2
        modeled,receipt=board.collect(self.games,lambda n:self.body,lambda:self.now)
        self.assertEqual(len(modeled),1)
        raw=receipt["raw_scope_receipt"]
        result=audit(raw,self.now)
        self.assertTrue(result["returned_scope_complete"])
        self.assertFalse(result["provider_board_complete"])
        self.assertEqual(result["quote_only_or_supported_by_stat"],{"Points":1,"Fantasy Score":1})
        q=raw["standard_rows"][1]["quote"]
        self.assertTrue(q["quote_only"])
        self.assertEqual(q["line"],31.5)
        self.assertIsNone(q["market_key"])
        self.assertIsNone(q["model_projection"])
        self.assertFalse(archive.valid_quote(q,self.now))
        for mutation in (
            lambda x:x.update(declared_total_count=None),
            lambda x:x.update(declared_pages=True),
            lambda x:x.update(declared_pages=2),
            lambda x:x.update(page_counts=[True]),
            lambda x:x["standard_rows"].pop(),
            lambda x:x["standard_rows"][1].update(provider_projection_id="1002"),
            lambda x:x["standard_rows"][1]["quote"].update(market_key="player_points"),
            lambda x:x["standard_rows"][1]["quote"].update(hit_estimate=99),
        ):
            bad=deepcopy(raw)
            mutation(bad)
            self.assertFalse(audit(bad,self.now)["returned_scope_complete"])
        self.assertFalse(audit(raw,self.now+timedelta(minutes=91))["returned_scope_complete"])
        extra["attributes"]["allowed_wager_types"]="over"
        _,receipt=board.collect(self.games,lambda n:self.body,lambda:self.now)
        result=audit(receipt["raw_scope_receipt"],self.now)
        self.assertFalse(result["returned_scope_complete"])
        self.assertEqual(result["excluded_standard_by_reason"],{"ineligible_offer":1})

    def test_refresh_preserves_original_on_partial_feed_and_deduplicates_cross_source(self):
        q, = self.capture()
        self.assertFalse(board.due(q,q,self.now+timedelta(minutes=12)))
        self.assertTrue(board.due(q,dict(q,line=11),self.now))
        paid_row = dict(self.model.quote, observed_at=(self.now-timedelta(minutes=3)).isoformat())
        # Use the original provider's spelling of the same scheduled tip.
        saved = archive.freeze([paid_row],"2026-12-13",self.now)
        current = c.merge_snapshot([paid_row],[q],self.now)
        self.assertEqual(current,[q])
        self.assertEqual(c.merge_snapshot(current,[],self.now),[q])
        result = archive.freeze(current,"2026-12-13",self.now,saved)
        self.assertEqual(len(archive.validate_archive(result,"2026-12-13")),2)
        self.assertEqual(len(saved["records"]),1)

    def test_free_coverage_avoids_paid_requests_and_falls_back_for_gaps(self):
        runner = paid.SharedCollectorTests()
        runner.setUp()
        fixture = runner.fixture
        fixture.update(away_abbreviation="NOP",home_abbreviation="SAC")
        tip = runner.tip.isoformat()
        now = runner.now.isoformat()
        first, = self.capture()
        rows = [dict(first, canonical_game_id=fixture["id"],matchup="Away @ Home",event_start=tip,
                     market_key=k,provider_start_time=tip,observed_at=now,captured_at=now,provider_updated_at=now)
                for k in c.STANDARD_MARKETS]
        rows[-1].update(provider_team="SAC",provider_opponent="NOP",player="Another Player")
        detail = dict(start=tip,teams=["NOP","SAC"],markets={k:1 for k in c.STANDARD_MARKETS})
        runner.state.update(quotes=rows,partner_coverage=dict(status="observed", checked_at=now,
                            games={fixture["id"]:detail}))
        self.assertEqual(runner.run_once(),"no_eligible_pregame_event")
        self.assertEqual(runner.calls,[])
        detail["teams"]=["NOP"]
        self.assertFalse(c.partner_markets(runner.state,runner.schedule,runner.now))
        detail["teams"].append("SAC")
        detail["markets"]["player_points"]=0
        runner.run_once()
        self.assertEqual(runner.state["attempts"][0]["requested_markets"],["player_points"])
        self.assertEqual(runner.state["attempts"][0]["maximum_reserved"],1)

    def test_tomorrow_and_strict_cutoff(self):
        schedule=deepcopy(self.model.schedule)
        game=schedule["games"][0]
        for minutes,eligible in ((25*60,True),(31*60,False),(1,False),(0,False)):
            game["start"]=(self.now+minutes*c.MIN).isoformat()
            self.assertEqual(bool(board.fixtures(schedule,self.now)),eligible)
        schedule["coverage_complete"]=False
        with self.assertRaises(ValueError):
            board.fixtures(schedule,self.now)

    def early_runner(self):
        r=paid.SharedCollectorTests()
        r.setUp()
        r.tip=r.now+timedelta(hours=19)
        start=r.tip.isoformat()
        r.fixture.update(start=start)
        r.event.update(commence_time=start)
        r.data.update(commence_time=start)
        r.schedule["games"].append(dict(r.fixture,id="401910099",away="Other",home="Opponent"))
        q,=self.capture()
        q.update(canonical_game_id="401910099",event_start=start,provider_start_time=start,
            observed_at=r.now.isoformat(),captured_at=r.now.isoformat(),provider_updated_at=r.now.isoformat(),
            matchup="Other @ Opponent")
        r.state["quotes"]=[q]
        r.state["partner_coverage"]=dict(status="observed",pages=1,checked_at=r.now.isoformat(),games={
            "401910099":dict(start=start,teams=["NOP","SAC"],markets={"player_points":10}),
            r.fixture["id"]:dict(start=start,teams=[],markets=dict.fromkeys(c.STANDARD_MARKETS,0),
                                  empty_since=(r.now-timedelta(minutes=15)).isoformat())})
        return r

    def test_early_backup_only_for_repeat_zeros_in_a_published_slate(self):
        r=self.early_runner()
        self.assertEqual(c.early_gaps(r.state,r.schedule,r.now),{r.fixture["id"]})
        receipt=r.state["partner_coverage"]
        for change in [dict(status="unavailable"),dict(pages=0),dict(checked_at=(r.now-60*c.MIN).isoformat())]:
            with patch.dict(receipt,change):
                self.assertFalse(c.early_gaps(r.state,r.schedule,r.now))
        gap=receipt["games"][r.fixture["id"]]
        with patch.dict(gap,empty_since=(r.now-2*c.MIN).isoformat()):
            self.assertEqual(c.early_gaps(r.state,r.schedule,r.now),{r.fixture["id"]})
        for change in [dict(teams=["BOS"]),dict(empty_since=r.now.isoformat()),dict(markets={}),
                       dict(start=(r.tip+c.MIN).isoformat())]:
            with patch.dict(gap,change):
                self.assertFalse(c.early_gaps(r.state,r.schedule,r.now))
        with patch.dict(r.state,quotes=[]):
            self.assertFalse(c.early_gaps(r.state,r.schedule,r.now))
        self.assertEqual(r.run_once(),"verified")
        claim,=r.state["attempts"]
        self.assertTrue(claim["early_gap"])
        self.assertEqual(claim["requested_markets"],list(c.STANDARD_MARKETS))
        self.assertEqual(claim["credits"],1)
        self.assertEqual(len(r.state["quotes"]),2)
        self.assertEqual(r.run_once(),"no_eligible_pregame_event")

    def test_early_empty_preserves_normal_six_hour_attempt_only_after_verified_zero_charge(self):
        r=self.early_runner()
        def get(path,params,key):
            if path=="/events":return r.get(path,params,key)
            self.assertEqual(r.commits[-1]["attempts"][-1]["outcome"],"claimed")
            return {**r.event,"bookmakers":[]},{"x-requests-last":"0","x-requests-used":"1","x-requests-remaining":"499"}
        self.assertEqual(c.once("fixture",r.state,r.schedule,r.persist,get,r.worker,lambda:r.now),"no_verified_rows")
        claims=r.state["attempts"]
        self.assertEqual(r.run_once(),"no_eligible_pregame_event")
        self.assertTrue(c.claim_blocks(claims,r.tip-timedelta(hours=7),r.tip))
        six=r.tip-timedelta(hours=6)
        self.assertFalse(c.claim_blocks(claims,six,r.tip))
        self.assertEqual(len(c.match([r.event],dict(r.schedule,generated_at=six.isoformat()),six,claims)),1)
        for updates in (dict(credits=1),dict(credits=None),dict(outcome="claimed")):
            self.assertTrue(c.claim_blocks([dict(claims[0],**updates)],six,r.tip))
        claims.append(dict(claims[0],early_gap=False,claimed_at=six.isoformat()))
        self.assertTrue(c.claim_blocks(claims,r.tip-91*c.MIN,r.tip))
        self.assertFalse(c.claim_blocks(claims,r.tip-90*c.MIN,r.tip))
        claims.append(dict(claims[-1],claimed_at=(r.tip-90*c.MIN).isoformat()))
        self.assertFalse(c.claim_blocks(claims,r.tip-20*c.MIN,r.tip))
        claims.append(dict(claims[-1],claimed_at=(r.tip-20*c.MIN).isoformat()))
        self.assertTrue(c.claim_blocks(claims,r.tip-3*c.MIN,r.tip))

    def test_early_backup_leaves_four_credits_for_normal_games(self):
        r=self.early_runner()
        r.used=8
        self.assertEqual(r.run_once(),"internal_budget_blocked")
        self.assertEqual(r.calls,["/events"])
        self.assertFalse(r.state["attempts"])

    def test_provider_diagnostics_distinguish_missing_game_and_nonstandard_lines(self):
        self.row["attributes"]["odds_type"]="demon"
        out,proof=board.collect(self.games,lambda page:self.body,lambda:self.now)
        self.assertFalse(out)
        gid=self.model.game["id"]
        self.assertEqual(proof["offer_types"][gid],{"other_tier":1})
        self.assertIn(gid,proof["listed_games"])
        self.assertEqual(proof["raw_games"][gid],1)
        self.body["data"].clear()
        self.body["included"].clear()
        out,proof=board.collect(self.games,lambda page:self.body,lambda:self.now)
        self.assertNotIn(gid,proof["listed_games"])

    def test_partial_tomorrow_board_keeps_quarter_hour_checks(self):
        r=self.early_runner()
        games={("NOP","SAC",r.tip):r.schedule["games"][0],
               ("BOS","BKN",r.tip):r.schedule["games"][1]}
        receipt=r.state["partner_coverage"]
        self.assertEqual(board.refresh_interval(games,receipt,r.now),12)
        self.assertEqual(board.refresh_interval(games,dict(receipt,status="unavailable"),r.now),55)
        receipt["games"][r.fixture["id"]]["markets"]["player_points"]=1
        self.assertEqual(board.refresh_interval(games,receipt,r.now),12)
        for d in receipt["games"].values():
            d["markets"]=dict.fromkeys(c.STANDARD_MARKETS,1)
        self.assertEqual(board.refresh_interval(games,receipt,r.now),55)
        self.assertEqual(board.refresh_interval(games,receipt,r.tip-30*c.MIN),12)

    def test_verified_active_goblins_use_bounded_existing_wake_interval(self):
        self.row["attributes"].update(odds_type="goblin", allowed_wager_types="over")
        _, receipt = board.collect(self.games, lambda page:self.body, lambda:self.now)
        tip = next(iter(self.games))[2]
        # Move the verified schedule and offer together to the distant-slate
        # case, using the real provider parser and its original clocks.
        tip = self.now + 12*60*c.MIN
        self.model.game["start"] = tip.isoformat()
        self.body["included"][2]["attributes"]["start_time"] = tip.isoformat()
        self.row["attributes"]["start_time"] = tip.isoformat()
        games = board.fixtures(self.model.schedule,self.now)
        _, receipt = board.collect(games, lambda page:self.body, lambda:self.now)
        gid = str(self.model.game["id"])
        receipt["games"] = {gid:dict(start=tip.isoformat(),markets=dict.fromkeys(c.STANDARD_MARKETS,1))}
        self.assertTrue(receipt["goblin_scope_receipt"]["candidates"])
        self.assertEqual(board.refresh_interval(games,receipt,self.now),25)
        for patch in (dict(status="unavailable",http_status=429), dict(status="unavailable",http_status=403),
                      dict(status="unavailable",http_status=401)):
            self.assertEqual(board.refresh_interval(games,dict(receipt,**patch),self.now),55)
        for patch in (dict(status="unavailable"),dict(source="other"),dict(checked_at=(self.now-c.MIN).isoformat()),
                      dict(candidates=[])):
            other=deepcopy(receipt)
            other["goblin_scope_receipt"].update(patch)
            self.assertEqual(board.refresh_interval(games,other,self.now),55)
        other=deepcopy(receipt)
        other["goblin_scope_receipt"]["candidates"][0]["game_id"]="401999999"
        self.assertEqual(board.refresh_interval(games,other,self.now),55)

    def test_actual_timeout_receipt_keeps_bounded_short_recovery(self):
        now = archive.moment("2026-12-18T07:30:00Z")
        tip = archive.moment("2026-12-19T01:00:00Z")
        games = {("LAL", "MIN", tip): {"id": "401910142"}}
        failed = {"status": "unavailable", "error": "TimeoutError",
                  "checked_at": "2026-12-18T07:17:44.350898+00:00",
                  "last_success": "2026-12-18T07:02:05.519587+00:00"}
        self.assertEqual(board.refresh_interval(games, failed, now), 12)
        self.assertLess(archive.moment(failed["checked_at"]), now-12*c.MIN)
        later = archive.moment("2026-12-18T08:33:00Z")
        repeated = dict(failed, checked_at=(later-c.MIN).isoformat())
        self.assertEqual(board.refresh_interval(games, repeated, later), 55)
        self.assertEqual(board.refresh_interval({}, failed, now), 55)
        for error, code in (("HTTPError", 429), ("HTTPError", 403), ("HTTPError", 401),
                            ("HTTPError", 400), ("ValueError", None), ("HTTPError", None)):
            hold = dict(failed, error=error, http_status=code)
            self.assertEqual(board.refresh_interval(games, hold, now), 55)
            self.assertEqual(board.refresh_interval(games, hold, tip-30*c.MIN), 55)
        self.assertEqual(board.refresh_interval(games, dict(failed, error="HTTPError", http_status=503), now), 12)
        self.assertEqual(board.refresh_interval(games, dict(failed, last_success=(now+c.MIN).isoformat()), now), 55)
        near = {("LAL", "MIN", now+60*c.MIN): {"id": "401910142"}}
        for success in (now+c.MIN, now-91*c.MIN):
            self.assertEqual(board.refresh_interval(near, dict(failed, last_success=success.isoformat()), now), 55)

    def test_failed_recovery_preserves_original_observations_and_budget(self):
        now = archive.moment("2026-12-18T07:30:00Z")
        failed = {"status": "unavailable", "error": "TimeoutError",
                  "checked_at": "2026-12-18T07:17:44.350898+00:00",
                  "last_success": "2026-12-18T07:02:05.519587+00:00"}
        game = dict(id="401910142", start="2026-12-19T01:00:00Z", game_state="pre",
                    away="Los Angeles Lakers", home="Minnesota Timberwolves",
                    away_abbreviation="LAL", home_abbreviation="MIN")
        initial = dict(schema=1, attempts=[], quotes=[{"captured_at": "2026-12-18T06:02:06Z"}],
            generated_at="2026-12-18T07:02:05Z", partner_coverage=failed,
            credit_upper_bounds={"monthly":152,"daily":0,"monthly_cap":450,"daily_cap":12})
        schedule = dict(coverage_complete=True, generated_at=now.isoformat(), games=[game])
        with TemporaryDirectory() as directory:
            root = Path(directory); saved = root/"board.json"; fixture = root/"schedule.json"
            saved.write_text(board.json.dumps(initial)); fixture.write_text(board.json.dumps(schedule))
            published = []
            with patch.object(c, "BOARD", saved), patch.object(c, "SCHEDULE", fixture), \
                    patch.object(c, "clock", return_value=now), patch("builtins.print"), \
                    patch.object(c, "persist", side_effect=lambda state:published.append(deepcopy(state))), \
                    patch.object(board, "collect", side_effect=TimeoutError("transport timeout")) as fetch:
                board.run(publish=True)
                self.assertEqual(fetch.call_count, 1)
            result, = published
            for key in ("quotes", "attempts", "generated_at", "credit_upper_bounds"):
                self.assertEqual(result[key], initial[key])
            self.assertEqual(result["partner_coverage"]["last_success"], failed["last_success"])
            self.assertEqual(result["partner_coverage"]["checked_at"], now.isoformat())
            self.assertNotIn("raw_scope_receipt", result["partner_coverage"])
            # An immediate wake cannot turn the retry into a request loop.
            saved.write_text(board.json.dumps(result))
            with patch.object(c, "BOARD", saved), patch.object(c, "SCHEDULE", fixture), \
                    patch.object(c, "clock", return_value=now+c.MIN), patch("builtins.print"), \
                    patch.object(c, "persist") as publish, patch.object(board, "collect") as fetch:
                board.run(publish=True)
                fetch.assert_not_called(); publish.assert_not_called()
            # Preserve explicit HTTP rejection separately from transport errors.
            saved.write_text(board.json.dumps(initial))
            with patch.object(c, "BOARD", saved), patch.object(c, "SCHEDULE", fixture), \
                    patch.object(c, "clock", return_value=now), patch("builtins.print"), \
                    patch.object(c, "persist", side_effect=lambda state:published.append(deepcopy(state))), \
                    patch.object(board, "collect", side_effect=HTTPError(board.URL, 429, "limited", {}, None)):
                board.run(publish=True)
            self.assertEqual(published[-1]["partner_coverage"]["http_status"], 429)

    def test_rate_limit_cannot_be_bypassed_by_tip_boundary_or_model_refresh(self):
        now = archive.moment("2026-12-18T07:30:00Z")
        game = dict(id="401910142", start=(now+45*c.MIN).isoformat(), game_state="pre",
                    away="Los Angeles Lakers", home="Minnesota Timberwolves",
                    away_abbreviation="LAL", home_abbreviation="MIN")
        failed = dict(status="unavailable", error="HTTPError", http_status=429,
            checked_at=(now-c.MIN).isoformat(), last_success=(now-20*c.MIN).isoformat())
        initial = dict(schema=1, attempts=[], quotes=[], partner_coverage=failed)
        with TemporaryDirectory() as directory:
            saved = Path(directory)/"board.json"; fixture = Path(directory)/"schedule.json"
            saved.write_text(board.json.dumps(initial))
            fixture.write_text(board.json.dumps(dict(coverage_complete=True, generated_at=now.isoformat(), games=[game])))
            for model_refresh in (False, True):
                with patch.object(c, "BOARD", saved), patch.object(c, "SCHEDULE", fixture), \
                        patch.object(c, "clock", return_value=now), patch("builtins.print"), \
                        patch.object(c, "persist") as publish, patch.object(board, "collect") as fetch:
                    board.run(publish=True, injury_refresh=model_refresh)
                    fetch.assert_not_called(); publish.assert_not_called()
            # A successful observation retains the existing legitimate refresh
            # exceptions; only failure cooldowns gain this protection.
            initial["partner_coverage"] = dict(status="observed", listed_games=[game["id"]],
                checked_at=(now-c.MIN).isoformat(), last_success=(now-c.MIN).isoformat())
            saved.write_text(board.json.dumps(initial))
            for model_refresh in (False, True):
                with patch.object(c, "BOARD", saved), patch.object(c, "SCHEDULE", fixture), \
                        patch.object(c, "clock", return_value=now), patch("builtins.print"), \
                        patch.object(c, "persist"), patch.object(board, "collect", side_effect=TimeoutError) as fetch:
                    board.run(publish=True, injury_refresh=model_refresh)
                    self.assertEqual(fetch.call_count, 1)

    def partial_runner(self):
        r=self.early_runner()
        gid=r.fixture["id"]
        r.fixture.update(away_abbreviation="NOP",home_abbreviation="SAC")
        prior=r.state["partner_coverage"]
        q=r.state["quotes"][0]
        for market in c.STANDARD_MARKETS:
            if market=="player_assists":continue
            r.state["quotes"].append(dict(q,market_key=market,canonical_game_id=gid,matchup="Away @ Home"))
        r.state["quotes"][-1].update(provider_team="SAC",provider_opponent="NOP",player="Other Player")
        detail=prior["games"][gid]
        detail.update(teams=["NOP","SAC"],markets={k:int(k!="player_assists") for k in c.STANDARD_MARKETS})
        previous=deepcopy(prior)
        previous["checked_at"]=(r.now-15*c.MIN).isoformat()
        detail["missing_market_since"]=board.missing_market_since(previous,gid,detail,r.now)
        r.data["bookmakers"][0]["markets"][0]["key"]="player_assists"
        return r,detail

    def test_partial_probe_only_fetches_confirmed_missing_assists(self):
        r, detail=self.partial_runner()
        self.assertEqual(r.run_once(),"verified")
        claim,=r.state["attempts"]
        self.assertTrue(claim["early_market_gap"])
        self.assertEqual(claim["requested_markets"],["player_assists"])
        self.assertEqual(claim["maximum_reserved"],1)
        r.run_once()
        self.assertEqual(len(r.state["attempts"]),1)

    def test_no_market_probe_on_single_zero_wrong_fixture_stale_or_thin_budget(self):
        for mode in ("once","tip","stale","budget","team","prior"):
            r, detail=self.partial_runner()
            if mode=="once":detail["missing_market_since"]["player_assists"]=r.now.isoformat()
            if mode=="tip":detail["start"]=(r.tip+c.MIN).isoformat()
            if mode=="stale":r.state["partner_coverage"]["checked_at"]=(r.now-40*c.MIN).isoformat()
            if mode=="budget":r.used=8
            if mode=="team":detail["teams"]=["SAC"]
            if mode=="prior":r.state["attempts"].append(dict(canonical_id=r.fixture["id"],outcome="claimed"))
            r.run_once()
            self.assertFalse(any(path.endswith("/odds") for path in r.calls),mode)

    def test_fresh_same_line_on_clearance_recomputes_and_keeps_original(self):
        m=self.model
        q,=self.capture()
        def report(status,minutes):
            return dict(m.injuries,report_issued_at=(self.now+minutes*c.MIN).isoformat(),
                        players=[dict(player_id="1629627",team="NOP",game_date="2026-12-13",status=status)])
        injury=report("QUESTIONABLE",-4)
        original,=join.attach_rows([q],m.schedule,[m.report],injury,self.now)
        self.assertIsNone(original["model_attachment"]["probability"])
        first=compare.freeze([original],now=self.now)
        old={c.snapshot_key(q):original}
        later=self.now+5*c.MIN
        updated=dict(q,observed_at=later.isoformat(),captured_at=later.isoformat())
        m.report["prediction_versions"]=[dict(m.prediction,projection=11,
            captured_at=(self.now+3*c.MIN).isoformat())]
        available=report("AVAILABLE",2)
        def select(injuries, prior=old):
            rows=join.attach_rows([updated],m.schedule,[m.report],injuries,later)
            return board.select_observations(prior,rows,injuries,later)
        self.assertFalse(board.due(original,updated,later))
        rows,events=select(available)
        self.assertEqual(events,{"cleared":1,"with_estimate":1})
        current,=rows
        self.assertEqual(current["model_attachment"]["projection"],11)
        self.assertEqual(current["model_attachment"]["probability"]["more"],.75)
        self.assertEqual(compare.freeze(rows,first,now=later),first)
        self.assertIsNone(first["records"][0]["quote"]["model_attachment"]["probability"])
        self.assertEqual(board.select_observations(old,[],available,later),([],{}))
        self.assertEqual(board.select_observations(old,rows,available,m.now+45*c.MIN),([],{}))
        for source in (report("AVAILABLE",10),report("AVAILABLE",-15),report("AVAILABLE",-120),
                       report("QUESTIONABLE",2),dict(available,players=[])):
            self.assertEqual(select(source),([],{}))
        rows,events=select(report("OUT",2))
        self.assertEqual(events,{"out_withheld":1})
        self.assertNotIn("model_attachment",rows[0])
        prior={c.snapshot_key(q):current}
        self.assertEqual(select(available,prior),([],{}))

    def test_distant_partial_offer_stays_fresh_until_backup_decision(self):
        r,_=self.partial_runner()
        gid=r.fixture["id"]
        original=[q for q in r.state["quotes"] if q["canonical_game_id"]==gid]
        existing={c.snapshot_key(q):q for q in original}
        now=r.now+95*c.MIN
        fresh=[dict(q,observed_at=now.isoformat(),captured_at=now.isoformat()) for q in original]
        checks=board.partial_rechecks(fresh,[],now)
        self.assertEqual(checks,{gid})
        self.assertFalse(board.partial_rechecks(fresh,[{"canonical_id":gid}],now))
        self.assertFalse(board.partial_rechecks(fresh[:-1],[],now))
        self.assertFalse(board.partial_rechecks(fresh+[dict(fresh[0],market_key="player_assists")],[],now))
        self.assertEqual(board.select_observations(existing,fresh,{},now,checks)[0],fresh)
        self.assertEqual(board.select_observations(existing,fresh,{},now)[0],[])
        self.assertEqual(board.select_observations(existing,[],{},now,checks)[0],[])

    def test_first_eligible_model_uses_actual_repeat_without_rewriting_original_quote(self):
        m = self.model
        original, = self.capture()
        saved = archive.freeze([original], "2026-12-13", self.now)
        before = deepcopy(saved)
        m.prediction["captured_at"] = (self.now+3*c.MIN).isoformat()
        later = self.now+5*c.MIN
        # The forecast cannot be attached to the original, earlier quote.
        old, = join.attach_rows([original], m.schedule, [m.report], m.injuries, later)
        self.assertNotIn("model_attachment", old)
        fresh, = board.collect(self.games, lambda page:self.body, lambda:later)[0]
        observed = join.attach_rows([fresh], m.schedule, [m.report], m.injuries, later)
        existing = {c.snapshot_key(original): original}
        self.assertFalse(board.due(original, fresh, later))
        chosen, events = board.select_observations(existing, observed, m.injuries, later)
        self.assertEqual(events, {"first_eligible_forecast":1, "with_estimate":1})
        self.assertEqual(len(chosen), 1)
        self.assertEqual(chosen[0]["captured_at"], later.isoformat())
        self.assertEqual(chosen[0]["model_attachment"]["forecast_captured_at"], m.prediction["captured_at"])
        current = c.merge_snapshot([original], chosen, later)
        updated = archive.freeze(current, "2026-12-13", later, saved)
        self.assertEqual(saved, before)
        self.assertIn(before["records"][0], updated["records"])
        self.assertEqual(len(updated["records"]), 2)
        frozen = compare.freeze(chosen, now=later)
        self.assertEqual(len(frozen["records"]), 1)
        self.assertEqual(frozen["records"][0]["quote"]["captured_at"], later.isoformat())
        # Another report render or an empty/failed collection cannot renew it.
        self.assertEqual(board.select_observations(existing, [], m.injuries, later), ([], {}))
        self.assertEqual(board.select_observations(existing, [old], m.injuries, later), ([], {}))
        again = later+c.MIN
        same, = board.collect(self.games, lambda page:self.body, lambda:again)[0]
        same = join.attach_rows([same], m.schedule, [m.report], m.injuries, again)
        self.assertEqual(board.select_observations({c.snapshot_key(current[0]):current[0]},
                                                   same, m.injuries, again), ([], {}))

    def test_first_comparison_bypass_rejects_future_replayed_or_invalid_evidence(self):
        m = self.model
        original, = self.capture()
        later = self.now+5*c.MIN
        m.prediction["captured_at"] = (self.now+3*c.MIN).isoformat()
        fresh, = board.collect(self.games, lambda page:self.body, lambda:later)[0]
        good, = join.attach_rows([fresh], m.schedule, [m.report], m.injuries, later)
        existing = {c.snapshot_key(original):original}
        for change in (
            lambda q:q.update(captured_at=self.now.isoformat(), observed_at=self.now.isoformat()),
            lambda q:q.update(captured_at=(later+c.MIN).isoformat()),
            lambda q:q["model_attachment"].update(forecast_captured_at=(later+c.MIN).isoformat()),
            lambda q:q["model_attachment"].update(player="Another Player"),
            lambda q:q["model_attachment"].update(calibrated=True),
        ):
            bad = deepcopy(good)
            change(bad)
            self.assertEqual(board.select_observations(existing, [bad], m.injuries, later), ([], {}))

    def test_saved_market_does_not_hide_failed_backup_for_another(self):
        r,_=self.partial_runner()
        r.used=8
        self.assertEqual(r.run_once(),"internal_budget_blocked")
        history=r.state["capture_diagnostics"]["games"][r.fixture["id"]]["history"]
        coverage=history[-1]["market_coverage"]
        self.assertEqual(coverage["player_points"],{"saved":1,"backup":"not_requested"})
        self.assertEqual(coverage["player_assists"],{"saved":0,"backup":"budget_blocked"})
