const {test}=require("node:test");
const assert=require("node:assert/strict");
const {createModelArchiveLoader}=require("../docs/dames-picks/ds5-v1.js");

const original={status:"IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE",generated_at:"2026-12-17T20:00:00Z",
 predictions:[{player_id:"1629627",player:"Zion Williamson",stat:"AST",projection:4,
  line:null,direction:null,captured_at:"2026-12-17T19:58:00Z",start:"2026-12-18T01:00:00Z"}],
 prediction_versions:[{player_id:"1629627",stat:"AST",projection:3.8,captured_at:"2026-12-17T19:50:00Z"}]};

test("a failed first archive fetch recovers on recheck without changing source timestamps",async()=>{
 let calls=0,updates=0,clock=100000;
 const loader=createModelArchiveLoader({now:()=>clock,url:"https://fixture.invalid/archive.json",
  fetcher:async()=>{calls++;if(calls===1)throw TypeError("network failure");return {ok:true,json:async()=>structuredClone(original)};},
  onChange:()=>updates++});
 assert.equal(await loader.load(),null);assert.equal(loader.snapshot(),null);
 assert.equal(loader.diagnostics().status,"unavailable");assert.equal(loader.diagnostics().attempts,1);
 for(let i=0;i<10;i++)await loader.load();
 assert.equal(calls,1,"ordinary refresh cannot create an immediate failure loop");
 const recovered=await loader.recheck();
 assert.deepEqual(recovered,original);assert.deepEqual(loader.snapshot(),original);
 assert.equal(loader.diagnostics().status,"ready");assert.equal(loader.diagnostics().next_retry_at,null);
 clock+=120000;
 await loader.load();await loader.recheck();
 assert.equal(calls,2,"successful archives are not downloaded again by timer or recheck");
 assert.equal(updates,2);
});

test("timer recovery respects the cooldown and concurrent refreshes share one request",async()=>{
 let clock=0,calls=0,release;
 const loader=createModelArchiveLoader({now:()=>clock,url:"archive.json",fetcher:()=>{
  calls++;return calls===1?Promise.resolve({ok:false,status:503}):new Promise(resolve=>{release=resolve;});
 }});
 await loader.load();assert.equal(loader.diagnostics().error,"archive_http_503");
 clock=59999;await loader.load();assert.equal(calls,1);
 clock=60000;const first=loader.load(),second=loader.load(),manual=loader.recheck();
 assert.equal(first,second);assert.equal(first,manual);await Promise.resolve();
 assert.equal(calls,2);assert.equal(loader.diagnostics().status,"loading");
 release({ok:true,json:async()=>structuredClone(original)});
 await first;assert.deepEqual(loader.snapshot(),original);
});

test("invalid archives and timeouts remain unavailable until a later bounded attempt",async()=>{
 for(const failed of [()=>({ok:true,json:async()=>({status:"wrong",predictions:[]})}),
                     ()=>{const error=new Error("timeout");error.name="TimeoutError";throw error;}]){
  let calls=0,loader;
  loader=createModelArchiveLoader({url:"archive.json",now:()=>100,
   fetcher:async()=>{calls++;return failed();},
   onChange:()=>{loader.load();}});
  assert.equal(await loader.load(),null);
  assert.equal(calls,1,"the render after a failed load must not immediately retry");
  assert.equal(loader.diagnostics().status,"unavailable");
  assert.equal(loader.diagnostics().next_retry_at,60100);
 }
});
