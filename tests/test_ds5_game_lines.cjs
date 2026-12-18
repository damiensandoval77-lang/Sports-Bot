"use strict";
const {test}=require("node:test"),assert=require("node:assert/strict");
const {collect}=require("../docs/dames-picks/game-lines.js");
const cards=require("../docs/dames-picks/model-card-evidence.js");
const {partner,returnedFeed}=require("./fixtures/nba_returned_scope.cjs");
const savedQuote=require("./fixtures/ds5_lab_20261214_pretip_quotes.json").quotes.find(q=>q.model_attachment);
const now=Date.parse("2026-12-13T23:00:00Z"), iso=t=>new Date(t).toISOString();
const tip=now+20*60000, start=iso(tip);
const first={id:"401",start,away_code:"DET",home_code:"IND",away_name:"Detroit Pistons",home_name:"Indiana Pacers",state:"scheduled"};
const second={...first,id:"402",away_code:"UTA",away_name:"Utah Jazz"};
const market={NBA:{quotes:[]}};
const nba={league:"NBA",games:[first,second],picks:[],matchEvent:(p,g)=>p.gameId===g.id};
const request={league:"NBA",gameId:"401"};
const quote=(over={})=>({canonical_game_id:"401",league:"NBA",source:"the_odds_api",bookmaker:"prizepicks",is_standard:true,
 matchup:"Detroit Pistons @ Indiana Pacers",player:"Player A",market_key:"player_assists",line:4.5,
 event_start:start,observed_at:iso(now-1000),captured_at:iso(now),...over});
const preview=(rows,n=now)=>collect(nba,request,n,{market:{NBA:{quotes:rows}}});
test("only the selected game and verified supported markets",()=>{
 const rows=[quote(),quote({player:"Player B",market_key:"player_rebounds"}),
  quote({canonical_game_id:"402"}),quote({player:"Other matchup",matchup:"Indiana Pacers @ Detroit Pistons"}),
  quote({player:"Alternate",market_key:"player_assists_alternate"}),quote({is_standard:false,player:"Promo"}),
  quote({player:"Unverified",source:"unknown"}),quote({player:"After tip",captured_at:iso(tip)}),
  quote({player:"Future",observed_at:iso(now+1000),captured_at:iso(now+1000)})];
 const result=preview(rows);
 assert.deepEqual(result.lines.map(r=>[r.player,r.market,r.status,r.line]),
  [["Player A","Assists","Current standard lines",4.5],["Player B","Rebounds","Current standard lines",4.5]]);
 assert.equal(collect(nba,{...request,league:"NFL"},now,{market}).game,null);
 assert.equal(collect({...nba,games:[first,first]},request,now,{market}).game,null);
});
test("reject same-time contradiction, use later quote only and separate stale/archived",()=>{
 assert.equal(preview([quote(),quote({line:5.5})]).lines.length,0);
 const newest=quote({observed_at:iso(now),line:5.5});
 assert.equal(preview([quote(),newest]).lines[0].line,5.5);
 assert.equal(preview([quote({observed_at:iso(now-31*60000)})]).lines[0].status,"Saved pregame lines");
 assert.equal(preview([quote()],tip).lines[0].status,"Archived pregame lines");
});
test("NFL frozen rows stay exactly tied to captured pregame and enter archive at kickoff",()=>{
 const game={...first},q={sport:"NFL",gameId:"401",source:"PrizePicks",marketTier:"standard",playerId:"x",
  player:"QB",stat:"Passing Yards",line:225.5,captured:iso(now-1000)};
 const source={...nba,league:"NFL",games:[game]};
 const f={rows:[{p:q,game},{p:{...q,player:"Wrong ID",gameId:"402"},game},{p:{...q,player:"Late",captured:start},game}]};
 const result=collect(source,{...request,league:"NFL"},now,{frozen:f});
 assert.equal(result.lines.length,1);
 assert.equal(result.lines[0].status,"Saved pregame lines");
 assert.equal(collect(source,{...request,league:"NFL"},tip,{frozen:f}).lines[0].status,"Archived pregame lines");
});
test("moneylines must be paired, fresh, exact game and off at tip",()=>{
 const ml={id:"401",start,game:"Detroit Pistons @ Indiana Pacers",away:"+125",home:"-150",book:"DraftKings",observed_at:iso(now-1000)};
 const get=(override,n=now)=>collect({...nba,games:[{...first,moneyline:{...ml,...override}}]},request,n).moneyline;
 assert.ok(get({}));
 assert.equal(get({away:123}),null);
 assert.equal(get({id:"402"}),null);
 assert.equal(get({observed_at:iso(now-120000)}),null);
 assert.equal(get({},tip),null);
});
test("legacy NBA archived quote applies to exact ordered matchup only",()=>{
 const q={sport:"NBA",source:"PrizePicks archived standard",quoteOnly:true,quoteId:"verified",team:"DET",opponent:"IND",
  game:"Detroit Pistons @ Indiana Pacers",player:"Player A",start,captured:iso(now),stat:"PTS",line:11.5};
 const get=(override)=>collect({...nba,picks:[{...q,...override}]},request,tip).lines;
 assert.equal(get({}).length,1);
 assert.equal(get({opponent:"BOS"}).length,0);
 assert.equal(get({game:"Indiana Pacers @ Detroit Pistons"}).length,0);
});
test("game gaps require a recent exact fixture and a complete partner receipt",()=>{
 const {pendingReason,savedOnly}=require("../docs/dames-picks/game-lines.js");
 const info={start,listed:true,raw:5,teams:[],reason:"no_eligible_standard_lines",saved_only_ids:["99"]};
 const receipt={checked_at:iso(now-60000),status:"observed",games:{"401":info}};
 const feed={status:"available",partnerCoverage:receipt};
 assert.match(pendingReason(first,feed,now),/two-sided standard/);
 assert.equal(pendingReason(second,feed,now),"");
 assert.equal(pendingReason(first,feed,tip),"");
 assert.equal(pendingReason({...first,start:iso(tip+60000)},feed,now),"");
 assert.equal(pendingReason(first,{...feed,status:"unavailable"},now),"");
 const row=quote({source:"prizepicks_partner",provider_projection_id:"99"});
 assert.equal(savedOnly(row,feed,now),false,"a saved-only ID list without the independently accounted response is not proof");
 assert.equal(savedOnly({...row,provider_projection_id:"98"},feed,now),false);
 Object.assign(info,{listed:false,raw:0,reason:"fixture_not_listed"});
 assert.match(pendingReason(first,feed,now),/did not list this matchup/);
 receipt.checked_at=iso(now-91*60000);
 assert.equal(pendingReason(first,feed,now),"");
});

test("a shared later confirmation keeps the newest frozen version regardless of input order",()=>{
 const at=Date.parse("2026-12-14T01:40:00Z"),confirmed="2026-12-14T01:39:00Z";
 const old=partner(savedQuote,{observed_at:"2026-12-14T01:00:00Z",captured_at:"2026-12-14T01:00:00Z",provider_updated_at:"2026-12-14T00:59:00Z"});
 const latest=partner(savedQuote,{observed_at:"2026-12-14T01:20:00Z",captured_at:"2026-12-14T01:20:00Z",provider_updated_at:"2026-12-14T01:19:00Z"});
 latest.model_attachment.forecast_captured_at="2026-12-14T01:05:00Z";
 const probability=latest.model_attachment.probability;probability.counts.more++;probability.counts.less--;
 probability.more=probability.counts.more/probability.sample_size;probability.less=probability.counts.less/probability.sample_size;
 const game={id:old.canonical_game_id,start:old.event_start,state:"scheduled",away_code:"NOP",home_code:"SAC",away_name:"New Orleans Pelicans",home_name:"Sacramento Kings"};
 const source={league:"NBA",games:[game],picks:[]};
 const original=JSON.stringify([old,latest]);
 assert(cards.nba(old,at));assert(cards.nba(latest,at));assert.notEqual(cards.nba(old,at).estimate,cards.nba(latest,at).estimate);
 for(const rows of [[old,latest],[latest,old]]){
  const feed=returnedFeed(rows,confirmed,[latest]);
  const result=collect(source,{league:"NBA",gameId:game.id},at,{market:{NBA:feed}}).lines;
  assert.equal(result.length,1);assert.equal(result[0].seen,Date.parse(latest.observed_at));
  assert.equal(result[0].capturedAt,latest.captured_at);assert.equal(result[0].latestLineObservedAt,confirmed);
  assert.equal(result[0].comparison.forecastCapturedAt,latest.model_attachment.forecast_captured_at);
  assert.equal(result[0].comparison.estimate,cards.nba(latest,at).estimate);
 }
 assert.equal(JSON.stringify([old,latest]),original);
 // A newer original receipt cannot decide between two different prices with
 // the same effective observation time.
 const other={...savedQuote,line:old.line+1,observed_at:confirmed,captured_at:confirmed};delete other.model_attachment;
 for(const rows of [[old,other],[other,old],[old,other,latest],[other,latest,old]]){
  const feed=returnedFeed(rows,confirmed,[old]);
  assert.equal(collect(source,{league:"NBA",gameId:game.id},at,{market:{NBA:feed}}).lines.length,0);
 }
 const newerPrice={...other,line:other.line+1,observed_at:"2026-12-14T01:39:30Z",captured_at:"2026-12-14T01:39:30Z"};
 const feed=returnedFeed([old,other,latest,newerPrice],confirmed,[old]);
 const resolved=collect(source,{league:"NBA",gameId:game.id},at,{market:{NBA:feed}}).lines;
 assert.equal(resolved.length,1);assert.equal(resolved[0].line,newerPrice.line);assert.equal(resolved[0].capturedAt,newerPrice.captured_at);
});
