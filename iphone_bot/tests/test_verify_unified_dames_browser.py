import json
import unittest
from pathlib import Path
import subprocess
from iphone_bot.verify_unified_dames_browser import assess, assess_live_order, assess_confidence, assess_pace, assess_market_render

def market_audit(count=1, groups=None):
    return dict(expected=count,rendered=count,expected_groups=count if groups is None else groups,
                rendered_groups=count if groups is None else groups,hidden=0,missing=0,unexpected=0,
                duplicates=0,group_order_matches=True,honest_empty=count==0)


def assess_fixture(nba,nfl,*args,**kwargs):
    """Live/feed cases below assume a separately verified rendered market set."""
    return assess({**nba,"market_render":market_audit(nba.get("rendered",0))},
                  {**nfl,"market_render":market_audit(nfl.get("rendered",0))},*args,**kwargs)


class MarketRenderTests(unittest.TestCase):
    def test_grouped_cards_retain_all_source_markets(self):
        self.assertEqual(assess_market_render(market_audit(3,2)),[])
    def test_zero_old_selector_count_cannot_hide_real_source_rows(self):
        self.assertIn("MARKET_RENDER_MISMATCH",assess_market_render({**market_audit(3,2),"rendered":0}))
    def test_missing_replaced_duplicate_hidden_or_misgrouped_tiles_fail(self):
        for changes in ({"missing":1},{"unexpected":1},{"duplicates":1},{"hidden":1},
                        {"rendered_groups":1},{"group_order_matches":False}):
            self.assertIn("MARKET_RENDER_MISMATCH",assess_market_render({**market_audit(3,2),**changes}))
    def test_zero_requires_actual_empty_eligible_set_and_honest_notice(self):
        self.assertEqual(assess_market_render(market_audit(0)),[])
        self.assertIn("MARKET_EMPTY_STATE_MISSING",assess_market_render({**market_audit(0),"honest_empty":False}))
        self.assertIn("MARKET_COVERAGE_NOT_TESTED",assess_market_render({}))


class UnifiedBrowserAssessmentTests(unittest.TestCase):
    def test_nonempty_saved_source_cannot_be_hidden_by_empty_tracker(self):
        result=assess_fixture({"selected":"NBA","loaded":True,"rows":12,"rendered":0,"live_expected":0},
                              {"selected":"NFL","loaded":True,"rows":18,"rendered":5,"live_expected":0},[],
                              app_title="Dame's Picks · NBA + NFL")
        self.assertIn("NBA_NO_RENDERED_PICK_CARDS",result["reasons"])
    def test_both_sports_rendered(self):
        result=assess_fixture({"selected":"NBA","loaded":True,"rows":12,"rendered":4,"live_expected":0},
                      {"selected":"NFL","loaded":True,"rows":18,"rendered":5,"live_expected":0},[],
                      app_title="Dame's Picks · NBA + NFL")
        self.assertEqual(result["status"],"READY")
    def test_nfl_missing_is_not_hidden_by_nba(self):
        result=assess_fixture({"selected":"NBA","loaded":True,"rows":12,"rendered":4,"live_expected":0},
                      {"selected":"NFL","loaded":True,"rows":0,"rendered":0,"live_expected":0},[],
                      app_title="Dame's Picks · NBA + NFL")
        self.assertIn("NFL_NO_SAVED_RECORDS",result["reasons"])
    def test_old_single_sport_page_rejected(self):
        result=assess_fixture({"selected":"NBA","loaded":True,"rows":1,"rendered":1,"live_expected":0},
                      {"selected":"NFL","loaded":True,"rows":1,"rendered":1,"live_expected":0},[],
                      app_title="Sports-Bot · NBA Prop Board")
        self.assertIn("NOT_UNIFIED_APP",result["reasons"])
    def test_partial_nfl_shard_is_degraded_even_when_cards_show(self):
        result=assess_fixture({"selected":"NBA","loaded":True,"rows":12,"rendered":4,"live_expected":0,"errors":[]},
                      {"selected":"NFL","loaded":True,"rows":18,"rendered":5,"live_expected":0,
                       "errors":["NFL feed partially loaded"]},[],
                      app_title="Dame's Picks · NBA + NFL")
        self.assertIn("NFL_REQUIRED_FEED_ERRORS",result["reasons"])
    def test_missing_nba_ledger_not_masked_by_archived_quote_cards(self):
        result=assess_fixture({"selected":"NBA","loaded":True,"rows":12,"rendered":4,"live_expected":0,
                       "errors":["NBA frozen ledger unavailable"]},
                      {"selected":"NFL","loaded":True,"rows":18,"rendered":5,"live_expected":0},[],
                      app_title="Dame's Picks · NBA + NFL")
        self.assertIn("NBA_REQUIRED_FEED_ERRORS",result["reasons"])
    def test_started_nba_missing_live_totals_fails_despite_archive_cards(self):
        r=assess_fixture({"selected":"NBA","loaded":True,"rows":697,"rendered":697,
                  "live_expected":1,"live_missing":1,"score_missing":1,
                  "player_missing":1,"errors":[]},
                 {"selected":"NFL","loaded":True,"rows":364,"rendered":364,
                  "live_expected":0},[],app_title="Dame's Picks · NBA + NFL")
        self.assertEqual(r["status"],"DEGRADED")
        self.assertIn("NBA_STARTED_GAMES_MISSING_LIVE_DATA",r["reasons"])
        self.assertIn("NBA_STARTED_GAMES_MISSING_SCORES",r["reasons"])
        self.assertIn("NBA_STARTED_GAMES_MISSING_PLAYERS",r["reasons"])

    def test_active_leagues_with_fresh_scores_and_players_can_pass(self):
        r=assess_fixture({"selected":"NBA","loaded":True,"rows":100,"rendered":100,
                  "live_expected":2,"live_missing":0,"score_missing":0,
                  "player_missing":0},
                 {"selected":"NFL","loaded":True,"rows":100,"rendered":100,
                  "live_expected":1,"live_missing":0,"score_missing":0,
                  "player_missing":0},[],app_title="Dame's Picks · NBA + NFL")
        self.assertEqual(r["status"],"READY")

    def test_missing_live_contract_must_not_pass(self):
        r=assess_fixture({"selected":"NBA","loaded":True,"rows":10,"rendered":10},
                 {"selected":"NFL","loaded":True,"rows":10,"rendered":10,
                  "live_expected":0},[],app_title="Dame's Picks · NBA + NFL")
        self.assertIn("NBA_LIVE_COVERAGE_NOT_TESTED",r["reasons"])

    def test_js_errors_are_not_silently_hidden(self):
        result=assess_fixture({"selected":"NBA","loaded":True,"rows":1,"rendered":1,"live_expected":0},
                      {"selected":"NFL","loaded":True,"rows":1,"rendered":1,"live_expected":0},["Cannot read properties of null"],
                      app_title="Dame's Picks · NBA + NFL")
        self.assertIn("UNHANDLED_JS_ERRORS",result["reasons"])
    def test_probe_waits_for_completed_browser_direct_refresh_before_assessment(self):
        from pathlib import Path
        source=(Path(__file__).resolve().parents[1] / "verify_unified_dames_browser.py").read_text()
        self.assertIn("await liveTick(true)",source)
        self.assertIn("page.wait_for_function(\"() => !state.liveBusy\"",source)
        self.assertLess(source.index("await liveTick(true)"),source.index("for sport in (\"NBA\",\"NFL\")"))
        self.assertIn('report["browser_direct_probe"]=direct',source)



class LiveOrderTests(unittest.TestCase):
    def observation(self, cards):
        return {"sport":"NFL","selected":"NFL","mode":"live","expected_ids":[c["id"] for c in cards],"cards":cards}
    def test_live_first_and_upcoming_chronological(self):
        cards=[{"id":"live","state":"in","start":"2026-11-15T20:00:00Z"},
               {"id":"tomorrow","state":"scheduled","start":"2026-11-15T14:30:00Z"},
               {"id":"nextweek","state":"scheduled","start":"2026-11-22T18:00:00Z"}]
        self.assertEqual(assess_live_order(self.observation(cards)),[])
        cards[1:]=reversed(cards[1:])
        self.assertIn("LIVE_FIXTURES_OUT_OF_ORDER",assess_live_order(self.observation(cards)))
    def test_stale_board_cards_cannot_pass(self):
        self.assertIn("LIVE_FIXTURE_RENDER_MISMATCH",assess_live_order({"expected_ids":["NFL|1"],"cards":[]}))
    def test_duplicate_and_missing_fixture_fail(self):
        self.assertIn("LIVE_FIXTURE_RENDER_MISMATCH",assess_live_order({"expected_ids":["a","b"],"cards":[{"id":"a"},{"id":"a"}]}))
    def test_empty_slate_is_valid(self):
        self.assertEqual(assess_live_order(self.observation([])),[])
    def test_unknown_time_last_in_state(self):
        cards=[{"id":"a","state":"scheduled","start":None},{"id":"b","state":"scheduled","start":"2026-11-15T14:30:00Z"}]
        self.assertIn("LIVE_FIXTURES_OUT_OF_ORDER",assess_live_order(self.observation(cards)))
    def test_warm_reload_same_page_is_exercised(self):
        from pathlib import Path
        source=(Path(__file__).resolve().parents[1]/"verify_unified_dames_browser.py").read_text()
        self.assertIn('host.reload(wait_until="domcontentloaded"',source)
        self.assertIn('"WARM_RELOAD"',source)

    def test_wrong_view_empty_slate_fails(self):
        self.assertIn("LIVE_VIEW_NOT_SELECTED",assess_live_order({"sport":"NFL","selected":"NBA","mode":"tracker","expected_ids":[],"cards":[]}))

class ConfidenceBrowserTests(unittest.TestCase):
    def obs(self,certified=False):
        estimate="62%" if certified else "Not calibrated"
        card=dict(complete=True,visible=True,line="6.5",projection="5.5",direction="Under",estimate=estimate)
        record=dict(id="saved-1",expected_line="6.5",expected_projection="5.5",expected_direction="Under",
                    expected_estimate=estimate,certified_provenance=certified,card=card)
        snapshot=json.dumps(dict(id="saved-1",line=6.5,projection=5.5,direction="LESS",grade="PENDING",
                                 captured="2026-12-13T20:00:00Z",start="2026-12-14T00:00:00Z"))
        return dict(market_render=market_audit(),records=[record],id="saved-1",detail=dict(card),
                    source_before=snapshot,source_after=snapshot,viewport_width=390,overflow=0)
    def test_uncalibrated_correction_is_withheld(self):
        self.assertEqual(assess_confidence(self.obs()),[])
    def test_certified_percentage_with_provenance_matches(self):
        self.assertEqual(assess_confidence(self.obs(True)),[])
    def test_uncertified_percentage_cannot_pass(self):
        o=self.obs();o["records"][0]["card"]["estimate"]="62%"
        self.assertIn("NBA_UNVERIFIED_PERCENTAGE_DISPLAYED",assess_confidence(o))
        self.assertIn("NBA_CORRECTION_DISPLAY_MISMATCH",assess_confidence(o))
    def test_missing_provenance_does_not_pass_matching_percentages(self):
        o=self.obs(True);o["records"][0]["certified_provenance"]=False
        self.assertIn("NBA_UNVERIFIED_PERCENTAGE_DISPLAYED",assess_confidence(o))
    def test_changed_original_pick_or_grade_fails(self):
        o=self.obs();o["records"][0]["card"]["line"]="7.5";o["source_after"]='{"direction":"MORE","grade":"GRADED"}'
        reasons=assess_confidence(o)
        self.assertIn("NBA_CORRECTION_CHANGED_PICK",reasons)
        self.assertIn("NBA_CORRECTION_CHANGED_PICK_OR_GRADE",reasons)
    def test_card_detail_disagreement_fails(self):
        for field,value in (("line","7.5"),("projection","9.5"),("direction","Over"),("estimate","99%")):
            o=self.obs();o["detail"][field]=value
            self.assertIn("NBA_CORRECTION_DISPLAY_MISMATCH",assess_confidence(o))
    def test_missing_hidden_or_blank_visible_fields_fail(self):
        for field,value in (("complete",False),("visible",False),("estimate",""),("line",None)):
            o=self.obs();o["records"][0]["card"][field]=value
            self.assertTrue(assess_confidence(o))
        o=self.obs();o["detail"]["complete"]=False
        self.assertIn("NBA_CONFIDENCE_VISIBLE_METRICS_MISSING",assess_confidence(o))
    def test_both_missing_or_nonfinite_fields_cannot_match_their_way_to_success(self):
        for invalid in (None,"","NaN","Infinity"):
            o=self.obs();o["records"][0].update(expected_line=invalid)
            o["records"][0]["card"]["line"]=invalid;o["detail"]["line"]=invalid
            self.assertIn("NBA_CONFIDENCE_COVERAGE_NOT_TESTED",assess_confidence(o))
        o=self.obs();o["source_before"]=o["source_after"]="{}"
        self.assertIn("NBA_CORRECTION_CHANGED_PICK_OR_GRADE",assess_confidence(o))
    def test_missing_source_and_empty_dom_cannot_claim_coverage(self):
        o=self.obs();o["records"]=[]
        self.assertIn("NBA_CONFIDENCE_COVERAGE_NOT_TESTED",assess_confidence(o))
    def test_honest_empty_scope_is_not_evidence_of_a_correction(self):
        self.assertEqual(assess_confidence(dict(market_render=market_audit(0),records=[],viewport_width=390,overflow=0)),[])
    def test_phone_overflow_remains_a_failure(self):
        o=self.obs();o["overflow"]=2
        self.assertIn("NBA_CONFIDENCE_PHONE_LAYOUT",assess_confidence(o))


class PaceAssessmentTests(unittest.TestCase):
    def row(self,pace=True):
        return dict(id="saved-1",visible=True,actual_count=1,actual_visible=True,actual="2.0",expected_actual="2.0",
                    expected_pace="18.0" if pace else None,pace_count=1 if pace else 0,pace_visible=pace,
                    pace="18.0" if pace else None,pace_label="Pace" if pace else None,
                    pace_title="Game-clock pace; not an AI forecast" if pace else None)
    def obs(self,rows=None,empty=True):
        rows=[] if rows is None else rows
        return dict(viewport_width=390,overflow=0,expected_rows=len(rows),expected_ids=[r["id"] for r in rows],
                    rows=rows,empty_notice=empty)
    def test_no_saved_quotes_requires_honest_empty_state(self):
        self.assertEqual(assess_pace(self.obs()),[])
        self.assertIn("LIVE_PACE_EMPTY_STATE_MISSING",assess_pace(self.obs(empty=False)))
    def test_missing_real_props_cannot_pass_zero_selector_count(self):
        o=self.obs([self.row()]);o["rows"]=[]
        self.assertIn("LIVE_PACE_PROP_RENDER_MISMATCH",assess_pace(o))
    def test_wrong_or_duplicate_source_identity_fails(self):
        o=self.obs([self.row()]);o["rows"][0]["id"]="substituted"
        self.assertIn("LIVE_PACE_PROP_RENDER_MISMATCH",assess_pace(o))
        o=self.obs([self.row(),self.row()])
        self.assertIn("LIVE_PACE_PROP_RENDER_MISMATCH",assess_pace(o))
    def test_current_pace_label_and_source_value_pass(self):
        self.assertEqual(assess_pace(self.obs([self.row()])),[])
    def test_unavailable_pace_is_omitted(self):
        self.assertEqual(assess_pace(self.obs([self.row(False)])),[])
        row=self.row(False);row["pace_count"]=1;row["pace"]="99.0"
        self.assertIn("LIVE_PACE_UNVERIFIED_VALUE",assess_pace(self.obs([row])))
    def test_required_value_label_metadata_and_visibility_fail_closed(self):
        for changes in ({"pace_count":0},{"pace":"19.0"},{"pace_title":""},{"pace_label":"Projection"},{"pace_visible":False}):
            self.assertIn("LIVE_PACE_VALUE_OR_LABEL_MISMATCH",assess_pace(self.obs([{**self.row(),**changes}])))
    def test_actual_missing_hidden_or_fabricated_zero_fails(self):
        for changes in ({"actual_count":0},{"actual_visible":False},{"actual":""},{"actual":"0.0"},{"visible":False}):
            self.assertIn("LIVE_PACE_ACTUAL_MISMATCH",assess_pace(self.obs([{**self.row(),**changes}])))
        row=self.row(False);row.update(actual="0.0",expected_actual="0.0")
        self.assertEqual(assess_pace(self.obs([row])),[])
    def test_missing_or_nonfinite_actual_and_expectation_cannot_match(self):
        for invalid in (None,"","NaN","Infinity"):
            row=self.row(False);row.update(actual=invalid,expected_actual=invalid)
            self.assertIn("LIVE_PACE_ACTUAL_MISMATCH",assess_pace(self.obs([row])))
        row=self.row(False);del row["expected_pace"]
        self.assertIn("LIVE_PACE_COVERAGE_NOT_TESTED",assess_pace(self.obs([row])))
    def test_missing_expectation_fails(self):
        o=self.obs();del o["expected_ids"]
        self.assertIn("LIVE_PACE_COVERAGE_NOT_TESTED",assess_pace(o))



class ClassicStatusScopeTests(unittest.TestCase):
    def test_archive_warning_stays_in_nfl_tracker_and_live_errors_stay_visible(self):
        html=(Path(__file__).resolve().parents[2]/"docs/dames-picks/classic.html").read_text(encoding="utf-8")
        source=html.split("function classicStatusIssues(",1)[1].split("\nfunction render(){",1)[0]
        fixture=r'''
const assert=require("node:assert/strict");
const state={league:"NBA",mode:"board",errors:["NBA frozen ledger unavailable","NFL feed partially loaded","Shared clock unavailable"],health:{captureText:"453 saved NBA lines",nflHistoricalWarning:"NFL: 400 historical grades withheld because pregame provenance is unverified",gradeCoverage:{day:"2026-12-17",graded:224,pending:0,voided:76}}};
assert.deepEqual(classicStatusIssues(state),["NBA frozen ledger unavailable","Shared clock unavailable"]);
assert.deepEqual(classicStatusIssues(state,"NBA","tracker"),["NBA frozen ledger unavailable","Shared clock unavailable"]);
assert.deepEqual(classicStatusIssues(state,"NFL","live"),["NFL feed partially loaded","Shared clock unavailable"]);
assert.deepEqual(classicStatusIssues(state,"NFL","tracker"),["NFL feed partially loaded","Shared clock unavailable",state.health.nflHistoricalWarning]);
assert.equal(classicStatusContext(state)[0],"453 saved NBA lines");
assert.deepEqual(classicStatusContext({...state,league:"NFL"}),[]);
assert.deepEqual(classicStatusIssues({league:"NFL",mode:"tracker",errors:[],health:null}),[]);
'''
        subprocess.run(["node","--input-type=commonjs"],input="function classicStatusIssues("+source+fixture,
                       text=True,check=True,capture_output=True)


class ClassicNBACaptureSnapshotTests(unittest.TestCase):
    def test_started_games_use_frozen_counts_while_upcoming_games_require_matching_board(self):
        html=(Path(__file__).resolve().parents[2]/"docs/dames-picks/classic.html").read_text(encoding="utf-8")
        source=html.split("function nbaCaptureSummary(",1)[1].split("\nfunction refreshFailed",1)[0]
        fixture=r'''
const assert=require("node:assert/strict");
const now=Date.parse("2026-12-19T03:48:58Z");
const day="2026-12-18", prior="2026-12-19T03:31:47Z", newer="2026-12-19T03:46:55Z";
const game={id:"401910139",game:"Golden State Warriors @ Toronto Raptors",start:"2026-12-19T00:00:00Z",date_eastern:day};
const row={game_id:game.id,game:game.game,start:game.start,status:"OBSERVED_SOURCE_CAPTURE",issues:[],source_quotes:45,originally_saved_pretip_quotes:45,frozen_research_comparisons:41,frozen_ai_only:43};
const report={schema:"SHARED_NBA_CAPTURE_GRADEABILITY_V1",game_date_eastern:day,
  checked_at:"2026-12-19T03:35:05Z",scope:"CURRENT_EASTERN_NBA_SLATE",is_a_simulated_outcome:false,
  ready_for_trustworthy_picks:false,primary_pick_certification:"NOT_CERTIFIED_SHARED_RESEARCH",
  status:"OBSERVED_SOURCE_CAPTURE",current_operational_status:"OBSERVED_SOURCE_CAPTURE",
  historical_capture_status:"VERIFIED",historical_capture_gaps:[],issues:[],games:[row],
  summary:{schedule_games:1,waiting_games:0,total_standard_source_quotes:45,total_frozen_research_comparisons:41},
  current_upcoming_coverage:{observed_at:prior,currentness_evidence:{status:"VERIFIED_RETURNED_SCOPE",observed_at:prior}}};
const schedule={coverage_complete:true,dates_eastern:[day],games:[game]};
const board={schema:1,source:"nba_standard_board",quotes:[],handoff_observation:{last_observed_at:newer},
  partner_coverage:{raw_scope_receipt:{checked_at:newer}}};
globalThis.DS5ModelCards={lineContext:()=>({}),lineObservation:()=>null};
globalThis.DamesPicksModel={nbaStandardQuotes:()=>[]};
const matched={...board,handoff_observation:{last_observed_at:prior},partner_coverage:{raw_scope_receipt:{checked_at:prior}}};
const expected="45 saved NBA lines · 41 frozen research comparisons";
assert.equal(nbaCaptureSummary(report,schedule,matched,now).text,expected);
assert.equal(nbaCaptureSummary(report,schedule,board,now).text,expected);
assert.ok(nbaCaptureSummary({...report,games:[{...row,originally_saved_pretip_quotes:44}]},schedule,board,now).error);
assert.ok(nbaCaptureSummary({...report,checked_at:"2026-12-19T01:00:00Z"},schedule,board,now).error);
const upcoming={...game,id:"401910136",game:"Utah Jazz @ Boston Celtics",start:"2026-12-19T05:30:00Z"};
const waiting={game_id:upcoming.id,game:upcoming.game,start:upcoming.start,status:"WAITING_FOR_CAPTURE",issues:[],
  source_quotes:0,originally_saved_pretip_quotes:0,frozen_research_comparisons:0};
const mixed={...report,games:[row,waiting],summary:{...report.summary,schedule_games:2,waiting_games:1},
  status:"WAITING_FOR_CAPTURE",current_operational_status:"WAITING_FOR_CAPTURE"};
const mixedSchedule={...schedule,games:[game,upcoming]};
assert.match(nbaCaptureSummary(mixed,mixedSchedule,matched,now).text,/1 game awaiting capture/);
assert.ok(nbaCaptureSummary(mixed,mixedSchedule,board,now).error);
assert.ok(nbaCaptureSummary(mixed,mixedSchedule,{...matched,partner_coverage:board.partner_coverage},now).error);
'''
        subprocess.run(["node","--input-type=commonjs"],input="function nbaCaptureSummary("+source+fixture,
                       text=True,check=True,capture_output=True)


class ClassicNFLExportTests(unittest.TestCase):
    def test_retries_only_small_failed_batches_and_keeps_unavailable_chunks_visible(self):
        html=(Path(__file__).resolve().parents[2]/"docs/dames-picks/classic.html").read_text(encoding="utf-8")
        source=html.split("async function loadNFLExport(",1)[1].split("\nasync function getMatchupResearch",1)[0]
        fixture=r'''
const assert=require("node:assert/strict");
(async()=>{
 const attempts=new Map();
 const files=["saved","transient","persistent"];
 const read=f=>{
  attempts.set(f,(attempts.get(f)||0)+1);
  if(f==="persistent")throw Error("Feed HTTP 503");
  if(f==="transient"&&attempts.get(f)===1)return Promise.reject(Error("Feed request timed out"));
  return Promise.resolve([{id:f}]);
 };
 const recovered=await loadNFLExport(files,read);
 assert.deepEqual(recovered,{chunks:[[{id:"saved"}],[{id:"transient"}]],missing:["persistent"]});
 assert.deepEqual([...attempts],[["saved",1],["transient",2],["persistent",2]]);
 let calls=0;
 const burst=await loadNFLExport(["a","b","c","d"],()=>{calls++;throw Error("offline")});
 assert.equal(calls,4);
 assert.equal(burst.missing.length,4);
})().catch(e=>{console.error(e);process.exitCode=1});
'''
        subprocess.run(["node","--input-type=commonjs"],input="async function loadNFLExport("+source+fixture,
                       text=True,check=True,capture_output=True)


class ClassicNBAMidnightStatusTests(unittest.TestCase):
    def test_brief_rollover_wait_never_verifies_capture_or_suppresses_due_warnings(self):
        html=(Path(__file__).resolve().parents[2]/"docs/dames-picks/classic.html").read_text(encoding="utf-8")
        source=html.split("function nbaCaptureSummary(",1)[1].split("\nfunction refreshFailed",1)[0]
        fixture=r'''
const assert=require("node:assert/strict");
const now=Date.parse("2026-12-19T05:03:34Z"),day="2026-12-19";
const previous={schema:"SHARED_NBA_CAPTURE_GRADEABILITY_V1",game_date_eastern:"2026-12-18",
 checked_at:"2026-12-19T04:49:24Z",status:"OBSERVED_SOURCE_CAPTURE",scope:"CURRENT_EASTERN_NBA_SLATE",
 historical_capture_status:"VERIFIED",issues:[],historical_capture_gaps:[]};
const game={id:"401910145",game:"Portland Trail Blazers @ Charlotte Hornets",date_eastern:day,start:"2026-12-19T23:00:00Z"};
const schedule={coverage_complete:true,dates_eastern:["2026-12-18",day],games:[game]};
assert.deepEqual(nbaCaptureSummary(previous,schedule,null,now),{text:"Today’s NBA capture report is refreshing"});
assert.ok(nbaCaptureSummary(previous,schedule,null,Date.parse("2026-12-19T05:16:00Z")).error);
assert.ok(nbaCaptureSummary(previous,{...schedule,coverage_complete:false},null,now).error);
assert.ok(nbaCaptureSummary(previous,{...schedule,games:[{...game,start:"2026-12-19T05:29:00Z"}]},null,now).error);
assert.ok(nbaCaptureSummary({...previous,historical_capture_gaps:["missing"]},schedule,null,now).error);
assert.ok(nbaCaptureSummary({...previous,checked_at:"2026-12-19T03:49:24Z"},schedule,null,now).error);
'''
        subprocess.run(["node","--input-type=commonjs"],input="function nbaCaptureSummary("+source+fixture,
                       text=True,check=True,capture_output=True)


class ClassicNBAWaitingSnapshotTests(unittest.TestCase):
    def test_reports_recent_board_handoff_only_before_every_capture_window(self):
        html=(Path(__file__).resolve().parents[2]/"docs/dames-picks/classic.html").read_text(encoding="utf-8")
        source=html.split("function nbaCaptureSummary(",1)[1].split("\nfunction refreshFailed",1)[0]
        fixture=r'''
const assert=require("node:assert/strict");
const now=Date.parse("2026-12-19T05:18:55Z"),day="2026-12-19";
const game={id:"401910145",game:"Portland Trail Blazers @ Charlotte Hornets",date_eastern:day,start:"2026-12-19T23:00:00Z"};
const row={game_id:game.id,game:game.game,start:game.start,issues:[],status:"WAITING_FOR_CAPTURE",
 capture_due:false,capture_window_open:false,capture_window_opens_at:"2026-12-19T17:00:00Z",
 source_quotes:0,originally_saved_pretip_quotes:0,frozen_research_comparisons:0};
const report={schema:"SHARED_NBA_CAPTURE_GRADEABILITY_V1",game_date_eastern:day,
 checked_at:"2026-12-19T05:04:54Z",scope:"CURRENT_EASTERN_NBA_SLATE",is_a_simulated_outcome:false,
 ready_for_trustworthy_picks:false,primary_pick_certification:"NOT_CERTIFIED_SHARED_RESEARCH",
 status:"WAITING_FOR_CAPTURE",current_operational_status:"WAITING_FOR_CAPTURE",historical_capture_status:"VERIFIED",
 historical_capture_gaps:[],issues:[],games:[row],summary:{schedule_games:1,waiting_games:1,
  total_standard_source_quotes:0,total_frozen_research_comparisons:0},
 current_upcoming_coverage:{observed_at:"2026-12-19T05:01:44Z"}};
const schedule={coverage_complete:true,dates_eastern:[day],games:[game]};
const board={schema:1,source:"nba_standard_board",quotes:[],handoff_observation:{last_observed_at:"2026-12-19T05:17:05Z"}};
globalThis.DS5ModelCards={lineContext:()=>null,lineObservation:()=>null};
globalThis.DamesPicksModel={nbaStandardQuotes:()=>[]};
assert.deepEqual(nbaCaptureSummary(report,schedule,board,now),{text:"NBA capture isn’t due yet · latest report refreshing"});
assert.ok(nbaCaptureSummary(report,schedule,board,Date.parse("2026-12-19T05:23:00Z")).error);
for(const change of [{capture_due:true},{capture_window_open:true},{source_quotes:1},{game:"Wrong fixture"},
 {capture_window_opens_at:"2026-12-19T05:17:00Z"},{issues:["missing"]}]){
 assert.ok(nbaCaptureSummary({...report,games:[{...row,...change}]},schedule,board,now).error);
}
assert.equal(nbaCaptureSummary({...report,checked_at:"2026-12-19T05:18:30Z",
 current_upcoming_coverage:{observed_at:board.handoff_observation.last_observed_at}},schedule,board,now).text,
 "0 saved NBA lines · 0 frozen research comparisons · 1 game awaiting capture");
'''
        subprocess.run(["node","--input-type=commonjs"],input="function nbaCaptureSummary("+source+fixture,
                       text=True,check=True,capture_output=True)



class ClassicNBAReceiptSyncTests(unittest.TestCase):
    def test_workspace_handles_missing_feeds_during_initial_view_switch(self):
        root=Path(__file__).resolve().parents[2]
        js=r'''
const vm=require('node:vm'),assert=require('node:assert/strict'),fs=require('node:fs');
const read=f=>fs.readFileSync('docs/dames-picks/'+f,'utf8');
const html=read('classic.html'),scripts=[...html.matchAll(/<script[^>]*>([\s\S]*?)<\/script>/g)].map(x=>x[1]).filter(x=>x.trim());
const src=html.match(/src="(feeds\.js\?[^"]+)"/)[1].replaceAll('&amp;','&');
const els={},added=[],url=new URL('https://example.org/Sports-Bot/dames-picks/classic.html?embedded=1&view=live');
function el(id){return els[id]??={classList:{toggle(){},add(){},remove(){}},click(){this.onclick?.()},style:{},dataset:{}}}
const controls={'[data-view]':[Object.assign(el('live'),{dataset:{view:'live'}})],
 '[data-league]':[Object.assign(el('NBA'),{dataset:{league:'NBA'}})]};
const doc={hidden:true,body:el('body'),getElementById:el,addEventListener(){},scripts:[{getAttribute:()=>src,src:new URL(src,url).href}],
 querySelectorAll:k=>controls[k]||[],querySelector:k=>k.includes('meta')?{content:new URL(src,url).searchParams.get('bundle')}:k.includes('live')?el('live'):k.includes('NBA')?el('NBA'):null,
 createElement:()=>({remove(){}}),head:{appendChild:s=>added.push(s)}};
let reads=0;
const c=vm.createContext({AbortController,fetch:()=>{reads++;return new Promise(()=>{})},document:doc,parent:{postMessage(){}},location:url,setInterval(){},setTimeout(){},clearTimeout(){},URLSearchParams,URL,addEventListener(){}});
c.window=c;
for(const s of scripts)vm.runInContext(s,c);
assert.equal(added.length,1);
assert.equal(new URL(added[0].src).origin,url.origin);
assert.equal(new URL(added[0].src).pathname,'/Sports-Bot/dames-picks/feeds.js');
assert.equal(el('nba-quote-freshness').hidden,false);
added[0].onerror();
setImmediate(()=>{
 el('live').click();
 assert.match(el('nba-quote-freshness').textContent,/unavailable/i);
 assert.equal(added.length,1);
 assert.equal(reads,0);
 el('refresh').click();
 assert.equal(added.length,2);
 vm.runInContext(read('feeds.js'),c);
 added[1].onload();
 setImmediate(()=>{
   assert.ok(reads>0);
   assert.equal(vm.runInContext('m===window.DamesPicksModel && typeof m.summarize==="function"',c),true);
   vm.runInContext('refreshNBAQuoteNotice()',c);
   assert.equal(el('nba-quote-freshness').hidden,true);
   vm.runInContext('state.mode="board";refreshNBAQuoteNotice()',c);
   assert.match(el('nba-quote-freshness').textContent,/unverified/i);
 });
});
'''
        subprocess.run(["node","--input-type=commonjs"],cwd=root,input=js,text=True,check=True)

    def test_newer_heartbeat_requires_matching_audit_and_replay(self):
        html = (Path(__file__).resolve().parents[2]/"docs/dames-picks/classic.html").read_text(encoding="utf-8")
        source = html.split("function nbaCaptureSummary(",1)[1].split("\nfunction refreshFailed",1)[0]
        fixture = r'''
const assert=require("node:assert/strict");
const now=Date.parse("2026-12-31T07:51:50Z"),day="2026-12-31";
const game={id:"401910226",game:"San Antonio Spurs @ Charlotte Hornets",start:"2026-12-31T18:00:00Z",date_eastern:day};
const schedule={games:[game],dates_eastern:[day],coverage_complete:true};
const row={game_id:game.id,game:game.game,start:game.start,status:"OBSERVED_SOURCE_CAPTURE",issues:[],
 capture_due:false,capture_window_open:false,capture_window_opens_at:"2026-12-31T12:00:00Z",
 source_quotes:1,originally_saved_pretip_quotes:1,frozen_ai_only:1,frozen_research_comparisons:1};
const prior="2026-12-31T07:33:26Z",current="2026-12-31T07:48:12Z",receipt="2026-12-31T07:33:09Z";
const board={schema:1,source:"nba_standard_board",handoff_observation:{last_observed_at:current},
 partner_coverage:{raw_scope_receipt:{checked_at:receipt}},
 quotes:[{canonical_game_id:game.id,event_start:game.start,source:"the_odds_api",event_id:"a".repeat(32),
 observed_at:receipt,captured_at:receipt,line:10.5,player:"Fixture",market_key:"player_points"}]};
const coverage={status:"WAITING_FOR_CAPTURE",errors:[],observed_at:prior,
 currentness_evidence:{status:"VERIFIED_RETURNED_SCOPE",observed_at:receipt}};
const old={schema:"SHARED_NBA_CAPTURE_GRADEABILITY_V1",game_date_eastern:day,checked_at:"2026-12-31T07:39:46Z",
 scope:"CURRENT_EASTERN_NBA_SLATE",is_a_simulated_outcome:false,ready_for_trustworthy_picks:false,
 primary_pick_certification:"NOT_CERTIFIED_SHARED_RESEARCH",historical_capture_status:"VERIFIED",
 historical_capture_gaps:[],issues:[],games:[row],status:row.status,current_operational_status:row.status,
 summary:{schedule_games:1,waiting_games:0,total_standard_source_quotes:1,total_frozen_research_comparisons:1},
 current_upcoming_coverage:coverage};
const fresh={...old,checked_at:"2026-12-31T07:51:15Z",current_upcoming_coverage:{...coverage,observed_at:current}};
globalThis.DS5ModelCards={lineContext:()=>({}),lineObservation:()=>null};
globalThis.DamesPicksModel={nbaStandardQuotes:b=>b.quotes};
(async()=>{
 let calls=0;
 const recover=(report,get,b=board)=>syncNBACapture(report,schedule,b,get,now);
 const read=async()=>{calls++;return fresh;};
 assert.match(nbaCaptureSummary(old,schedule,board,now).error,/awaiting matching audit/);
 assert.match(nbaCaptureSummary(old,schedule,board,now+6*60000).error,/incomplete/);
 const due={...old,games:[{...row,capture_due:true}]};
 assert.equal(await recover(due,read),due);
 assert.match(nbaCaptureSummary(due,schedule,board,now).error,/incomplete/);
 assert.equal(await recover(fresh,read),fresh);
 assert.equal(calls,0);
 assert.equal(await recover(old,read),fresh);
 assert.equal(calls,1);
 assert.equal(await recover(old,async()=>{throw Error("offline")}),old);
 for(const bad of [null,old,{...fresh,checked_at:"2026-12-31T07:52:00Z"},
  {...fresh,issues:["bad"]},{...fresh,games:[{...row,source_quotes:2}]},
  {...fresh,primary_pick_certification:"CERTIFIED"},{...fresh,schema:"legacy",status:"CAPTURE_VERIFIED"},
  {...fresh,current_upcoming_coverage:{...coverage,observed_at:current,errors:["bad"]}},
  {...fresh,current_upcoming_coverage:{...coverage,observed_at:current,currentness_evidence:null}}])
   assert.equal(await recover(old,async()=>bad),old);
 assert.equal(await recover(old,read,{...board,quotes:[]}),old);
 const broken={...old,issues:["missing"]};
 assert.equal(await recover(broken,read),broken);
 assert.equal(calls,2);
 // Before all windows open, early lines may cover only part of today's slate.
 const waiting={...game,id:"401910237",game:"LA Clippers @ Toronto Raptors"};
 const emptyRow={...row,game:waiting.game,game_id:waiting.id,status:"WAITING_FOR_CAPTURE",
   standard_source_quotes:0,source_quotes:0,originally_saved_pretip_quotes:0,frozen_research_comparisons:0};
 const partial=r=>({...r,status:emptyRow.status,current_operational_status:emptyRow.status,
    games:[{...row,standard_source_quotes:1},emptyRow],summary:{...r.summary,schedule_games:2,waiting_games:1}});
 const partialSchedule={...schedule,games:[game,waiting]};
 const before=partial(old),after=partial(fresh);
 let staticReads=0;
 const replay=(a,b)=>syncNBACapture(a,partialSchedule,board,async()=>{staticReads++;return b;},now);
 assert.equal(await replay(before,after),after);
 assert.equal(staticReads,1);
 assert.match(nbaCaptureSummary(after,partialSchedule,board,now).text,/1 game awaiting capture/);
 assert.ok(nbaCaptureSummary(before,partialSchedule,board,now).error);
 for(const change of [{capture_due:true},{capture_window_open:true},{source_quotes:3},
   {start:"2026-12-31T08:11:00Z"},{issues:["gap"]},{frozen_ai_only:0}]){
  const bad={...before,games:[before.games[0],{...emptyRow,...change}]};
  assert.equal(await replay(bad,after),bad);
  assert.equal(staticReads,1);
 }
 for(const bad of [before,{...after,issues:["gap"]},{...after,games:[after.games[0],{...emptyRow,capture_due:true}]},
      {...after,summary:{...after.summary,total_standard_source_quotes:5}}]){
   assert.equal(await replay(before,bad),before);
 }
 // Mid-morning board changed while one capture window is already open.
 // A later exact receipt may be read, but never substitute stale or due results.
 const openRow={...row,capture_window_open:true,capture_window_opens_at:"2026-12-31T07:00:00Z"};
 const opened={...old,games:[openRow]},match={...fresh,games:[openRow]};
 let retries=0;
 const retry=async()=>{retries++;return match;};
 assert.match(nbaCaptureSummary(opened,schedule,board,now).error,/incomplete/);
 assert.equal(await recover(opened,retry),match);
 assert.equal(retries,1);
 for(const c of [{capture_due:true},{source_quotes:0},{capture_window_open:false},
   {originally_saved_pretip_quotes:0},{start:"2026-12-31T08:30:00Z"}]){
   const blocked={...opened,games:[{...openRow,...c}]};
   assert.equal(await recover(blocked,retry),blocked);
   assert.equal(await recover(opened,async()=>({...match,games:[{...openRow,...c}]})),opened);
 }
 assert.equal(retries,1);
 assert.equal(await recover(opened,async()=>({...match,checked_at:"2026-12-31T07:52:00Z"})),opened);
 assert.equal(await recover(opened,async()=>({...match,games:[{...openRow,source_quotes:2,originally_saved_pretip_quotes:2}]})),opened);
 assert.equal(await recover(opened,async()=>{throw Error("offline")}),opened);
 // A new quote snapshot, not just a repeated collector heartbeat.
 const updated="2026-12-31T07:47:55Z";
 const change=t=>({...board,partner_coverage:{raw_scope_receipt:{checked_at:t}},
   quotes:[{...board.quotes[0],captured_at:t,observed_at:t,line:11.5}]});
 const newer=change(updated);
 const paired={...fresh,current_upcoming_coverage:{...fresh.current_upcoming_coverage,
    currentness_evidence:{...coverage.currentness_evidence,observed_at:updated}}};
 assert.match(nbaCaptureSummary(old,schedule,newer,now).error,/awaiting matching audit/);
 assert.equal(await recover(old,async()=>fresh,newer),old);
 assert.equal(await recover(old,async()=>paired,newer),paired);
 const noScope={status:"UNVERIFIED",observed_at:null};
 const unverified={...opened,current_upcoming_coverage:{...opened.current_upcoming_coverage,currentness_evidence:noScope}};
 const updatedOpen={...paired,games:[openRow]};
 assert.match(nbaCaptureSummary(unverified,schedule,newer,now).error,/incomplete/);
 assert.equal(await recover(unverified,async()=>updatedOpen,newer),updatedOpen);
 const crossing={...openRow,capture_window_open:false,capture_window_opens_at:updated};
 const beforeOpen={...old,games:[crossing]},afterOpen={...paired,games:[{...crossing,capture_window_open:true}]};
 assert.equal(await recover(beforeOpen,async()=>afterOpen,newer),afterOpen);
 assert.equal(await recover(beforeOpen,async()=>({...paired,games:[crossing]}),newer),beforeOpen);
 assert.equal(await recover(beforeOpen,async()=>({...afterOpen,issues:["bad"]}),newer),beforeOpen);
 assert.match(nbaCaptureSummary(beforeOpen,schedule,newer,now).error,/incomplete/);

 for(const failed of [unverified,match,{...updatedOpen,checked_at:"2026-12-31T07:52:00Z"},
   {...updatedOpen,games:[{...openRow,capture_due:true}]},
   {...updatedOpen,current_upcoming_coverage:{...updatedOpen.current_upcoming_coverage,currentness_evidence:noScope}}])
   assert.equal(await recover(unverified,async()=>failed,newer),unverified);
 assert.equal(await recover(unverified,retry,board),unverified);
 assert.equal(retries,1);
 assert.equal(await recover(old,async()=>paired,{...newer,quotes:[]}),old);
 assert.equal(await recover(old,async()=>({...paired,issues:["bad"]}),newer),old);
 for(const t of ["2026-12-31T07:30:00Z","2026-12-31T07:49:00Z","2026-12-31T07:47:55",null])
    assert.equal(await recover(old,read,change(t)),old);
 assert.equal(await recover(due,read,newer),due);
 // A completed pretip freeze must not prevent the remaining slate from syncing.
 const live={...game,id:"401910227",game:"Away @ Home",start:"2026-12-31T07:00:00Z"};
 const started={...row,game_id:live.id,game:live.game,start:live.start,capture_due:true,
   capture_window_open:true,capture_window_opens_at:"2026-12-31T05:00:00Z",standard_source_quotes:1,frozen_line_backed:0};
 const mix=r=>({...r,games:[started,...r.games],summary:{...r.summary,schedule_games:2,
   total_standard_source_quotes:2,total_frozen_research_comparisons:2}});
 const prev=mix(opened),next=mix(updatedOpen),both={...schedule,games:[live,game]};
 let reads=0;
 const rerun=(a,b)=>syncNBACapture(a,both,newer,async()=>{reads++;return b;},now);
 assert.equal(await rerun(prev,next),next);
 assert.equal(reads,1);
 for(const changes of [{issues:["gap"]},{originally_saved_pretip_quotes:0},{source_quotes:0},
    {start:"2026-12-31T07:50:00Z"},{capture_window_open:false},{frozen_ai_only:0}]){
   const bad={...prev,games:[{...started,...changes},openRow]};
   assert.equal(await rerun(bad,next),bad);
 }
 const near=mix(due);
 assert.equal(await rerun(near,next),near);
 assert.equal(reads,1);
 for(const changes of [{frozen_ai_only:2},{frozen_line_backed:1},{standard_source_quotes:0},{issues:["gap"]}]){
   assert.equal(await rerun(prev,{...next,games:[{...started,...changes},openRow]}),prev);
 }
 assert.equal(await rerun(prev,mix(due)),prev);
 assert.equal(await rerun(prev,prev),prev);
 globalThis.DS5ModelCards.lineContext=()=>null;
 assert.equal(await recover(old,read,newer),old);
 assert.equal(calls,2);
})().catch(e=>{console.error(e);process.exitCode=1});
'''
        subprocess.run(["node","--input-type=commonjs"],input="function nbaCaptureSummary("+source+fixture,
                       text=True,check=True,capture_output=True)

class ClassicNFLBootstrapRetryTests(unittest.TestCase):
    def test_retries_required_saved_nfl_files_once_without_masking_missing_data(self):
        html=(Path(__file__).resolve().parents[2]/"docs/dames-picks/classic.html").read_text(encoding="utf-8")
        source=html.split("async function retryNFLBootstrap(",1)[1].split("\nasync function getMatchupResearch",1)[0]
        fixture=r'''
const assert=require("node:assert/strict");
(async()=>{
 let failOnce=0,failTwice=0,success=0;
 const manifest=await retryNFLBootstrap(async()=>{
  if(++failOnce===1)throw Error("Feed HTTP 503");
  return {files:["latest_2026_00.csv"]};
 });
 assert.deepEqual(manifest,{files:["latest_2026_00.csv"]});
 assert.equal(failOnce,2);
 await assert.rejects(retryNFLBootstrap(()=>{failTwice++;throw Error("Feed request timed out");}),/timed out/);
 assert.equal(failTwice,2);
 assert.deepEqual(await retryNFLBootstrap(()=>{success++;return []; }),[]);
 assert.equal(success,1);
})().catch(e=>{console.error(e);process.exitCode=1});
'''
        subprocess.run(["node","--input-type=commonjs"],input="async function retryNFLBootstrap("+source+fixture,
                       text=True,check=True,capture_output=True)

if __name__=="__main__":unittest.main()

class BrowserInstallContractTests(unittest.TestCase):
    def test_hosted_chrome_must_launch_before_dependency_install_is_skipped(self):
        root = Path(__file__).resolve().parents[2]
        step = (root / ".github/workflows/verify_unified_dames_browser.yml").read_text().split(
            "- name: Install Chromium for public merged app canary", 1)[1].split(
            "- name: Wait for matching public assets", 1)[0]
        self.assertIn('chromium.launch(executable_path="/usr/bin/google-chrome"', step)
        self.assertIn('assert page.title() == "Canary browser ready"', step)
        self.assertLess(step.index('assert page.title()'), step.index('PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH'))
        self.assertLess(step.index('PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH'), step.index('playwright install --with-deps chromium'))
