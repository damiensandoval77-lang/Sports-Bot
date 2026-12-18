"use strict";
const {test}=require("node:test"),assert=require("node:assert/strict");
require("../docs/dames-picks/feeds.js");
const m=globalThis.DamesPicksModel;
const {collect}=require("../docs/dames-picks/game-lines.js");
const {frozenNFLBoard}=require("../docs/dames-picks/slate-context.js");
const today=require("../docs/dames-picks/simple-today.js");
const now=Date.parse("2026-12-14T05:30:00Z"),sha="a".repeat(40);
const kickoff="2026-12-15T01:15:00Z",captured="2026-12-14T02:09:40Z";
const schedule={season:2026,games:[{game_id:"2026_15_PIT_JAX",away:"PIT",home:"JAX",kickoff_utc:kickoff}]};
const original={provider_projection_id:"17920167",provider_game_id:"provider-game",provider_start_time:kickoff,
 game_id:"2026_15_PIT_JAX",player:"Mason Rudolph",team:"PIT",opponent:"JAX",stat:"Pass Yards",target:"PASS_YDS",
 line:182.5,odds_type:"standard",source:"PrizePicks",quote_only:true,projection:null,model_estimate:null,
 captured_at:captured,source_commit:sha,verification:"PINNED_PROVIDER_RECEIPT_AND_EXACT_SCHEDULE",reason:"outside_trained_target_support"};
const snapshot=records=>({schema:"NFL_STANDARD_QUOTE_ONLY_V1",season:2026,source:"PrizePicks",source_commit:sha,
 captured_at:captured,records,frozen_records:[]});
const game={id:"2026_15_PIT_JAX",away_code:"PIT",home_code:"JAX",start:kickoff,state:"scheduled"};
const source=picks=>({league:"NFL",games:[game],picks,nflFrozenCapture:captured,
 matchEvent:(p,g)=>p.gameId===g.id&&Date.parse(p.start)===Date.parse(g.start)&&p.team===g.away_code&&p.opponent===g.home_code});

test("NFL verified quote survives model omission and midnight without acquiring a model",()=>{
 const picks=m.nflQuoteOnly(snapshot([original]),schedule,now);
 assert.equal(picks.length,1);assert.equal(picks[0].player,"Mason Rudolph");assert.equal(picks[0].line,182.5);
 for(const field of ["playerId","projection","direction","chance","modelId","actual","hit"])assert.equal(picks[0][field],null);
 assert.equal(m.hitEstimate(picks[0]),null);
 const data=source(picks),lines=collect(data,{league:"NFL",gameId:game.id},now).lines;
 assert.equal(lines.length,1);assert.equal(lines[0].comparison,null);assert.equal(lines[0].status,"Saved pregame lines");
 const board=today.buildSlate(data,now,{collect});
 assert.equal(board.groups[0].player,"Mason Rudolph");assert.equal(board.records[0].signal.text,"Quote only");
 assert.equal(board.records[0].projection,null);assert.equal(board.records[0].estimate,null);
 assert.equal(collect(data,{league:"NFL",gameId:game.id},Date.parse(kickoff)).lines[0].status,"Archived pregame lines");
});
test("NFL malformed, mismatched, promotional, future and post-kickoff quotes are withheld",()=>{
 const bad=[{odds_type:"goblin"},{projection:200},{model_estimate:.7},{source_commit:"latest"},
  {game_id:"wrong"},{team:"BUF"},{opponent:"PIT"},{provider_start_time:"2026-12-15T01:16:00Z"},
  {captured_at:kickoff},{captured_at:"2026-12-14T06:00:00Z"},{line:"182.5"},{target:"REC_YDS"},
  {verification:"NAME_MATCH"},{quote_only:false},{provider_projection_id:""}];
 for(const change of bad)assert.deepEqual(m.nflQuoteOnly(snapshot([{...original,...change}]),schedule,now),[],JSON.stringify(change));
 assert.deepEqual(m.nflQuoteOnly(snapshot([original]),{...schedule,games:[...schedule.games,...schedule.games]},now),[]);
 assert.deepEqual(m.nflQuoteOnly({...snapshot([original]),captured_at:"2026-12-14T06:00:00Z"},schedule,now),[]);
});
test("NFL quote archive keeps latest original receipt and rejects simultaneous contradictions",()=>{
 const s={...snapshot([original]),frozen_records:[original,{...original,captured_at:"2026-12-13T23:00:00Z",line:180.5}]};
 assert.equal(m.nflQuoteOnly(s,schedule,now).length,1);assert.equal(m.nflQuoteOnly(s,schedule,now)[0].line,182.5);
 assert.deepEqual(m.nflQuoteOnly(snapshot([original,{...original,line:184.5}]),schedule,now),[]);
 const later={...original,captured_at:"2026-12-14T03:00:00Z",line:184.5};
 assert.equal(m.nflQuoteOnly({...s,records:[later]},schedule,now)[0].captured,later.captured_at);
});
test("unsupported NFL markets require explicit provider pregame evidence and remain quote only",()=>{
 const raw={...original,stat:"FG Made",target:null,reason:"provider_stat_not_modeled",provider_player_id:"99",provider_is_pregame:true};
 const out=m.nflQuoteOnly(snapshot([raw]),schedule,now);
 assert.equal(out[0].providerPlayerId,"99");assert.equal(out[0].sourceIdentity,"prizepicks");assert.equal(out[0].providerIsPregame,true);
 assert.equal(out.length,1);assert.equal(out[0].stat,"FG Made");assert.equal(out[0].target,null);assert.equal(out[0].projection,null);
 for(const change of [{provider_is_pregame:false},{provider_player_id:""},{target:"FPTS"}])
  assert.deepEqual(m.nflQuoteOnly(snapshot([{...raw,...change}]),schedule,now),[]);
});
test("existing NFL frozen models retain exact pregame cohorts across Eastern midnight",()=>{
 const p={...m.nflQuoteOnly(snapshot([original]),schedule,now)[0],playerId:"00-1",quoteOnly:false,
  chanceMethod:"NFL_FROZEN_MODEL",projection:190,direction:"MORE"};
 assert.equal(frozenNFLBoard(source([p]),now).rows.length,1);
 assert.equal(frozenNFLBoard({...source([p]),nflFrozenCapture:"invalid"},now).rows.length,0);
 assert.equal(frozenNFLBoard(source([{...p,captured:kickoff}]),Date.parse(kickoff)+1000,{includeStarted:true}).rows.length,0);
});
test("a later model supersedes only its exact provider offer without joining a quote by name",()=>{
 const quotes=m.nflQuoteOnly(snapshot([original]),schedule,now);
 const modeled={...quotes[0],quoteOnly:false,modelId:original.provider_projection_id,projection:190,playerId:"00-1"};
 assert.deepEqual(m.mergeNFLQuoteOnly([modeled],quotes),[modeled]);
 assert.equal(m.mergeNFLQuoteOnly([{...modeled,modelId:"different-offer"}],quotes).length,2);
 assert.equal(m.mergeNFLQuoteOnly([{...modeled,gameId:"another-game"}],quotes).length,2);
 assert.equal(quotes[0].projection,null);
});
test("distinct provider-declared NFL standard thresholds both remain visible",()=>{
 const picks=m.nflQuoteOnly(snapshot([original,{...original,provider_projection_id:"second-standard",line:184.5}]),schedule,now);
 const board=today.buildSlate(source(picks),now,{collect});
 assert.deepEqual(board.records.map(r=>r.line).sort((a,b)=>a-b),[182.5,184.5]);
 assert.equal(board.groups.length,1);
});
const nbaGame={id:"401",game:"Detroit Pistons @ Indiana Pacers",away:"Detroit Pistons",home:"Indiana Pacers",
 away_abbreviation:"DET",home_abbreviation:"IND",start:"2026-12-13T22:00:00Z"};
const nbaQuote={league:"NBA",canonical_game_id:"401",event_id:"event-401",event_start:nbaGame.start,matchup:nbaGame.game,
 source:"the_odds_api",bookmaker:"prizepicks",is_standard:true,market_key:"player_points",player:"Player A",line:21.5,
 player_identity_verified:false,model_projection:null,hit_estimate:null,grade:null,
 observed_at:"2026-12-13T21:00:00Z",captured_at:"2026-12-13T21:01:00Z"};
const nba=quotes=>m.nbaStandardQuotes({schema:1,source:"the_odds_api",quotes},{games:[nbaGame]},now);
test("NBA Live receives original saved shared quotes without invented identities or predictions",()=>{
 const out=nba([nbaQuote]);assert.equal(out.length,1);assert.equal(out[0].line,21.5);
 assert.equal(out[0].captured,nbaQuote.captured_at);assert.equal(out[0].gameId,"401");assert.equal(out[0].team,"");
 for(const field of ["playerId","projection","direction","chance","actual","hit"])assert.equal(out[0][field],null);
 assert.equal(out[0].quoteOnly,true);assert.equal(out[0].grade,"UNMODELED");
});
test("NBA Live quote adapter rejects wrong games, post-tip capture, promotions and contradictory quotes",()=>{
 for(const change of [{canonical_game_id:"402"},{matchup:"Indiana Pacers @ Detroit Pistons"},{is_standard:false},
  {captured_at:nbaGame.start},{observed_at:"2026-12-13T21:02:00Z"},{market_key:"player_points_alternate"},{line:"21.5"},
  {event_start:"2026-12-13T22:01:00Z"},{event_start:"2026-12-13T21:00:00Z"},{grade:"WIN"},{model_projection:25},
  {player_identity_verified:true}])assert.deepEqual(nba([{...nbaQuote,...change}]),[]);
 assert.deepEqual(nba([nbaQuote,{...nbaQuote,line:22.5}]),[]);
 assert.equal(nba([nbaQuote,{...nbaQuote,observed_at:"2026-12-13T21:00:30Z",line:22.5}])[0].line,22.5);
});
test("mixed board displays only genuine two-sided partner lines matched to the scheduled teams",()=>{
 require("../docs/dames-picks/model-card-evidence.js");
 const pp={...nbaQuote,source:"prizepicks_partner",event_id:"pp:205012",provider_projection_id:"12345",
  provider_player_id:"222",odds_type:"standard",allowed_wager_types:"under_or_over",duration:"Full",
  is_promo:false,provider_team:"DET",provider_opponent:"IND",provider_start_time:nbaQuote.event_start,
  provider_updated_at:nbaQuote.observed_at,observed_at:nbaQuote.captured_at};
 const quotes=[pp,{...nbaQuote,player:"Player B"},{...pp,player:"Player C",is_promo:true},
               {...pp,player:"Player D",provider_team:"PHX"}];
 const out=m.nbaStandardQuotes({schema:1,source:"nba_standard_board",quotes},{games:[nbaGame]},now);
 assert.deepEqual(out.map(p=>p.player),["Player A","Player B"]);
 const g={...nbaGame,away_code:"DET",home_code:"IND",state:"final"};
 const detail=collect({league:"NBA",games:[g]},{league:"NBA",gameId:"401"},now,{market:{NBA:{quotes}}});
 assert.deepEqual(detail.lines.map(p=>p.player),["Player A","Player B"]);
});
