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

const modelSource=require("node:fs").readFileSync(require.resolve("../docs/dames-picks/model-learning.js"),"utf8");
const cohort="v1|NBA PTS|A";
const proof={active:true,validated:true,status:"passed",protocol:"frozen_prospective_calibration_v1",
 trial_id:"a".repeat(64),mapping_digest:"b".repeat(64)};
function modelReport(changes={}){
 return {schema:"DAMES_LEARNING_V1",generated:new Date(now).toISOString(),cards:[{...q,cohort}],
  markets:{},counts:{},issues:[],calibration:{[cohort]:{...proof}},
  prediction_validation:{schema:"DAMES_PREDICTION_VALIDATION_V1",generated:changes.generated||new Date(now).toISOString(),
   cohorts:{[cohort]:{...proof}}},...changes};
}
async function browserLearning(report){
 let clock=now,served=report;
 const timers=[],doc={hidden:false,querySelector:()=>null,addEventListener:()=>{},dispatchEvent:()=>true};
 const window={document:doc};
 class Clock extends Date{static now(){return clock;}}
 require("node:vm").runInNewContext(modelSource,{window,Date:Clock,queueMicrotask,
  CustomEvent:class{constructor(type,options){this.type=type;this.detail=options?.detail;}},
  AbortSignal:{timeout:()=>null},setInterval:fn=>timers.push(fn),
  fetch:async()=>({ok:true,json:async()=>structuredClone(served)})});
 const flush=()=>new Promise(resolve=>setImmediate(resolve));await flush();
 return {api:window.DS5Learning,setNow:value=>{clock=value;},
  replace:async(next,at)=>{served=next;clock=at;for(const fn of timers)fn();await flush();}};
}
test("calibration proof belongs to the exact row returned by the current resolver",async()=>{
 const browser=await browserLearning(modelReport()),accepted=browser.api.resolve(r,"NBA");
 assert.ok(accepted);assert.equal(browser.api.calibrationVerified(accepted),true);
 assert.equal(browser.api.calibrationVerified({...accepted}),false,"a matching clone is not an accepted report row");
 assert.equal(browser.api.calibrationVerified({...q,cohort}),false);
 assert.equal(browser.api.calibrationVerified(null),false);
 const later=now+5*60000;
 await browser.replace(modelReport({generated:new Date(later).toISOString()}),later);
 const replacement=browser.api.resolve(r,"NBA");
 assert.ok(replacement);assert.notEqual(replacement,accepted);
 assert.equal(browser.api.calibrationVerified(accepted),false,"an older report cannot certify a later selection");
 assert.equal(browser.api.calibrationVerified(replacement),true);
});
test("calibration proof requires the exact cohort's explicit boolean validation",async()=>{
 for(const calibration of [undefined,{},[],{[cohort]:null},{[cohort]:{validated:false}},
  {[cohort]:{validated:"true"}},{[cohort]:{validated:1}},{other:{validated:true}}]){
  const browser=await browserLearning(modelReport({calibration})),accepted=browser.api.resolve(r,"NBA");
  assert.ok(accepted);assert.equal(browser.api.calibrationVerified(accepted),false,JSON.stringify(calibration));
 }
 const browser=await browserLearning(modelReport({cards:[{...q}]}));
 assert.equal(browser.api.calibrationVerified(browser.api.resolve(r,"NBA")),false,"a number alone does not prove a cohort");
});
test("legacy, failed, retired and mismatched prospective evidence cannot certify a card",async()=>{
 const missing=[undefined,{}, {schema:"old",cohorts:{[cohort]:proof}},
  {schema:"DAMES_PREDICTION_VALIDATION_V1",generated:new Date(now+1).toISOString(),cohorts:{[cohort]:proof}},
  {schema:"DAMES_PREDICTION_VALIDATION_V1",generated:new Date(now-1).toISOString(),cohorts:{[cohort]:proof}},
  {schema:"DAMES_PREDICTION_VALIDATION_V1",cohorts:{other:proof}}];
 const changed=[{status:"failed"},{validated:false},{active:false},{protocol:"rolling"},
  {trial_id:"c".repeat(64)},{mapping_digest:"d".repeat(64)},{trial_id:""}]
  .map(change=>({schema:"DAMES_PREDICTION_VALIDATION_V1",generated:new Date(now).toISOString(),
   cohorts:{[cohort]:{...proof,...change}}}));
 for(const prediction_validation of [...missing,...changed]){
  const browser=await browserLearning(modelReport({prediction_validation})),accepted=browser.api.resolve(r,"NBA");
  assert.ok(accepted);assert.equal(browser.api.calibrationVerified(accepted),false);
  assert.equal(browser.api.qualified(accepted,now),false);
 }
 const browser=await browserLearning(modelReport({calibration:{[cohort]:{validated:true}}}));
 assert.equal(browser.api.calibrationVerified(browser.api.resolve(r,"NBA")),false);
});
test("calibration proof expires with the report or game and rejects future reports",async()=>{
 const browser=await browserLearning(modelReport()),accepted=browser.api.resolve(r,"NBA");
 browser.setNow(now+90*60000);
 assert.equal(browser.api.calibrationVerified(accepted),false,"report freshness expires at 90 minutes");
 const future=await browserLearning(modelReport({generated:new Date(now+1).toISOString()}));
 assert.equal(future.api.resolve(r,"NBA"),undefined);
 assert.equal(future.api.calibrationVerified({...q,cohort}),false);
 const start=new Date(now+10*60000).toISOString();
 const nearTip=await browserLearning(modelReport({cards:[{...q,cohort,start}]}));
 const nearRow=nearTip.api.resolve({...r,game:{...r.game,start}},"NBA");
 assert.equal(nearTip.api.calibrationVerified(nearRow),true);
 nearTip.setNow(Date.parse(start));
 assert.equal(nearTip.api.calibrationVerified(nearRow),false,"the report may be fresh after its game starts");
 const rejected=await browserLearning(modelReport({cards:[{...q,cohort,saved:new Date(now+1).toISOString()}]}));
 assert.equal(rejected.api.resolve(r,"NBA"),undefined);
 assert.equal(rejected.api.calibrationVerified({...q,cohort}),false);
});
test("browser decisions never advertise calibration without the report's cohort proof",async()=>{
 for(const calibration of [{},{[cohort]:{validated:false}},{other:{validated:true}}]){
  const browser=await browserLearning(modelReport({calibration})),accepted=browser.api.resolve(r,"NBA");
  assert.equal(browser.api.qualified(accepted,now),false);
  assert.equal(browser.api.decision(accepted,now),"Calibration pending");
 }
 const browser=await browserLearning(modelReport()),accepted=browser.api.resolve(r,"NBA");
 assert.equal(browser.api.qualified(accepted,now),true);
 assert.match(browser.api.decision(accepted,now),/60% calibrated/);
 assert.equal(browser.api.qualified({...accepted},now),false);
 assert.equal(browser.api.decision({...accepted},now),"Calibration pending");
});
test("a future report cannot poison the last accepted report or block a later valid update",async()=>{
 const browser=await browserLearning(modelReport()),accepted=browser.api.resolve(r,"NBA");
 await browser.replace(modelReport({generated:new Date(now+86400000).toISOString()}),now+5*60000);
 assert.equal(browser.api.resolve(r,"NBA"),accepted);
 assert.equal(browser.api.calibrationVerified(accepted),true);
 const later=now+10*60000;
 await browser.replace(modelReport({generated:new Date(later).toISOString(),calibration:{}}),later);
 const replacement=browser.api.resolve(r,"NBA");
 assert.ok(replacement);assert.notEqual(replacement,accepted);
 assert.equal(browser.api.calibrationVerified(accepted),false);
 assert.equal(browser.api.decision(replacement,later),"Calibration pending");
});

test("indexed lookup narrows large slates without changing exact identity or ambiguity",()=>{
 const {buildLearningIndex,indexedLearningCandidates}=require("../docs/dames-picks/model-learning.js");
 const cards=Array.from({length:921},(_,i)=>({...q,pid:String(1000+i),stat:i%2?"PTS":"AST"}));
 const exact={...q,label:"Points"};const duplicate={...exact,models:{...q.models,A:14}};
 cards.push(exact,duplicate,{...q,team:"CLE"},{...q,game:"other"},{...q,capture:q.saved});
 const index=buildLearningIndex(cards);
 const candidates=indexedLearningCandidates(index,r,"NBA");
 assert.ok(candidates.length<10);
 for(const row of [r,{...r,stat:"Points"},{...r,capturedAt:q.saved},{...r,playerId:"none"},{...r,game:{...r.game,state:"live"}}]){
  const full=cards.filter(x=>matches(x,row,"NBA",now));
  assert.deepEqual(indexedLearningCandidates(index,row,"NBA").filter(x=>matches(x,row,"NBA",now)),full);
 }
 assert.equal(candidates.filter(x=>matches(x,r,"NBA",now)).length,2,"duplicate candidates must remain ambiguous");
 const nfl={...q,sport:"NFL",stat:"Longest Reception"};
 const legacy={...r,playerId:null,player:q.player,stat:nfl.stat};
 assert.deepEqual(indexedLearningCandidates(buildLearningIndex([nfl]),legacy,"NFL"),[nfl]);
});
