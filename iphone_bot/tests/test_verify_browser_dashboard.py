"""Offline contract for the actual public Chromium iPhone dashboard canary."""
import datetime as dt
import unittest
import subprocess
from pathlib import Path
from iphone_bot.verify_browser_dashboard import assess,EXPECTED,failed_probe,slate_requirements

NOW=dt.datetime(2026,11,9,19,20,tzinfo=dt.timezone.utc)

class BrowserCardProbeTests(unittest.TestCase):
    def test_failed_probe_does_not_invent_zero_cards_or_missing_current_games(self):
        report=failed_probe(RuntimeError("navigation failed before observation"),NOW)
        self.assertEqual(report["status"],"DEGRADED")
        self.assertFalse(report["browser_render_verified"])
        self.assertIsNone(report["rendered_ai_cards"])
        self.assertIsNone(report["line_and_projection_cards"])
        self.assertIsNone(report["missing_official_games"])
        self.assertEqual(report["reasons"],["PUBLIC_BROWSER_PROBE_FAILED"])
        self.assertIn("navigation failed",report["browser_errors"][0])

    def test_rendered_cards_cannot_mask_browser_exception(self):
        report=assess(120,["Actual card"],list(EXPECTED),["ReferenceError"],NOW,
                      {g:1 for g in EXPECTED},standard_lines=120,model_chances=120)
        self.assertEqual(report["status"],"DEGRADED")
        self.assertIn("UNHANDLED_JS_ERRORS",report["reasons"])

    def test_renders_real_prizepicks_and_ai_metrics_for_full_eight_game_slate(self):
        report=assess(120,["Game card verified"],list(EXPECTED),[],NOW,
                      {g:1 for g in EXPECTED},standard_lines=120,model_chances=30)
        self.assertEqual(report["status"],"READY")
        self.assertTrue(report["browser_render_verified"])
        self.assertEqual(report["missing_official_games"],[])

    def test_visible_authenticated_lines_but_no_new_ai_chances_fails(self):
        counts={game:1 for game in EXPECTED}
        bad=assess(300,["Real PP line"],list(EXPECTED),[],NOW,counts,standard_lines=300,model_chances=0)
        self.assertEqual(bad["status"],"DEGRADED")
        self.assertIn("NO_RENDERED_NEW_AI_CHANCES",bad["reasons"])
        good=assess(300,["Real PP line"],list(EXPECTED),[],NOW,counts,standard_lines=300,model_chances=20)
        self.assertEqual(good["status"],"READY")
        self.assertEqual(good["rendered_new_ai_chances"],20)

    def test_no_cards_is_not_equivalent_to_loading_page(self):
        report=assess(0,[],list(EXPECTED),[],NOW)
        self.assertEqual(report["status"],"DEGRADED")
        self.assertIn("NO_RENDERED_PRIZEPICKS_AI_CARDS",report["reasons"])

    def test_no_genuine_prizepicks_line_must_fail(self):
        report=assess(120,[],list(EXPECTED),[],NOW)
        self.assertIn("NO_RENDERED_VERIFIED_STANDARD_LINES",report["reasons"])

    def test_each_game_must_actually_render_its_own_line_and_ai_cards(self):
        counts={game:1 for game in EXPECTED}
        good=assess(120,["Card"],list(EXPECTED),[],NOW,counts,standard_lines=120,model_chances=20)
        self.assertEqual(good["status"],"READY")
        game=sorted(EXPECTED)[0]
        counts[game]=0
        bad=assess(120,["Card"],list(EXPECTED),[],NOW,counts)
        self.assertEqual(bad["status"],"DEGRADED")
        self.assertEqual(bad["games_without_rendered_matches"],[game])
        self.assertIn("SCHEDULED_GAME_WITHOUT_RENDERED_PP_AI_CARDS",bad["reasons"])

    def test_missing_even_one_game_tile_fails(self):
        report=assess(120,["Card"],list(EXPECTED)[:-1],[],NOW)
        self.assertEqual(len(report["missing_official_games"]),1)

    def test_started_games_keep_navigation_but_do_not_require_pregame_cards(self):
        all_games=set(EXPECTED)
        still_pretip=set(sorted(EXPECTED)[-3:])
        counts={g:1 for g in still_pretip}
        report=assess(65,["Real standard quote"],list(all_games),[],NOW,counts,
                      standard_lines=65,model_chances=15,
                      expected_games=all_games,required_upcoming=still_pretip)
        self.assertEqual(report["status"],"READY")
        self.assertEqual(report["scheduled_game_count"],8)
        self.assertEqual(report["upcoming_game_count"],3)
        self.assertEqual(report["games_without_rendered_matches"],[])

    def test_missing_upcoming_game_still_fails(self):
        all_games=set(EXPECTED)
        still_pretip=set(sorted(EXPECTED)[-2:])
        missing=sorted(still_pretip)[0]
        report=assess(20,["Line"],list(all_games),[],NOW,
                      {missing:0,sorted(still_pretip)[1]:2},standard_lines=20,
                      model_chances=4,expected_games=all_games,
                      required_upcoming=still_pretip)
        self.assertEqual(report["status"],"DEGRADED")
        self.assertEqual(report["games_without_rendered_matches"],[missing])

    def test_no_pregame_cards_expected_after_every_game_tips(self):
        report=assess(0,[],list(EXPECTED),[],NOW,{},standard_lines=0,
                      model_chances=0,expected_games=EXPECTED,required_upcoming=set())
        self.assertEqual(report["status"],"READY")
        self.assertEqual(report["upcoming_game_count"],0)

    def test_capture_phase_uses_independent_eastern_day_and_tip_deadline(self):
        now=dt.datetime(2026,12,14,12,tzinfo=dt.timezone.utc)
        games=[{"game":"Later today","start":"2026-12-15T01:00:00+00:00"},
               {"game":"Collecting","start":"2026-12-14T15:00:00+00:00"},
               {"game":"Due","start":"2026-12-14T12:25:00+00:00"},
               {"game":"Started","start":"2026-12-14T11:00:00+00:00"},
               {"game":"Tomorrow","start":"2026-12-15T19:00:00+00:00"}]
        expected,upcoming,due,window=slate_requirements(games,now)
        self.assertEqual(expected,{"Later today","Collecting","Due","Started"})
        self.assertEqual(upcoming,{"Later today","Collecting","Due"})
        self.assertEqual(due,{"Due"})
        self.assertEqual(window,{"Collecting","Due"})

    def test_early_slate_is_explicitly_waiting_with_no_claim_of_full_coverage(self):
        report=assess(0,[],list(EXPECTED),[],NOW,{},expected_games=EXPECTED,
                      required_upcoming=set(),all_upcoming=EXPECTED,collection_window_open=set())
        self.assertEqual(report["status"],"WAITING_FOR_CAPTURE_WINDOW")
        self.assertTrue(report["browser_render_verified"])
        self.assertFalse(report["all_upcoming_games_have_rendered_comparisons"])
        self.assertEqual(report["waiting_for_capture_games"],sorted(EXPECTED))
        self.assertEqual(report["rendered_ai_cards"],0)
        self.assertEqual(report["capture_due_game_count"],0)

    def test_open_collection_window_is_not_reported_as_ready(self):
        report=assess(0,[],list(EXPECTED),[],NOW,{},expected_games=EXPECTED,
                      required_upcoming=set(),all_upcoming=EXPECTED,collection_window_open=EXPECTED)
        self.assertEqual(report["status"],"COLLECTING")
        self.assertFalse(report["all_upcoming_games_have_rendered_comparisons"])

    def test_waiting_cannot_hide_missing_navigation_or_browser_exception(self):
        report=assess(0,[],[],["ReferenceError"],NOW,{},expected_games=EXPECTED,
                      required_upcoming=set(),all_upcoming=EXPECTED,collection_window_open=set())
        self.assertEqual(report["status"],"DEGRADED")
        self.assertFalse(report["browser_render_verified"])
        self.assertIn("UNHANDLED_JS_ERRORS",report["reasons"])
        self.assertIn("OFFICIAL_NBA_GAMES_MISSING_NAVIGATION",report["reasons"])

    def test_today_selected_projection_matches_only_its_source(self):
        # Run the exact in-page check against real card selection & learner matching.
        js=Path("iphone_bot/verify_browser_dashboard.py").read_text(encoding="utf-8")
        helper=js.split("const finite=x=>typeof x==='number'&&Number.isFinite(x);")[-1].split("for(const card of cards){")[0]
        check=js.split("if(used.has(i))problems.push('duplicate source market');used.add(i);")[1].split("const game=")[0]
        script="""
        const assert=require('node:assert/strict');
        const today=require('./docs/dames-picks/simple-today.js');
        const {matches}=require('./docs/dames-picks/model-learning.js');
        const now=Date.parse('2027-01-01T06:00:00Z'),start='2027-01-02T01:00:00Z';
        const row={game:{id:'401910238',start},playerId:'1631260',team:'MIL',stat:'PTS',
          projection:10.26296,kind:'forecast',line:null};
        const source={game:row.game.id,start,pid:row.playerId,team:'MIL',stat:'PTS',sport:'NBA',
          chosen:'D',models:{A:10.26296,B:8,C:10.58306,D:7.31432,E:9.4904},line:null,
          capture:'2027-01-01T05:17:23Z',saved:'2027-01-01T05:35:50Z',context:{},reasons:[]};
        function verify(p,projection,rows=[source],forced=null){
          const problems=[],finite=Number.isFinite;
          const window={DS5Learning:{resolve:(r,s)=>{
            if(forced)return forced;
            const hits=rows.filter(q=>matches(q,r,s,now));
            return hits.length===1?hits[0]:undefined;
          }}};
          """+helper+check+"""
          return problems.length===0;
        }
        const selected=today.cardMarketState({records:[row]},'NBA',{resolve:()=>source},now)[0].market;
        const displayed=Number(selected.projection.toFixed(1));
        assert.equal(displayed,7.3);
        assert.equal(verify(row,displayed),true);
        assert.equal(verify(row,10.3),false);
        assert.equal(verify(row,7.4),false);
        assert.equal(verify(row,null),false);
        for(const rows of [[],[source,source],...[{game:'other'},{pid:'other'},{team:'other'},
          {stat:'AST'},{line:2.5},{chosen:'A'},{start:'2026-12-30T01:00:00Z'},
          {models:{...source.models,A:11}}].map(change=>[{...source,...change}])]){
          assert.equal(verify(row,displayed,rows),false);
          assert.equal(verify(row,10.3,rows),true);
        }
        // A corrupt resolver must not authorize a mismatched forecast.
        for(const change of [{pid:'wrong'},{team:'wrong'},{game:'wrong'},{line:2.5},
          {start:'invalid'},{chosen:'Z'},{models:{...source.models,D:null}},
          {models:{...source.models,A:12}}]){
          assert.throws(()=>verify(row,displayed,[],{...source,...change}),/unverified forecast/);
        }
        for(const change of [{paused:true},{researchOnly:true},{kind:'quote',line:5},
          {marketTier:'goblin'},{kind:'quote'}]){
          assert.equal(verify({...row,...change},displayed),false);
          assert.equal(verify({...row,...change},10.3),true);
        }
        assert.equal(verify({...row,projection:null},null),true);
        assert.equal(verify({...row,projection:null},displayed),false);
        """
        result=subprocess.run(["node","--input-type=commonjs"],input=script,text=True,capture_output=True)
        self.assertEqual(result.returncode,0,result.stderr)

    def test_workflow_runs_after_provider_join_publication(self):
        workflow=Path(".github/workflows/verify_browser_dashboard.yml").read_text()
        self.assertIn("docs/ai_prizepicks_quick_join_health.json",workflow)
        self.assertIn("python -m iphone_bot.verify_browser_dashboard",workflow)
        self.assertNotIn("PRIZEPICKS_API_KEY",workflow)

if __name__=="__main__":
    unittest.main()
