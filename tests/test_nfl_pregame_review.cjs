const test=require("node:test"),assert=require("node:assert/strict");
const m=require("../docs/dames-picks/nfl-pregame-review.js");
const now=Date.parse("2026-12-26T18:00:00Z"),start="2026-12-26T20:00:00Z";
const c={player:"Test Player",playerId:"00-1",team:"LA",stat:"REC_YDS",line:50,start};
const schedule={season:2026,games:["a","b","c","d"].map(game_id=>({game_id,status:"final",kickoff_utc:"2026-12-20T18:00:00Z"}))};
const g=(game_id,team,yards)=>({game_id,players:[{player_id:"00-1",team,receiving_yards:yards}]});
const e=(...args)=>({...g(...args),verified_final:true,source:"ESPN_COMPLETED_EXPLICIT_STATS",fetched_at:"2026-12-21T18:00:00Z"});
test("same-team paired source scope and exact mismatch",()=>{
 const x=m.compare(c,schedule,[g("a","LA",60),g("b","SF",100),g("c","LA",40),g("d","LA",55)],[e("a","LAR",54),e("b","SF",100),e("c","LA",45)],now);
 assert.equal(x.matched_games,2);assert.equal(x.prior_team_games,1);assert.equal(x.nflverse,100);assert.equal(x.espn,99);assert.equal(x.status,"mismatch");assert.equal(x.mismatches.length,1);assert.deepEqual(x.hit_rate,{games:3,over:2,under:1,push:0,scope:"current_team_only_nflverse_observed_games"});assert.equal(x.pfr,null);
});
test("no fabricated values when data missing or nonnumeric",()=>{
 const x=m.compare(c,schedule,[g("a","LA",null)],[e("a","LA",20)],now);
 assert.equal(x.espn,null);assert.equal(x.espn_observed_total,20);assert.equal(x.hit_rate,null);assert.equal(x.status,"single_or_missing");
});
test("risk uses total exposure and cap; no bankroll guess",()=>{
 assert.equal(m.exposure(5000,80,25).status,"over_limit");
 assert.equal(m.exposure(5000,80,20).status,"within_limit");
 assert.equal(m.exposure(null,0,10).status,"unknown");
});
const leg={game_id:"a",contract_id:"abc",start,player:"Josh Jacobs",team:"GB",kind:"rushing_yards",period:"third_quarter",price:.5,stake:100,ask_size:300,observed_at:"2026-12-26T17:59:00Z",quote_source:"manual"};
test("separate position gross return is not multiplied by other legs",()=>{
 const r=m.marketReview({type:"separate",bankroll:5000,already_at_risk:0,legs:[leg]},now);
 assert.equal(r.rows[0].payout,200);assert.equal(r.rows[0].decimal,2);
 assert.ok(r.issues.some(s=>s.includes("quarter")));assert.ok(r.issues.some(s=>s.includes("excluded player")));
 assert.equal(r.status,"hypothetical_review_only");assert.equal(r.weakest_leg,null);
});
test("combo requires actual quote, flags same game, 80c padding and total cap",()=>{
 const r=m.marketReview({type:"combo",stake:100,bankroll:5000,already_at_risk:0,legs:[{...leg,kind:"game_total",period:"full_game",price:.8},{...leg,contract_id:"other",kind:"game_total",period:"full_game"}]},now);
 assert.ok(r.issues.some(s=>s.includes("actual fresh combo")||s.includes("Actual fresh combo")));
 assert.ok(r.issues.some(s=>s.includes("Shared game")));assert.ok(r.issues.some(s=>s.includes("80¢")));assert.ok(r.issues.some(s=>s.includes("one game total")));assert.equal(r.combo_return,null);
});
test("weather unknown and high wind explicitly flag review",()=>{
 assert.ok(m.checklist({},leg,now).some(s=>s.includes("weather")));
 const x=m.checklist({weather:{game_id:"a",roof:"outdoors",wind_mph:18,temp_f:45,rain:false,source:"NWS",observed_at:"2026-12-26T17:00:00Z",valid_from:"2026-12-26T19:00:00Z",valid_until:"2026-12-26T21:00:00Z"}},leg,now);
 assert.ok(x.some(s=>s.includes("weather risk")));
});

test("public book exact token and bid/ask depth, no trading",async()=>{
 const calls=[];const f=async url=>{calls.push(url);return {ok:true,json:async()=>({market:"market-id",asset_id:"123",timestamp:String(now),asks:[{price:"0.60",size:"10"},{price:"0.50",size:"20"}],bids:[{price:"0.47",size:"10"},{price:"0.49",size:"30"}]})}};
 const x=await m.bookReceipt(f,"123",now);
 assert.equal(x.best_ask.price,.5);assert.equal(x.best_bid.price,.49);assert.equal(x.contract_verified,false);
 assert.equal(calls.length,1);assert.ok(calls[0].startsWith("https://clob.polymarket.com/book?"));
});
test("NWS hourly receipt covers kickoff window but doesn't certify venue",async()=>{
 const calls=[];const f=async url=>{calls.push(url);return {ok:true,json:async()=>url.includes("/points/")?{properties:{forecastHourly:"https://api.weather.gov/gridpoints/TEST/1,1/forecast/hourly"}}:{properties:{periods:[0,1,2].map(i=>({startTime:new Date(Date.parse(start)+i*3600000).toISOString(),endTime:new Date(Date.parse(start)+(i+1)*3600000).toISOString(),temperatureUnit:"F",temperature:50-i,windSpeed:i===1?"12 to 19 mph":"10 mph",shortForecast:i===1?"Rain Showers":"Cloudy"}))}}}};
 const x=await m.weatherReceipt(f,40,-75,start,now);assert.equal(x.wind_mph,19);assert.equal(x.rain,true);assert.equal(x.venue_verified,false);assert.equal(calls.length,2);
});

test("stale or absent prediction board cannot certify currentness",()=>{
 assert.equal(m.captureHealth({season:2026,rows:10,captured_at:"2026-12-21T18:00:00Z"},now).status,"stale");
 assert.equal(m.captureHealth(null,now).status,"unavailable");
 assert.equal(m.captureHealth({season:2026,rows:10,captured_at:start},now).status,"unavailable");
});
test("historical lookup works without any forecast or live quote",()=>{
 const p={game_id:"a",players:[{player:"Test Player",player_id:"00-1",team:"LA",receiving_yards:60}]};
 const x={schedule,source:[p],espn:[],health:{status:"stale"}};
 const found=m.findHistoricalPlayer(x,"Test Player","LAR","REC_YDS",50,now);
 assert.equal(found.status,"history_only");assert.equal(found.contract.playerId,"00-1");
 assert.equal(m.compare(found.contract,schedule,[p],[],now).hit_rate.games,1);
 assert.equal(m.findHistoricalPlayer(x,"Test Player","SF","REC_YDS",50,now).status,"no_observed_player");
 const dup={...p,players:[...p.players,{...p.players[0],player_id:"00-2"}]};
 assert.equal(m.findHistoricalPlayer({...x,source:[dup]},"Test Player","LA","REC_YDS",50,now).status,"ambiguous_player");
});
