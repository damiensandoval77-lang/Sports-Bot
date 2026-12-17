const {test}=require("node:test");
const assert=require("node:assert/strict");
const {ok,matches,decision,qualified}=require("../docs/dames-picks/model-learning.js");
const now=Date.parse('2026-12-15T18:00:00Z');
const q={sport:"NBA",team:"SAS",pid:"111",player:"Player",game:"id",stat:"PTS",line:10,chosen:"A",side:1,
 context:{flags:[]},models:{A:12,B:13,C:14,D:15,E:13},capture:"2026-12-15T17:59:00Z",saved:"2026-12-15T18:00:00Z",
 start:"2026-12-15T22:00:00Z",reasons:[],calibrated:.6};
const r={team:q.team,playerId:q.pid,stat:q.stat,line:q.line,capturedAt:q.capture,game:{id:q.game,start:q.start,state:"pre"}};
test("reject old or mismatched row even if player name matches",()=>{
 assert.ok(matches(q,r,"NBA",now));
 for(const change of [{playerId:"222"},{line:11},{stat:"PRA"},{capturedAt:q.saved},{team:"CLE"},{game:{...r.game,state:"live"}}])
  assert.ok(!matches(q,{...r,...change},"NBA",now));
 assert.ok(!ok(q,Date.parse(q.start)));assert.ok(!ok({...q,models:{}},now));
});
test("never extrapolate an estimate or offer a stale recommendation",()=>{
 assert.match(decision(q,now),/More.*60% calibrated/);
 assert.match(decision(q,now+7200000),/Stale line/);
 assert.match(decision({...q,calibrated:null},now),/Calibration pending/);
 assert.match(decision({...q,reasons:["availability"]},now),/Availability hold/);
 assert.equal(decision({...q,line:null},now),"Projection only");
});
test("NBA learning honors original observation age and keeps shared research neutral",()=>{
 const r={...q,observed:new Date(now-30*60000).toISOString()};
 assert.equal(decision(r,now),"Stale line");
 assert.equal(decision({...q,research_only:true},now),"Research only · not certified");
 assert.equal(decision({...q,provider_start:q.start},now),"Research only · not certified");
 assert.equal(decision({...q,observed:q.saved},now),"Stale line");
});
test("NFL threshold and labels have to match even in quote-only markets",()=>{
 const nfl={...q,sport:"NFL",stat:"Longest Reception"};
 const row={...r,playerId:null,player:q.player,stat:nfl.stat};
 assert.ok(matches(nfl,row,"NFL",now));
 assert.ok(!matches(nfl,{...row,line:12},"NFL",now));
 assert.ok(!matches(nfl,{...row,stat:"Receiving Yards"},"NFL",now));
});

test("valid low confidence is a genuine abstention, not missing calibration",()=>{assert.equal(decision({...q,calibrated:.53},now),"PASS · insufficient edge");assert.equal(decision({...q,calibrated:null,reasons:["calibration pending"]},now),"Calibration pending");});

test("new non-PASS hold labels cannot qualify a pick",()=>{
 assert.equal(qualified(q,now),true);
 for(const change of [{research_only:true},{provider_start:q.start},{calibrated:null},{calibrated:.55},{side:0},{reasons:["availability"]},{reasons:["experimental market"]},{reasons:["calibration pending"]},{reasons:["model disagreement"]},{observed:new Date(now-3600000).toISOString()}])assert.equal(qualified({...q,...change},now),false,JSON.stringify(change));
 assert.equal(qualified(q,Date.parse(q.start)),false);
});
