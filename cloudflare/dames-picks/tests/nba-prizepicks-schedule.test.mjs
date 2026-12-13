import {test} from "node:test";
import assert from "node:assert/strict";
import { matchPregame,sameQuoteEvent,eligibleQuote,verifiedStarterQuota } from "../src/nba-prizepicks-schedule.js";
import { oddsURL } from "../src/odds-collector.js";
const now=Date.parse("2026-12-13T19:30:00Z");
const cutoff=Date.parse("2026-12-13T20:00:00Z");
const event={id:"a".repeat(32),sport_key:"basketball_nba",home_team:"Brooklyn Nets",away_team:"Boston Celtics",commence_time:"2026-12-13T20:10:00Z"};
const fixture={id:"401910098",home:"Brooklyn Nets",away:"Boston Celtics",start:"2026-12-13T20:00:00Z",game_state:"pre"};
const schedule={generated_at:"2026-12-13T13:03:29Z",games:[fixture]};
test("actual ten-minute provider drift maps only by both teams and keeps earlier cutoff",()=>{
 const r=matchPregame([event],schedule,now);
 assert.equal(r.length,1);
 assert.equal(r[0].deadline,cutoff);
 assert.ok(sameQuoteEvent(event,event,cutoff,now));
 assert.equal(sameQuoteEvent(event,event,cutoff,cutoff),false);
 assert.equal(sameQuoteEvent({...event,away_team:"Other"},event,cutoff,now),false);
});
test("ambiguous, stale, swapped, live, postponed or out-of-window games are not charged",()=>{
 for(const s of [{...schedule,games:[fixture,{...fixture,id:"401910099"}]}, {...schedule,generated_at:"2026-12-12T13:00:00Z"},
  {...schedule,games:[{...fixture,home:fixture.away,away:fixture.home}]},
  {...schedule,games:[{...fixture,game_state:"live"}]},
  {...schedule,games:[{...fixture,start:"2026-12-13T20:35:00Z"}]}]){
  assert.deepEqual(matchPregame([event],s,now),[]);
 }
 assert.deepEqual(matchPregame([event,event],schedule,now),[]);
 assert.deepEqual(matchPregame([event],schedule,cutoff),[]);
 assert.deepEqual(matchPregame([event],schedule,now,new Map([[event.id,now]])),[]);
});
test("Starter only, one points market, two-sided normalizer output with strict freshness and pretip",()=>{
 const row={bookmaker:"prizepicks",market_key:"player_points",market_tier:"standard",is_alternate:false,
  market_observed_at:"2026-12-13T19:19:00Z",collected_at:new Date(now).toISOString()};
 assert.ok(eligibleQuote(row,cutoff,now));
 for(const r of [{...row,bookmaker:"underdog"},{...row,market_key:"player_assists"},
  {...row,market_observed_at:"2026-12-13T18:59:00Z"},{...row,market_observed_at:"2026-12-13T19:31:00Z"},
  {...row,is_alternate:true}])assert.equal(eligibleQuote(r,cutoff,now),false);
 assert.equal(eligibleQuote(row,cutoff,cutoff),false);
 assert.ok(verifiedStarterQuota({used:1,last:0,remaining:499}));
 assert.equal(verifiedStarterQuota({used:1,last:0,remaining:9999}),false);
 assert.equal(verifiedStarterQuota({used:499,last:0,remaining:1}),false);
 const url=oddsURL("NBA",event.id,["player_points"],{pointsOnly:true});
 assert.equal(url.searchParams.get("bookmakers"),"prizepicks");
 assert.throws(()=>oddsURL("NBA",event.id,["player_points","player_assists"],{pointsOnly:true}));
});

test("scheduled Starter path claims before spending, stores canonical cutoff, and cannot buy same game again",async()=>{
 const {collectOddsIfEnabled}=await import("../src/odds-collector.js");
 const claims=new Set(),inserted=[],requests=[];
 const db={
  prepare(sql){
   let args=[];
   return {bind(...a){args=a;return this;},
    async all(){return {results:sql.includes("SELECT event_id FROM nba_starter_event_claims")?
      [...claims].map(id=>({event_id:id})):[]};},
    async run(){
     if(sql.startsWith("INSERT OR IGNORE INTO nba_starter_event_claims")){
      const newClaim=!claims.has(args[0]);claims.add(args[0]);return {meta:{changes:Number(newClaim)}};
     }
     return {meta:{changes:1}};
    },get args(){return args;}};
  },async batch(rows){inserted.push(...rows.map(r=>r.args));return rows.map(()=>({meta:{changes:1}}));}
 };
 const quote={...event,bookmakers:[{key:"prizepicks",markets:[{key:"player_points",last_update:"2026-12-13T19:24:00Z",outcomes:[
  {name:"Over",description:"Sample Player",point:20.5},
  {name:"Under",description:"Sample Player",point:20.5}
 ]}]}]};
 const fetcher=async (raw,options)=>{
  assert.equal(options.redirect,"manual"); // workerd rejects the Fetch API error mode.
  const url=new URL(raw);
  requests.push(url.href);
  if(url.hostname==="damiensandoval77-lang.github.io")return new Response(null,{status:503});
  if(url.pathname.endsWith("/events"))return Response.json([event],{headers:{"x-requests-last":"0","x-requests-remaining":"499","x-requests-used":"1"}});
  assert.ok(claims.has(event.id));
  assert.equal(url.searchParams.get("bookmakers"),"prizepicks");
  assert.equal(url.searchParams.get("markets"),"player_points");
  return Response.json(quote,{headers:{"x-requests-last":"1","x-requests-remaining":"498","x-requests-used":"2"}});
 };
 const env={APP_STAGE:"staging",PAID_PROVIDER_REQUESTS:"enabled",ODDS_API_COLLECTION:"enabled",
  ODDS_API_NBA_PRIZEPICKS_STARTER_ONLY:"enabled",ODDS_API_KEY:"fixture-key-not-real",
  ODDS_API_MONTHLY_CREDIT_CAP:"100",ODDS_API_DAILY_CREDIT_CAP:"12",DB:db,
  ASSETS:{fetch:async req=>{assert.equal(new URL(req.url).pathname,"/nba_schedule.json");return Response.json(schedule);}}};
 const run=await collectOddsIfEnabled(env,{fetcher,now,clock:()=>now});
 assert.equal(run.status,"ok");assert.equal(run.quotes_stored,1);
 assert.equal(inserted[0][3],new Date(cutoff).toISOString());
 assert.equal((await collectOddsIfEnabled(env,{fetcher,now:now+60000,clock:()=>now+60000})).paid_requests,0);
 assert.equal(requests.filter(u=>u.includes("markets=")).length,1);
});
