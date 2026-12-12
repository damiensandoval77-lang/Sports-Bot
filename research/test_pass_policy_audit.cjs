const test=require("node:test"),assert=require("node:assert/strict"),fs=require("node:fs");
const {freeze,grade,loadPolicy,STANDARD,FINALS}=require("./pass_policy_audit.cjs");
const policy=loadPolicy(fs.readFileSync(require("node:path").join(__dirname,"../docs/dames-picks/dames_take.js"),"utf8"));
const now="2026-12-12T15:00:00Z",start="2026-12-12T21:00:00Z";
const q=(sport,player,projection)=>({sport,eventId:sport+"-1",providerEventId:sport+"-pp",quoteId:sport+"-q"+player,
 playerId:player,team:sport==="NBA"?"MIL":"MIN",stat:sport==="NBA"?"PTS":"TGT",start,
 captured:"2026-12-12T14:55:00Z",quoteObservedAt:"2026-12-12T14:51:00Z",originalVerified:true,eventMatched:true,
 source:"PrizePicks",marketTier:"standard",line:10,projection,direction:"MORE"});
const final=(r,actual,status="PLAYED")=>({...r,eventMapped:true,finalVerified:true,
 source:r.sport==="NBA"?"NBA_CDN_FINAL":"NFL_OFFICIAL_FINAL",sourceEventId:r.eventId+"-final",actual,status,voidVerified:status==="VOID"});
test("freeze requires verified current lines and preserves signed directions on both sides",()=>{
 const near=q("NBA","a",10.2),kept=q("NBA","b",12),old={...q("NFL","b",12),quoteObservedAt:"2026-12-12T12:00:00Z"};
 const snap=freeze({scope:STANDARD,rows:[near,kept,old,{...q("NFL","x",10.1),eventMatched:false}]},policy,now);
 assert.deepEqual(snap.rows.map(x=>x.policyDecision),["pass","lean"]);assert.equal(snap.excluded.unavailableOrStale,2);
 assert.equal(snap.rows[0].direction,"MORE");assert.equal(near.direction,"MORE");
});
test("one provider market with a tied conflicting latest quote fails closed",()=>{
 const p=q("NBA","x",10.1),snap=freeze({scope:STANDARD,rows:[p,{...p,quoteId:"different",line:10.5}]},policy,now);
 assert.equal(snap.excluded.conflictingLatest,1);assert.equal(snap.rows.length,0);
});
test("retain all original decisions; separate pushes, voids, awaiting finals and pass wins",()=>{
 const rows=[q("NBA","a",10.2),q("NBA","b",12),q("NBA","c",10.3),q("NFL","d",12),q("NFL","e",10.1)];
 const snap=freeze({scope:STANDARD,rows},policy,now);
 const result=grade(snap,{scope:FINALS,rows:[final(rows[0],11),final(rows[1],9),final(rows[2],10),final(rows[3],null,"VOID")]});
 assert.equal(result.groups.NBA.all.hitRate,.5);assert.equal(result.groups.NBA.passed.hitRate,1);
 assert.equal(result.groups.NBA.retained.hitRate,0);assert.equal(result.groups.NBA.all.pushes,1);
 assert.equal(result.groups.NFL.all.pending,1);assert.equal(result.groups.NFL.all.voids,1);
 assert.equal(result.groups.NFL.all.hitRate,null);
});
test("wrong final identity or conflicting exact source IDs remain pending",()=>{
 const row=q("NBA","a",10.2),snap=freeze({scope:STANDARD,rows:[row]},policy,now);
 const a=final(row,12),bad={...a,eventId:"NBA-2"};
 assert.equal(grade(snap,{scope:FINALS,rows:[bad]}).groups.NBA.all.pending,1);
 assert.equal(grade(snap,{scope:FINALS,rows:[a,{...a,sourceEventId:"wrong-second-id"}]}).groups.NBA.all.pending,1);
 assert.throws(()=>grade({...snap,frozenAt:start},{scope:FINALS,rows:[a]}));
});