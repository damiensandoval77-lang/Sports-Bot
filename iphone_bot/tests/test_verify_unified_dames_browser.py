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

if __name__=="__main__":unittest.main()
