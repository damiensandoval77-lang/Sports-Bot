/* Synthetic frozen-game evidence exercises the real backend and browser adapters. */
const {test}=require("node:test"),assert=require("node:assert/strict");
const fs=require("node:fs"),path=require("node:path"),vm=require("node:vm"),{execFileSync}=require("node:child_process");
const learning=require("../docs/dames-picks/model-learning.js");
const today=require("../docs/dames-picks/simple-today.js");
const builder=require("../docs/dames-picks/slip-builder.js"),math=require("../docs/dames-picks/slip-value.js");
const source=fs.readFileSync(require.resolve("../docs/dames-picks/model-learning.js"),"utf8");
const cases=JSON.parse(execFileSync("python",["tests/test_market_method_selection_consumers.py","--fixture"],
 {cwd:path.resolve(__dirname,".."),maxBuffer:16*1024*1024,encoding:"utf8"}));
const clone=x=>JSON.parse(JSON.stringify(x)),close=(a,b)=>assert.ok(Math.abs(a-b)<1e-10,`${a} != ${b}`);

async function browserLearning(value){
 let served=value.model_report,clock=Date.parse(value.now);
 const timers=[],document={hidden:false,querySelector:()=>null,addEventListener:()=>{},dispatchEvent:()=>true};
 const window={document};
 class Clock extends Date{static now(){return clock;}}
 vm.runInNewContext(source,{window,Date:Clock,queueMicrotask,
  CustomEvent:class{constructor(type,options){this.type=type;this.detail=options?.detail;}},
  AbortSignal:{timeout:()=>null},setInterval:fn=>timers.push(fn),fetch:async()=>({ok:true,json:async()=>clone(served)})});
 const flush=()=>new Promise(resolve=>setImmediate(resolve));await flush();
 return {api:window.DS5Learning,now:()=>clock,setNow:at=>{clock=at;},
  replace:async next=>{served=next.model_report;clock=Date.parse(next.now);for(const fn of timers)fn();await flush();}};
}
async function harness(value){
 const browser=await browserLearning(value);let current=value;
 const store=builder.createStore({now:browser.now,storage:null,math,
  resolve:(r,s)=>browser.api.resolve(r,s),qualified:(q,t)=>browser.api.qualified(q,t),
  calibrationVerified:q=>browser.api.calibrationVerified(q),effectiveProbability:(q,t)=>browser.api.effectiveProbability(q,t),
  methodReceiptEqual:learning.methodReceiptEqual,slipReport:()=>current.slip_report});
 store.updateBoard(value.records,"NBA",{authoritative:true,generatedAt:value.now});
 const shown=value.records.map(record=>{
  const q=browser.api.resolve(record,"NBA");assert.ok(q,"the original browser accepts this exact synthetic card");
  const view=today.marketPresentation(record,"NBA",q,browser.api,browser.now());
  const added=today.addToSlip(record,"NBA",store,()=>q,browser.now(),view);assert.equal(added.ok,true);
  return view;
 });
 return {browser,store,shown,replace:async next=>{current=next;await browser.replace(next);
  store.updateBoard(next.records,"NBA",{authoritative:true,generatedAt:next.now});}};
}

test("completed future evidence selects the market on Today and in exact Slip arithmetic",async()=>{
 const value=cases.passed,before=JSON.stringify(value.model_report.cards),h=await harness(value);
 for(const view of h.shown){close(view.estimate,.7);assert.equal(view.selection.source,"method_selection");assert.match(view.estimateLabel,/Validated market/);}
 const result=h.store.analyze();
 assert.equal(result.qualified,true);assert.equal(result.payout_verified,true);close(result.expected_return,.7*.7*3-1);
 for(const leg of result.legs){assert.equal(leg.kind,"method_selected");close(leg.probability,.7);assert.equal(leg.certified,true);}
 assert.equal(JSON.stringify(value.model_report.cards),before);
 h.store.setSide(h.store.snapshot().legs[0].key,-1);
 const opposite=h.store.analyze();close(opposite.legs[0].probability,.3);assert.equal(opposite.qualified,false);
});

test("missing training evidence revokes a saved selected method without changing the draft",async()=>{
 const h=await harness(cases.passed),saved=JSON.stringify(h.store.snapshot());
 await h.replace(cases.missing);
 const result=h.store.analyze();
 assert.equal(result.qualified,false);assert.equal(result.expected_return,null);
 assert.ok(result.legs.every(leg=>leg.ok===false&&/selected method's evidence/.test(leg.reason)));
 assert.equal(JSON.stringify(h.store.snapshot()),saved);
 const fresh=await harness(cases.missing);
 assert.ok(fresh.shown.every(view=>view.estimate===.8&&view.selection.source==="learning"));
 assert.ok(fresh.store.analyze().legs.every(leg=>leg.kind==="calibrated"));
});

test("pending, failed and revised method tests retain the calibrated incumbent",async()=>{
 for(const name of ["pending","failed","revised"]){
  const h=await harness(cases[name]);assert.ok(h.shown.every(view=>view.estimate===.8&&view.selection.source==="learning"),name);
  assert.ok(h.store.analyze().legs.every(leg=>leg.kind==="calibrated"&&leg.probability===.8),name);
 }
 const research=await harness(cases.research);
 assert.equal(research.store.analyze().qualified,false);
 assert.ok(research.store.analyze().legs.every(leg=>leg.kind!=="method_selected"));
});

test("selected market push mass and opposite-side probability agree across backend and browser",async()=>{
 const h=await harness(cases.integer),result=h.store.analyze(),leg=result.legs.find(x=>x.contract.line===20);
 assert.equal(leg.kind,"method_selected");close(leg.probability,.665);close(leg.push,.05);
 close(leg.q.push_probability,.1);close(leg.q.calibrated,.8);
 h.store.setSide(leg.key,-1);const other=h.store.analyze().legs.find(x=>x.key===leg.key);
 close(other.probability,.285);close(other.push,.05);assert.equal(other.certified,false);
});

test("probability, source, version, calibration and future-sample substitutions cannot authorize a browser choice",()=>{
 const original=cases.passed.model_report,now=Date.parse(cases.passed.now);
 assert.equal(learning.selectionDecision(original.cards[0],original,now)?.selected_method,"market");
 const changes=[
  (r,q,d)=>{q.p=.99;},(r,q,d)=>{q.calibrated=.99;},(r,q,d)=>{q.revision="unseen";},
  (r,q,d)=>{q.scoring_rules="different";},(r,q,d)=>{q.research_only=true;},
  (r,q,d)=>{q.reasons=["availability"];},(r,q,d)=>{q.context.flags=["availability"];},
  (r,q,d)=>{q.probability_cohort="wrong";},(r,q,d)=>{d.contract.line+=1;},
  (r,q,d)=>{d.selected_probability=.99;},(r,q,d)=>{d.selected_push_probability=.04;},
  (r,q,d)=>{d.reference_observed_at=new Date(now+1).toISOString();},(r,q,d)=>{d.reference_quote_ids=[];},
  (r,q,d)=>{r.prediction_validation.cohorts[q.cohort].training_evidence.verified=false;},
  (r,q,d)=>{r.prediction_validation.generated=new Date(now-1).toISOString();},
  (r,q,d)=>{r.method_selection.cohorts[d.cohort].status="failed";},
  (r,q,d)=>{r.method_selection.cohorts[d.cohort].support.games=29;},
  (r,q,d)=>{r.method_selection.cohorts[d.cohort].research_only=true;},
  (r,q,d)=>{r.method_selection.cohorts[d.cohort].difference_upper_bounds.model=.01;},
  (r,q,d)=>{r.method_selection.cohorts[d.cohort].assessment_digest="c".repeat(64);},
  (r,q,d)=>{r.method_selection.enabled=false;},
  (r,q,d)=>{delete r.method_selection.enabled;},
  (r,q,d)=>{r.method_selection.enabled="true";},
  (r,q,d)=>{r.method_selection.generated=new Date(now+1).toISOString();}
 ];
 for(const [i,change] of changes.entries()){
  const r=clone(original),q=r.cards[0],d=Object.values(r.method_selection.decisions).find(d=>d.contract.pid===q.pid);
  change(r,q,d);assert.equal(learning.selectionDecision(q,r,now),null,"mutation "+i);
 }
 assert.equal(learning.selectionDecision(original.cards[0],original,now+30*60000),null,"original model observation expires");
 assert.equal(learning.selectionDecision({...original.cards[0]},original,now),null,"a clone is not a current accepted card");
});

test("standalone Slip recommendation needs current method authority even when an older payout report remains fresh",async()=>{
 const h=await harness(cases.passed),report=cases.passed.slip_report;
 assert.equal(math.recommendation(report,"NBA",h.browser.now()),null,"no live method verifier");
 assert.equal(math.recommendation(report,"NBA",h.browser.now(),undefined,(leg,t)=>h.browser.api.methodForLeg(leg,t)),report.recommendation.NBA);
 await h.replace(cases.missing);
 assert.equal(math.recommendation(report,"NBA",h.browser.now(),undefined,(leg,t)=>h.browser.api.methodForLeg(leg,t)),null);
});
