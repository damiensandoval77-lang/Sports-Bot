const {test}=require("node:test");
const assert=require("node:assert/strict");
const {ok,matches,decision}=require("../docs/dames-picks/model-learning.js");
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
 assert.match(decision(q,now+7200000),/PASS.*old line/);
 assert.match(decision({...q,calibrated:null},now),/PASS.*pending/);
 assert.match(decision({...q,reasons:["availability"]},now),/PASS.*availability/);
 assert.equal(decision({...q,line:null},now),"Projection only");
});
test("NBA learning honors original observation age and keeps shared research neutral",()=>{
 const r={...q,observed:new Date(now-30*60000).toISOString()};
 assert.equal(decision(r,now),"PASS · old line");
 assert.equal(decision({...q,research_only:true},now),"PASS · research only");
 assert.equal(decision({...q,provider_start:q.start},now),"PASS · research only");
 assert.equal(decision({...q,observed:q.saved},now),"PASS · old line");
});
test("NFL threshold and labels have to match even in quote-only markets",()=>{
 const nfl={...q,sport:"NFL",stat:"Longest Reception"};
 const row={...r,playerId:null,player:q.player,stat:nfl.stat};
 assert.ok(matches(nfl,row,"NFL",now));
 assert.ok(!matches(nfl,{...row,line:12},"NFL",now));
 assert.ok(!matches(nfl,{...row,stat:"Receiving Yards"},"NFL",now));
});
