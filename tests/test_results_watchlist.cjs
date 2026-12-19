const assert=require("node:assert/strict");
const test=require("node:test");
const fs=require("node:fs");
const path=require("node:path");
const {nbaRows,nflRows,nflGradeBuckets,summarize,exactGameProjections,exactGameModelOnly,context}=require("../docs/dames-picks/results-watchlist.js");
const docs=path.join(__dirname,"../docs");
const read=name=>fs.readFileSync(path.join(docs,name),"utf8");
const common={player_id:"id",team:"NYK",game:"NYK @ BOS",stat:"AST",start:"2026-12-13T02:00:00Z",line:7,
 market_updated:"2026-12-13T01:00:00Z",captured_at:"2026-12-13T01:10:00Z",research_only:true,
 pickem_tier:"standard",standard_line_two_sided_verified:true,source_game_id:"exact",
 estimated_hit_chance:{modeled_direction:"More"},final_source:"NBA_CDN_FINAL"};
const ledger=(records)=>({status:"FROZEN_NEW_AI_ALL_MARKET",records});
test("research context keeps former-team exclusions distinct from DNP and graded results",()=>{
 const text=context("NBA",{rows:[],audit:{research_only:true,generated_at:"2026-12-18T05:00:00Z",
  summary:{statuses:{GRADED_RESEARCH:236,VOID_VERIFIED_DNP:5,EXCLUDED_VERIFIED_TRANSFER:2,PENDING_VERIFIED_FINAL:0}}}}).join(" ");
 assert.match(text,/236 graded/);assert.match(text,/5 verified DNP voids/);
 assert.match(text,/2 verified transfers excluded/);assert.match(text,/0 awaiting finals/);
});
test("NBA classifies verified push, void, decision and pending without using research replay or alternate tiers",()=>{
 const rows=nbaRows(ledger([
 {...common,grade:"GRADED",actual:8,direction_hit:true},
 {...common,line:8,grade:"GRADED",actual:8,direction_hit:null},
 {...common,line:9,grade:"GRADED",actual:8,direction_hit:false},
 {...common,line:10,grade:"EXCLUDED_VERIFIED_DNP",actual:null,verified_dnp_reason:"Verified"},
 {...common,line:11,grade:"PENDING"},
 {...common,line:12,pickem_tier:"demon",grade:"PENDING"},
 {...common,line:13,grade:"GRADED",actual:12,direction_hit:true},
 {...common,line:14,captured_at:common.start,grade:"PENDING"},
 ]));
 assert.deepEqual(summarize(rows,{stat:"AST",from:"2026-12-12",to:"2026-12-12"}),{win:1,loss:1,push:1,voided:1,pending:1,decisions:2,rate:50});
 assert.equal(summarize(rows,{from:"2026-12-13"}).rate,null);
 assert.equal(summarize(rows,{stat:"PTS"}).decisions,0);
 assert.throws(()=>nbaRows({...ledger([]),status:"REPLAY"}));
});
test("conflicting frozen versions fail closed",()=>{
 assert.equal(nbaRows(ledger([{...common,grade:"PENDING"},{...common,grade:"GRADED",actual:8,direction_hit:true}])).length,0);
});
test("NFL reviewed no-offense DNP is visible as void and excluded from win rate",()=>{
 const csv="game_id,player_id,target,line,odds_type,captured_at,grade_status,actual,result,won\n"+
  "exact,gsis-1,RUSH_YDS,6.5,standard,2026-11-14T18:00:00Z,void_verified_no_offensive_snap,,Void,\n";
 const empty="game_id,player_id,target,line,odds_type,captured_at,grade_status,actual,result,won\n";
 const rows=nflRows(csv,empty,{games:[{game_id:"exact",kickoff_utc:"2026-11-15T18:00:00Z"}]});
 assert.equal(rows.length,1);assert.equal(rows[0].result,"void");
 assert.equal(summarize(rows).voided,1);assert.equal(summarize(rows).decisions,0);assert.equal(summarize(rows).rate,null);
});
test("checked-in official NBA and NFL results reconcile to published aggregate receipts",()=>{
 const nba=summarize(nbaRows(JSON.parse(read("lagged_matchup_all_market_ledger.json"))));
 const nbaReceipt=JSON.parse(read("dames-picks/published_pick_settlement.json"));
 assert.equal(nba.decisions+nba.push,nbaReceipt.counts.graded);
 assert.equal(nba.voided,nbaReceipt.counts.verified_dnp_excluded);
 assert.equal(nba.pending,nbaReceipt.counts.pending??0);
 const nfl=summarize(nflRows(read("nfl/data/pp_graded_2026.csv"),read("nfl/data/pp_grading_pending_2026.csv"),JSON.parse(read("nfl/data/schedule_2026.json"))));
 const h=JSON.parse(read("nfl/data/grading_health_2026.json"));
 assert.equal(nfl.win,h.standard_wins);
 assert.equal(nfl.decisions,h.standard_settled);
 assert.equal(nfl.decisions+nfl.push,h.standard_graded_picks_including_pushes);
 assert.equal(nfl.pending,h.standard_pending_picks);
});
test("game view cannot reuse a stale matchup, alternate or post-tip projection",()=>{
 const game={id:"exact",start:common.start}, base={sport:"NBA",gameId:"exact",line:12,projection:14,captured:common.captured_at};
 const picks=[base,{...base,gameId:"other"},{...base,sport:"NFL"},{...base,captured:common.start},{...base,marketTier:"demon"}];
 assert.deepEqual(exactGameProjections({league:"NBA",picks,matchEvent:(p,g)=>p.gameId===g.id},game),[base]);
});
test("NFL evidence is filtered alongside results and missing or inconsistent splits stay unavailable",()=>{
 const {nflDecisionScope}=require("../docs/dames-picks/results-watchlist.js");
 const {proofGroup}=require("../scripts/export_nfl_standard_results.cjs");
 assert.equal(proofGroup({},"2026-11-13T01:59:59Z"),"legacy");
 assert.equal(proofGroup({},"2026-11-13T02:00:00Z"),"withheld");
 const item={day:"2026-11-15",stat:"REC",result:"win",count:5,supported:2,withheld:3,legacy:0};
 const rows=[item,{...item,stat:"FPTS",result:"loss"},{...item,day:"2026-11-01",supported:0,withheld:0,legacy:5}];
 const split=nflDecisionScope(rows,{stat:"REC",from:"2026-11-03"});
 assert.equal(split.supported.win,2);assert.equal(split.supported.loss,0);
 assert.equal(split.withheld.decisions,3);assert.equal(split.legacy.decisions,0);
 assert.equal(nflDecisionScope(rows).legacy.decisions,5);
 for(const withheld of [undefined,-1,true,4])assert.equal(nflDecisionScope([{...item,withheld}]),null);
});
test("compact NFL export is reproducible and fails closed when the official publication differs",()=>{
 const raw=read("nfl/data/standard_results_breakdown_2026.json");
 assert.ok(Buffer.byteLength(raw)<100_000);
 const snapshot=JSON.parse(raw), health=JSON.parse(read("nfl/data/grading_health_2026.json"));
 assert.deepEqual(snapshot,require("../scripts/export_nfl_standard_results.cjs").build());
 const compact=nflGradeBuckets(snapshot,health);
 assert.equal(summarize(compact).win,health.standard_wins);
 assert.throws(()=>nflGradeBuckets(snapshot,{...health,standard_wins:health.standard_wins-1}));
 assert.throws(()=>nflGradeBuckets({...snapshot,status:"unavailable"},health));
 assert.throws(()=>nflGradeBuckets({...snapshot,rows:[...snapshot.rows,snapshot.rows[0]]},health));
});
test("NBA model-only fallback joins exact ordered team names, tip and own team, excludes verified OUT",()=>{
 const game={away_name:"New York Knicks",home_name:"Boston Celtics",away_code:"NYK",home_code:"BOS",start:common.start};
 const p={is_pregame_prediction:true,line:null,direction:null,player:"Fixture",player_id:"1",stat:"AST",team:"NYK",
  projection:5,captured_at:common.captured_at,start:common.start,game:"New York Knicks @ Boston Celtics"};
 const archive=predictions=>({status:"IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE",predictions});
 const now=Date.parse("2026-12-13T01:45:00Z");
 const input=[p,
  {...p,player_id:"2",game:"NYK @ BOS"},
  {...p,player_id:"3",game:"Boston Celtics @ New York Knicks"},
  {...p,player_id:"4",team:"MIA"},
  {...p,player_id:"5",captured_at:common.start},
  {...p,player_id:"6",line:7},
  {...p,player_id:"7",direction:"More"},
  {...p,player_id:"8",start:"2026-12-13T03:00:00Z"},
  {...p,player_id:"9",captured_at:"2026-12-13T01:50:00Z"},
  {...p,player_id:"10"},
  {...p,player_id:"11"}, {...p,player_id:"11",projection:8},
  {...p,captured_at:"2026-12-13T01:15:00Z",projection:6},
 ];
 assert.deepEqual(exactGameModelOnly(archive(input),game,now,row=>row.player_id==="10"),
  {rows:[{player:"Fixture",playerId:"1",stat:"AST",projection:6,line:null}],excluded:1});
 assert.deepEqual(exactGameModelOnly(archive(input),{...game,away_name:""},now),{rows:[],excluded:0});
});

test("NBA homepage summary counts verified 30 Eastern calendar dates independently of active slate picks",()=>{
 const {nbaSummary}=require("../docs/dames-picks/results-watchlist.js");
 const capture="2026-11-14T21:40:00Z", tip="2026-11-15T00:00:00Z";
 const line={pickem_tier:"standard",standard_line_two_sided_verified:true,research_only:true,
  player_id:"123",game:"A @ B",team:"A",stat:"PTS",line:25.5,market_updated:capture,captured_at:capture,start:tip,
  estimated_hit_chance:{modeled_direction:"More"},grade:"GRADED",source_game_id:"exact",final_source:"NBA_CDN_FINAL",
  actual:27,direction_hit:true};
 const rows=[line,{...line,player_id:"456",actual:21,direction_hit:false},{...line,player_id:"789",pickem_tier:"goblin"},
  {...line,player_id:"909",market_updated:"2026-11-13T19:00:00Z",captured_at:"2026-11-13T20:00:00Z",start:"2026-11-14T00:00:00Z"}];
 const result=nbaSummary({status:"FROZEN_NEW_AI_ALL_MARKET",records:rows},Date.parse("2026-12-13T14:40:00Z"));
 assert.equal(result.decisions,2);assert.equal(result.rate,50);assert.equal(result.from,"2026-11-14");assert.equal(result.to,"2026-12-13");
});

test("native Live uses the shared scores without relabeling pregame or missing scores",()=>{
 const {liveScoreCards}=require("../docs/dames-picks/simple-app.js");
 const now=Date.parse("2026-12-18T23:30:00Z");
 const game=(id,start,state,awayScore,homeScore)=>({id,start,state,away:"AAA",home:"BBB",awayScore,homeScore});
 const cards=liveScoreCards({games:[
  game("later","2026-12-19T00:30:00Z","scheduled",0,0),
  game("past","2026-12-18T00:05:00Z","final",101,98),
  game("playing","2026-12-18T23:00:00Z","live",0,17),
  game("unknown","2026-12-18T23:05:00Z","live",null,7),
  game("waiting","2026-12-18T23:10:00Z","scheduled",0,0),
  game("future","2027-01-01T23:05:00Z","scheduled",0,0),
  game("dupe","2026-12-19T00:00:00Z","scheduled",0,0),
  game("dupe","2026-12-19T01:00:00Z","scheduled",0,0)
 ]},now);
 assert.deepEqual(cards.map(({id,state,awayScore,homeScore})=>[id,state,awayScore,homeScore]),[
  ["playing","live",0,17],["unknown","live",null,null],["waiting","waiting",null,null],
  ["later","upcoming",null,null],["past","final",101,98]
 ]);
});

test("historical replay preserves exact original direction and rejects hindsight, conflicting thresholds, wrong teams and demo offers",()=>{
 const {savedPickReplay,savedReplaySummary}=require("../docs/dames-picks/results-watchlist.js");
 const r={...common,player:"Example",player_id:"100",projection:8,grade:"GRADED",actual:6,direction_hit:false};
 const q={id:"q1",player:r.player,team:r.team,game:r.game,stat:r.stat,starts_at:r.start,observed_at:r.market_updated,source_generated_at:r.market_updated,line:5.5,tier:"goblin",more_tier:"goblin",less_tier:"goblin",is_demo:false,source:"independent_prizepicksapi_com"};
 const run=quotes=>savedPickReplay(ledger([r]),null,{status:"VERIFIED_PRETIP_PRIZEPICKS_QUOTES_ARCHIVE",quotes},null).standard;
 const rows=run([q]);assert.equal(rows[0].result,"loss");assert.equal(rows[0].alternate.kind,"legacy_tier_only");assert.equal(rows[0].alternate.result,"win");assert.equal(savedReplaySummary(rows,"legacy_tier_only").rescued,1);
 for(const bad of [{line:8},{team:"BOS"},{is_demo:true},{observed_at:"2026-12-13T01:20:00Z",source_generated_at:"2026-12-13T01:20:00Z"}])assert.equal(run([{...q,...bad}])[0].alternate,null);
 assert.equal(run([q,{...q,id:"q2",line:5}])[0].alternate,null);
 assert.equal(savedPickReplay(ledger([{...r,direction_hit:true}]),null,null,null).standard.length,0);
 assert.equal(savedReplaySummary([...rows,{...rows[0],line:8}],"legacy_tier_only").count,1);
});
test("verified Goblin replay needs original side, actual, final identity and preselection freeze",()=>{
 const {savedPickReplay}=require("../docs/dames-picks/results-watchlist.js");
 const r={...common,player:"Example",player_id:"100",grade:"GRADED",actual:6,direction_hit:false};
 const g={id:"g1",sport:"NBA",game_id:"fixture",player:r.player,player_id:r.player_id,stat:r.stat,line:5.5,side:"More",start:r.start,status:"win",actual:6,frozen_at:r.market_updated,final_evidence:[{source:"NBA_CDN_FINAL",source_game_id:r.source_game_id}]};
 const run=outcomes=>savedPickReplay(ledger([r]),null,null,{schema:"DAME_GOBLIN_CANDIDATES_V1",results:{outcomes}});
 assert.equal(run([g]).standard[0].alternate.kind,"verified_side");assert.equal(run([g]).goblin.length,1);
 assert.equal(run([{...g,frozen_at:"2026-12-13T01:20:00Z"}]).standard[0].alternate,null);
 assert.equal(run([{...g,final_evidence:[{source:"NBA_CDN_FINAL",source_game_id:"wrong"}]}]).standard[0].alternate,null);
 assert.equal(run([{...g,side:"Less",status:"loss"}]).standard[0].alternate,null);
 assert.equal(run([{...g,status:"pending",actual:null,final_evidence:[]}]).goblin[0].result,"pending");
});
test("published saved standard history reconciles to original ledger; input grades remain immutable",()=>{
 const {savedPickReplay}=require("../docs/dames-picks/results-watchlist.js");
 const standard=JSON.parse(read("lagged_matchup_all_market_ledger.json")),before=JSON.stringify(standard);
 const x=savedPickReplay(standard,JSON.parse(read("frozen_baseline_pregame_line_grades.json")),JSON.parse(read("prizepicks_pregame_line_archive.json")),JSON.parse(read("goblin_candidates.json")));
 const expected=nbaRows(standard);assert.equal(x.standard.length,expected.length);assert.equal(x.standard.filter(r=>r.result==="loss").length,expected.filter(r=>r.result==="loss").length);assert.equal(JSON.stringify(standard),before);
});

test("recent research reads immutable selection metadata, verifies outcomes and keeps PASS out of pick history",()=>{
 const {savedPickReplay}=require("../docs/dames-picks/results-watchlist.js");
 const pick={comparison_id:"p1",player:"Example",player_id:"100",team:"NYK",game:common.game,game_id:"fixture",start:common.start,stat:common.stat,line:7,side:"MORE",projection:8,frozen_at:common.captured_at};
 const outcome={comparison_id:"p1",status:"GRADED_RESEARCH",actual:6,side:"MORE",direction_result:"MISS",final_evidence:[{source:"NBA_CDN_FINAL",source_game_id:"verified"}]};
 const report=(p,o)=>({schema:"NBA_PROSPECTIVE_EXACT_LINE_AUDIT_V1",research_only:true,saved_picks:[p],outcomes:[o]});
 const run=(p,o)=>savedPickReplay(null,null,null,null,report(p,o)).exact;
 assert.equal(run(pick,outcome)[0].result,"loss");
 assert.equal(run(pick,outcome)[0].projection,8);
 assert.equal(run({...pick,side:"PASS"},{...outcome,side:"PASS",direction_result:"PASS"}).length,0);
 assert.equal(run(pick,{...outcome,direction_result:"HIT"}).length,0);
 assert.equal(run(pick,{comparison_id:"p1",status:"PENDING_VERIFIED_FINAL"})[0].result,"pending");
 assert.equal(savedPickReplay(null,null,null,null,{schema:report(pick,outcome).schema,research_only:true,outcomes:[outcome]}).available.exact,false);
});
