const assert=require("node:assert/strict");
const test=require("node:test");
const {readBytes}=require("../scripts/nfl_csv_storage.cjs");
const path=require("node:path");
const {nbaRows,nflRows,nflGradeBuckets,summarize,exactGameProjections,exactGameModelOnly,context}=require("../docs/dames-picks/results-watchlist.js");
const docs=path.join(__dirname,"../docs");
const read=name=>readBytes(path.join(docs,name)).toString("utf8");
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

test("recent outcomes use ET game dates, stat filters and decisions only",()=>{
 const {recentSummary}=require("../docs/dames-picks/results-watchlist.js");
 // 02:00 UTC on December 20 is still December 19 Eastern.
 const now=Date.parse("2026-12-20T02:00:00Z"), rows=[
  {day:"2026-11-19",stat:"AST",result:"loss",count:100},
  {day:"2026-11-20",stat:"AST",result:"win",count:2},
  {day:"2026-12-04",stat:"AST",result:"loss",count:3},
  {day:"2026-12-05",stat:"AST",result:"win"},
  {day:"2026-12-19",stat:"AST",result:"loss"},
  {day:"2026-12-19",stat:"AST",result:"void",count:8},
  {day:"2026-12-19",stat:"AST",result:"push"},
  {day:"2026-12-19",stat:"AST",result:"pending",count:50},
  {day:"2026-12-19",stat:"PTS",result:"win",count:20},
  {day:"2026-12-20",stat:"AST",result:"win",count:100}
 ];
 const wide=recentSummary(rows,30,now,"AST"), short=recentSummary(rows,15,now,"AST");
 assert.deepEqual([wide.from,wide.to,wide.win,wide.loss,wide.decisions],["2026-11-20","2026-12-19",3,4,7]);
 assert.deepEqual([short.from,short.to,short.win,short.loss,short.decisions,short.rate],["2026-12-05","2026-12-19",1,1,2,50]);
 assert.equal(recentSummary(rows,15,now,"PRA").rate,null);
 assert.equal(recentSummary([],15,Date.parse("2026-03-09T02:00:00Z")).from,"2026-02-22");
});

test("NBA graded forecast buckets remain independent of official picks",()=>{
 const {nbaRecentResearchRows,recentSummary}=require("../docs/dames-picks/results-watchlist.js");
 const now=Date.parse("2026-12-20T12:00:00Z");
 const fixture={schema:"NBA_PROSPECTIVE_RESEARCH_DAY_STAT_V1",research_only:true,generated_at:new Date(now).toISOString(),rows:[
  {day:"2026-12-02",stat:"AST",result:"loss",count:2},{day:"2026-12-19",stat:"AST",result:"win",count:3},
  {day:"2026-12-19",stat:"AST",result:"loss",count:1}
 ]};
 const rows=nbaRecentResearchRows(fixture);
 assert.equal(recentSummary(rows,30,now).rate,50);
 assert.equal(recentSummary(rows,15,now).rate,75);
 assert.equal(recentSummary([],15,now).rate,null);
 assert.throws(()=>nbaRecentResearchRows({...fixture,research_only:false}));
 const r=fixture.rows[0];
 for(const row of [r,{...r,day:"2026-02-30"},{...r,day:"2026-12-21"},{...r,result:"pending"},{...r,count:0}])
  assert.throws(()=>nbaRecentResearchRows({...fixture,rows:[...fixture.rows,row]}));
});

test("Combined Goblin headline uses one fully graded Eastern slate and never Standard",()=>{
 const {latestSettledGoblinDay}=require("../docs/dames-picks/results-watchlist.js");
 const complete={day:"2026-12-20",games:10,offers:535,win:439,loss:92,push:0,void:4,unresolved:0};
 const unresolved={day:"2026-12-21",games:3,offers:20,win:1,loss:0,push:0,void:0,unresolved:19};
 const future={...complete,day:"2026-12-23"};
 const payload={schema:"DAMES_NBA_GOBLIN_RESULTS_V1",generated_at:"2026-12-21T12:00:00Z",days:[complete,unresolved,future]};
 assert.equal(latestSettledGoblinDay(payload).rate.toFixed(1),"82.7");
 assert.equal(latestSettledGoblinDay({...payload,days:[unresolved]}),null);
 assert.throws(()=>latestSettledGoblinDay({...payload,days:[{...complete,win:440}]}));
 assert.throws(()=>latestSettledGoblinDay({...payload,days:[complete,complete]}));
 assert.throws(()=>latestSettledGoblinDay({...payload,schema:"NBA_PROSPECTIVE_RESEARCH_DAY_STAT_V1"}));
});

test("visible result cutoff tracks latest actual decision, not pending dates or filtered-out stats",()=>{
 const {latestDecisionDay}=require("../docs/dames-picks/results-watchlist.js");
 const rows=[{day:"2026-11-15",stat:"PTS",result:"win"},{day:"2026-12-22",stat:"AST",result:"loss"},
  {day:"2026-12-23",stat:"PTS",result:"pending"},{day:"2026-12-23",stat:"AST",result:"push"}];
 assert.equal(latestDecisionDay(rows),"2026-12-22");
 assert.equal(latestDecisionDay(rows,{stat:"PTS"}),"2026-11-15");
 assert.equal(latestDecisionDay(rows,{stat:"PTS",from:"2026-12-01"}),"");
});

test("Combined Goblin headline totals completed saved slates without counting an incomplete slate",()=>{
 const {goblinResultsSummary}=require("../docs/dames-picks/results-watchlist.js");
 const day=(day,games,win,loss,voided=0,unresolved=0)=>({day,games,win,loss,push:0,void:voided,unresolved,offers:win+loss+voided+unresolved});
 const input={schema:"DAMES_NBA_GOBLIN_RESULTS_V1",generated_at:"2026-12-23T23:36:00Z",days:[
  day("2026-12-20",10,439,92,4),day("2026-12-21",10,193,65),day("2026-12-22",3,150,28),
  day("2026-12-23",15,2,1,0,793)]};
 const result=goblinResultsSummary(input);
 assert.deepEqual([result.games,result.win,result.loss,result.voided,result.pending,result.latest.day],[23,782,185,4,793,"2026-12-22"]);
 assert.equal(result.rate.toFixed(2),"80.87");
 assert.throws(()=>goblinResultsSummary({...input,days:[...input.days,input.days[0]]}),/Invalid Goblin/);
});

test("unfinished prior Goblin slate remains visible across Eastern midnight without changing completed history",()=>{
 const {previousPendingGoblinDay,goblinResultsSummary}=require("../docs/dames-picks/results-watchlist.js");
 const complete={day:"2026-12-23",games:1,offers:10,win:7,loss:3,push:0,void:0,unresolved:0};
 const christmas={day:"2026-12-25",games:5,offers:285,win:164,loss:66,push:0,void:0,unresolved:55};
 const input={schema:"DAMES_NBA_GOBLIN_RESULTS_V1",generated_at:"2026-12-26T04:56:27Z",days:[complete,christmas]};
 assert.equal(previousPendingGoblinDay(input,Date.parse("2026-12-26T04:59:59Z")),null);
 assert.deepEqual(previousPendingGoblinDay(input,Date.parse("2026-12-26T05:00:00Z")),christmas);
 assert.equal(goblinResultsSummary(input).win,7);
 const done={...christmas,win:199,loss:86,unresolved:0};
 const resolved={...input,generated_at:"2026-12-26T06:00:00Z",days:[complete,done]};
 assert.equal(previousPendingGoblinDay(resolved,Date.parse("2026-12-26T06:01:00Z")),null);
 assert.equal(goblinResultsSummary(resolved).win,206);
 assert.throws(()=>previousPendingGoblinDay({...input,days:[christmas,christmas]},Date.parse("2026-12-26T05:00:00Z")),/Invalid Goblin/);
});
