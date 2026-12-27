const test=require("node:test"),assert=require("node:assert/strict"),m=require("../docs/dames-picks/partner-research.js");
const now=Date.parse("2026-12-27T00:45:00Z"),start="2026-12-27T01:00:00Z",seen="2026-12-27T00:44:00Z",r={league:"NBA",game_id:"g",player_id:"42",player:"Example",team:"ATL",away:"ATL",home:"MIA",start,observed_at:seen};
const f={league:"NBA",id:"g",start:Date.parse(start),away:"ATL",home:"MIA"},p={sport:"NBA",gameId:"g",playerId:"42",team:"ATL",start,stat:"PTS",line:20.5,projection:22,captured:"2026-12-27T00:30:00Z"};
const wrap=(source,records)=>({schema:m.SCHEMA,source,authorized_local_use:true,records});
const c={...r,context:{projected_minutes:34,minutes_low:30,minutes_high:36,usage_percent:25,defense_rank:12,projections:{PTS:24}}};
const b={...r,stat:"PTS",line:20.5,period:"full",provider_line_id:"line1",provider_event_id:"event1",provider_player_id:"source42",prices:[{book:"dk",side:"yes",prob:.55},{book:"dk",side:"no",prob:.5},{book:"kalshi",side:"yes",prob:.51,fee:.01,size:100}]};
test("CourtAI exact player/team/game research with frozen baseline",()=>{
 const x=m.reportFor(m.normalize(wrap("courtai",[c]),now),f,[p],null,now);
 assert.equal(x.length,1);assert.equal(x[0].baseline.PTS,22);assert.equal(x[0].record.context.projected_minutes,34);
 assert.equal(m.reportFor(m.normalize(wrap("courtai",[c]),now),f,[{...p,playerId:"43"}],null,now).length,0);
});
test("stale, future, unlicensed and duplicate imports fail closed",()=>{
 assert.equal(m.ageState({...b,observed_at:"2026-12-26T22:00:00Z"},"bestbook",now),"stale");
 assert.throws(()=>m.normalize(wrap("courtai",[{...c,observed_at:start}]),now));
 assert.throws(()=>m.normalize({...wrap("courtai",[c]),authorized_local_use:false},now));
 assert.throws(()=>m.normalize(wrap("courtai",[c,c]),now));
});
test("BestBook same-book two-sided no-vig, not cross-book or exchange",()=>{
 const x=m.normalize(wrap("bestbook",[b]),now),a=m.reportFor(x,f,[p],null,now)[0];
 assert.equal(a.baseline.PTS,22);assert.equal(a.fair.length,1);assert.equal(a.fair[0].book,"dk");assert.ok(Math.abs(a.fair[0].over-.55/1.05)<1e-10);
 assert.deepEqual(m.noVig({...b,line:20}),[]);assert.deepEqual(m.noVig({...b,prices:[b.prices[0],{book:"fd",side:"no",prob:.5}]}),[]);
});
test("reject quarters, wrong stat, conflicting contract and malformed minutes",()=>{
 assert.throws(()=>m.normalize(wrap("bestbook",[{...b,period:"3q"}]),now));
 assert.throws(()=>m.normalize(wrap("bestbook",[{...b,stat:"PASS_YDS"}]),now));
 assert.throws(()=>m.normalize(wrap("courtai",[{...c,context:{projected_minutes:34,minutes_high:20}}]),now));
 assert.throws(()=>m.normalize(wrap("bestbook",[{...b,prices:[b.prices[0],b.prices[0]]}]),now));
});
test("future baseline and mismatched fixture do not join",()=>{
 const x=m.normalize(wrap("courtai",[c]),now);
 assert.equal(m.reportFor(x,{...f,home:"BOS"},[p],null,now).length,0);
 assert.equal(m.reportFor(x,f,[{...p,captured:start}],null,now)[0].baseline.PTS,null);
 assert.equal(m.reportFor(x,f,[p],null,now+7*3600000)[0].status,"stale");
});

const king={...r,stat:"PTS",period:"full",line:20.5,scenario:"baseline",source_reference:"user-authorized MCP response",projection:23.2,over_probability:.58,draws:10000};
test("SportsKing matches the exact full-game line and separates scenario",()=>{
 const x=m.reportFor(m.normalize(wrap("sportsking",[king]),now),f,[p],null,now)[0];
 assert.equal(x.record.projection,23.2);assert.equal(x.baseline.PTS,22);assert.deepEqual(x.fair,[]);
 const what=m.normalize(wrap("sportsking",[{...king,scenario:"what_if"}]),now);
 assert.deepEqual(m.reportFor(what,f,[p],null,now)[0].baseline,{});
 assert.throws(()=>m.normalize(wrap("sportsking",[{...king,over_probability:1.5}]),now));
 assert.throws(()=>m.normalize(wrap("sportsking",[{...king,source_reference:""}]),now));
});
test("NFL target codes join without substituting the display label",()=>{
 const k={...king,league:"NFL",stat:"REC_YDS",line:50.5},g={...f,league:"NFL"},q={...p,sport:"NFL",stat:"Receiving Yards",target:"REC_YDS",line:50.5,projection:54};
 assert.equal(m.reportFor(m.normalize(wrap("sportsking",[k]),now),g,[q],null,now)[0].baseline.REC_YDS,54);
});

test("copy request uses exact fixture and one canonical player only",()=>{
 const player={...p,player:"Example"},x={fixture:f,picks:[player],playerId:"42"};
 const prompt=m.requestText(x,"sportsking");
 assert.ok(prompt.includes('"player_id":"42"'));assert.ok(prompt.includes('"line":20.5'));
 assert.ok(prompt.includes("Do not fabricate"));assert.equal(m.requestText({...x,playerId:"43"},"courtai"),null);
 assert.equal(m.requestText({fixture:f,picks:[player,{...player,playerId:"43"}]},"sportsking"),null);
 assert.equal(m.requestText({...x,fixture:{...f,league:"NFL"}},"courtai"),null);
});

test("home selector admits exact unique games on selected day or live only",()=>{
 const game={id:"g",start,away_code:"ATL",home_code:"MIA",state:"live"};
 const next={...game,id:"h",start:"2026-12-28T01:00:00Z",state:"upcoming"};
 const bad={...game,id:"bad",away_code:"MIA"};
 const games=[game,next,bad,{...game,id:"dup"},{...game,id:"dup"}];
 assert.deepEqual(m.slateFixtures({league:"NBA",games,day:"2026-12-26"}),[f]);
 assert.deepEqual(m.slateFixtures({league:"NBA",games,liveOnly:true}),[f]);
 assert.deepEqual(m.slateFixtures({league:"NBA",games,day:"2026-12-25"}),[]);
});
