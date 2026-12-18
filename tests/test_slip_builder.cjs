const {test}=require("node:test");
const assert=require("node:assert/strict");
const builder=require("../docs/dames-picks/slip-builder.js");
const math=require("../docs/dames-picks/slip-value.js");
const marketApi=require("../docs/dames-picks/market-intelligence.js");
const NOW=Date.parse("2026-12-18T01:00:00Z"), ISO=t=>new Date(t).toISOString();
const close=(a,b)=>assert.ok(Math.abs(a-b)<1e-10,`${a} != ${b}`);
const clone=x=>JSON.parse(JSON.stringify(x));
function record(i=0,change={}){
 return {game:{id:"g"+i,start:ISO(NOW+3600000),state:"pre"},player:"Player "+i,playerId:"p"+i,team:"T"+i,
  stat:"PTS",market:"Points",line:25.5,seen:NOW-600000,capturedAt:ISO(NOW-540000),forecastCapturedAt:ISO(NOW-540000),
  projection:30,estimate:.99,estimateNote:"Conditional display estimate",kind:"quote",sourceVerified:true,sourceCurrent:true,
  signal:{side:1},...change};
}
function model(r,league="NBA",change={}){
 const stat=r.target||r.stat;
 return {sport:league,game:r.game.id,start:r.game.start,pid:r.playerId,player:r.player,team:r.team,stat,label:r.stat,line:r.line,
  chosen:"A",models:{A:30,B:29,C:28,D:30,E:29},side:1,p:.56,push_probability:0,calibrated:null,cohort:`v1|${league} ${stat}|A`,
  probability_cohort:`v1|${league} ${stat}|A`,probability_side:1,probability_line:r.line,probability_model:"A",probability_revision:null,
  revision:"memory_1",observed:ISO(r.seen),capture:r.capturedAt,saved:ISO(NOW-300000),source:"prizepicks_partner",quote_id:"q"+r.playerId,
  bookmaker:"prizepicks",is_standard:true,period:"full_game",reasons:["calibration pending"],context:{flags:[]},...change};
}
function harness(records=[record(0),record(1)],options={}){
 const disk=new Map(), env={now:NOW,models:new Map(),slips:null,market:null,qualified:false,calibration:false,hold:null};
 const key=r=>[r.game.id,r.playerId,r.target||r.stat,r.line].join("|");
 records.forEach(r=>env.models.set(key(r),model(r,r.league||"NBA")));
 const storage={getItem:k=>disk.get(k)||null,setItem:(k,v)=>disk.set(k,v)};
 const settings={now:()=>env.now,storage,math,marketApi,resolve:r=>env.models.get(key(r)),qualified:()=>env.qualified,
  calibrationVerified:()=>env.calibration,availability:()=>env.hold,slipReport:()=>env.slips,marketReport:()=>env.market,...options};
 const store=builder.createStore(settings);
 const board=(rows=records,league="NBA",meta={})=>store.updateBoard(rows,league,{scopeId:league+"-2026-12-17",day:"2026-12-17",authoritative:true,generatedAt:ISO(env.now-60000),...meta});
 board();records.forEach(r=>store.add(r,r.league||"NBA"));
 return {store,env,records,disk,storage,settings,board,key};
}
function offered(h,change={}){
 const legs=h.store.snapshot().legs.map((leg,i)=>{
  const q=h.env.models.get(h.key(leg.record));
  return {sport:q.sport,game:q.game,start:q.start,pid:q.pid,player:q.player,team:q.team,stat:q.stat,line:q.line,side:leg.side,
   quote_id:q.quote_id,observed:q.observed,capture:q.capture,leg_id:"leg"+i,p:q.calibrated??q.p,push_probability:q.push_probability,
   probability_kind:q.calibrated!=null?"calibrated":"raw"};
 });
 const vector=[0,0,4.7],calc=math.evaluate(legs.map(l=>l.p),vector);
 const row={sport:"NBA",format:"2_power",payout_verified:true,calibration_verified:true,status:"qualified",research_only:false,
  independence_assumed:true,legs,payouts:{0:0,1:0,2:4.7},payout_vector:[0,0,999],...calc,
  stress:{kind:"sensitivity_scenario_not_confidence_interval",probability_drop:.02,expected_return:math.evaluate(legs.map(l=>l.p-.02),vector).expected_return},
  payout_quote:{id:"actual",source:"saved offered receipt",verified:true,offered:true,format:"2_power",observed_at:ISO(NOW-300000),
   leg_ids:legs.map(l=>l.leg_id).reverse(),payout_vector:vector},...change};
 return {schema:"DAMES_SLIP_VALUE_V1",generated:ISO(NOW-300000),coverage:{},comparisons:[row],pass_reasons:[],performance:{},recommendation:{NBA:row}};
}
function marketReport(h,validated=false){
 const q=h.env.models.get(h.key(h.records[0])),cohort=[q.sport,q.stat,q.cohort,q.revision,"-","raw"].join("|");
 q.market_reference={status:"matched",exact_line:true,probability:.5,books:[{bookmaker:"verified book",probability:.5,push_probability:0,
  observed_at:q.observed,captured_at:q.capture}]};
 const counts={samples:250,games:30,days:14};
 const plan={status:"frozen",selection_ready:true,prospectively_frozen:true,outcome_independent:true,selection_method:"chronological_whole_games",
  targets:counts,minimum_settled:{samples:200,games:30,days:14},progress:counts,selected_counts:counts,
  selected_case_ids:Array.from({length:250},(_,i)=>"case"+i),plan_digest:"frozen-plan",frozen_at:"2026-12-16T00:00:00Z",
  latest_selected_start:"2026-12-17T00:00:00Z",final_deadline:"2026-12-18T00:00:00Z",
  all_outcomes_verified:true,final_grace_complete:true,resolved_count:250,pending_count:0,excluded_count:0};
 const study={cohort,validated,metrics_descriptive_only:!validated,trained_at:"2026-12-15T00:00:00Z",blend_weight:.5,
  holdout_samples:250,holdout_games:30,holdout_days:14,sample_plan:plan,
  metrics:{model:{samples:250,brier:.25,log_loss:.7},market:{samples:250,brier:.24,log_loss:.69},blend:{samples:250,brier:.2,log_loss:.6,calibration_gap:0}},
  improvement_intervals:{model:[-.1,-.01],market:[-.1,-.01]}};
 const row={id:"case-current",sport:q.sport,pid:q.pid,player:q.player,game:q.game,stat:q.stat,line:q.line,side:q.side,start:q.start,observed:q.observed,
  model_probability:q.p,market_probability:.5,blend_probability:(q.p+.5)/2,reference_observed_at:q.observed,reference_books:["verified book"],
  probability_kind:"raw",cohort,blend_validated:validated,reason:"Exact comparison"};
 return {schema:marketApi.SCHEMA,generated:ISO(NOW-300000),source:{},sports:{NBA:{candidates:[row],experiment:{cohorts:[study]}}}};
}

test("exact unequal real probabilities use existing payout math; displayed estimates never enter EV",()=>{
 const h=harness(),a=h.store.analyze();
 close(a.expected_return,-.0592);close(a.all_hit_probability,.56*.56);close(a.expected_net,-.592);
 assert.equal(a.payout_verified,false);assert.equal(a.qualified,false);assert.equal(a.research_only,true);
 assert.equal(a.comparisons.length,2);assert.equal(a.legs[0].kind,"raw");
});
test("chosen opposite side subtracts explicit push mass instead of treating ties as losses",()=>{
 const h=harness();Object.assign(h.env.models.get(h.key(h.records[0])),{p:.6,push_probability:.1});
 h.env.models.get(h.key(h.records[1])).p=.61;
 h.store.setSide(h.store.snapshot().legs[0].key,-1);const a=h.store.analyze();
 close(a.legs[0].probability,.3);close(a.legs[0].push,.1);close(a.expected_return,.3*.61*3+.1*.61*1.5-1);
});
test("blank, missing push, nonfinite and mismatched probability provenance stay unavailable",()=>{
 for(const bad of[{push_probability:null},{push_probability:undefined},{p:null},{p:NaN},{p:Infinity},{p:".6"},
  {probability_side:-1},{probability_line:26.5},{probability_model:"B"},{probability_cohort:"other"},
  {cohort:"v1|NFL PTS|A",probability_cohort:"v1|NFL PTS|A"},{period:"first_half"},{is_standard:false}]){
  const h=harness();Object.assign(h.env.models.get(h.key(h.records[0])),bad);
  const a=h.store.analyze();assert.equal(a.legs[0].ok,false,JSON.stringify(bad));assert.equal(a.expected_return,null);
 }
 const h=harness();h.env.models.clear();assert.equal(h.store.analyze().all_hit_probability,null);
});
test("a calibrated number or frontend qualified label cannot fabricate calibration proof",()=>{
 const h=harness();h.env.qualified=true;for(const q of h.env.models.values())Object.assign(q,{calibrated:.9,reasons:[]});
 h.env.slips=offered(h);const a=h.store.analyze();
 assert.equal(a.legs[0].kind,"raw");close(a.legs[0].probability,.56);assert.equal(a.qualified,false);
});
test("a verified exact offered vector is authoritative and requires full backend qualification",()=>{
 const h=harness();h.env.qualified=true;h.env.calibration=true;
 for(const q of h.env.models.values())Object.assign(q,{calibrated:.65,reasons:[]});
 h.env.slips=offered(h);let a=h.store.analyze();
 assert.deepEqual(a.payout_vector,[0,0,4.7]);close(a.expected_return,.65*.65*4.7-1);assert.equal(a.qualified,true);
 h.env.slips.comparisons[0].calibration_verified=false;a=h.store.analyze();assert.equal(a.qualified,false);assert.equal(a.payout_verified,true);
});
test("expired, wrong-side, mismatched and contradictory offers cannot become verified payouts",()=>{
 for(const mutate of[
  r=>r.comparisons[0].payout_quote.observed_at=ISO(NOW-31*60000),
  r=>r.comparisons[0].payout_quote.leg_ids=["leg0","missing"],
  r=>r.comparisons[0].legs[0].side=-1,
  r=>r.comparisons[0].legs[0].capture=ISO(NOW-1000),
  r=>r.comparisons.push({...clone(r.comparisons[0]),payout_quote:{...clone(r.comparisons[0].payout_quote),payout_vector:[0,0,99]}})
 ]){const h=harness();h.env.slips=offered(h);mutate(h.env.slips);assert.equal(h.store.analyze().payout_verified,false);}
});
test("every same-time receipt must agree, including indexed tie payouts",()=>{
 for(const change of[{payout_vector:[0,0,99]},{reverted_payouts:{"2_power:tie@0":[0,1.1]}}]){
  const h=harness();h.env.slips=offered(h);const first=h.env.slips.comparisons[0];
  h.env.slips.comparisons.push(clone(first));
  h.env.slips.comparisons.push({...clone(first),payout_quote:{...clone(first.payout_quote),...change}});
  assert.equal(h.store.analyze().payout_verified,false,JSON.stringify(change));
 }
});
test("single tie exact settlement matches backend; multiple ties or missing adjusted reversion fail closed",()=>{
 const legs=[{probability:.6,push:.1},{probability:.61,push:0}];
 const result=builder.evaluateStates(legs,"2_power",[0,0,3],math);
 close(result.expected_return,.1895);close(result.profit_probability,.427);
 assert.equal(builder.evaluateStates(legs,"2_power",[0,0,4.7],math).ok,false);
 const adjusted=builder.evaluateStates(legs,"2_power",[0,0,4.7],math,{"2_power:tie@1":[0,2]});
 close(adjusted.expected_return,.6*.61*4.7+.1*.61*2-1);
 assert.equal(builder.evaluateStates([{probability:.6,push:.1},{probability:.61,push:.1}],"2_power",[0,0,3],math).ok,false);
 const three=builder.evaluateStates([{probability:.9,push:.1},{probability:1,push:0},{probability:1,push:0}],"3_flex",math.basePayouts(3,"flex"),math);
 close(three.expected_gross_return,3);
});
test("same game, canonical fixture or player suppresses joint probability and EV",()=>{
 for(const setup of[
  rows=>rows[1].game={...rows[0].game},
  rows=>rows[1].playerId=rows[0].playerId,
  null
 ]){const rows=[record(0),record(1)];if(setup)setup(rows);const h=harness(rows);
  if(!setup)for(const q of h.env.models.values())q.fixture="same-fixture";
  const a=h.store.analyze();assert.equal(a.status,"dependence");assert.equal(a.expected_return,null);assert.equal(a.all_hit_probability,null);
 }
});
test("draft rejects a repeated/opposing contract and a second line, but retains the original",()=>{
 const h=harness([record()]),r=h.records[0],key=h.store.snapshot().legs[0].key;
 assert.equal(h.store.add({...r,signal:{side:-1}},"NBA").ok,false);
 assert.equal(h.store.add({...r,line:26.5},"NBA").ok,false);
 assert.equal(h.store.contains({...r,line:26.5},"NBA"),false);
 h.store.setSide(key,-1);assert.equal(h.store.count(),1);assert.equal(h.store.contains(r,"NBA"),true);
 assert.equal(h.store.snapshot().legs[0].record.line,25.5);
});
test("restore removes duplicate family collisions, invalid picks and picks beyond six",()=>{
 const legs=Array.from({length:8},(_,i)=>({league:"NBA",side:1,record:record(i)}));
 legs.splice(1,0,{league:"NBA",side:-1,record:record(0,{line:26.5})});legs.push({league:"NBA",side:1,record:record(99,{playerId:null})});
 const out=builder.restore({schema:builder.SCHEMA,format:"flex",stake:10,legs});
 assert.equal(out.draft.legs.length,6);assert.equal(out.skipped,4);assert.equal(new Set(out.draft.legs.map(x=>x.key)).size,6);
});
test("format, side, amount and removals persist without changing saved quote evidence",()=>{
 const h=harness(),first=h.store.snapshot().legs[0];
 h.store.setSide(first.key,-1);h.store.setFormat("flex");h.store.setStake(10);
 const reloaded=builder.createStore(h.settings);assert.equal(reloaded.count(),2);
 assert.equal(reloaded.snapshot().format,"flex");assert.equal(reloaded.snapshot().stake,10);assert.equal(reloaded.snapshot().legs[0].side,-1);
 assert.deepEqual(reloaded.snapshot().legs[0].record,first.record);
 reloaded.remove(first.key);const again=builder.createStore(h.settings);assert.equal(again.count(),1);
 again.clear();assert.equal(builder.createStore(h.settings).count(),0);
});
test("storage failures keep an editable in-memory draft",()=>{
 const h=harness([record()],{storage:{getItem(){throw Error("denied")},setItem(){throw Error("quota")}}});
 assert.equal(h.store.count(),1);assert.match(h.store.storageMessage(),/this tab/);assert.equal(h.store.remove(h.store.snapshot().legs[0].key).ok,true);
});
test("canonical or actual provider identity is required; provider-only choices remain a reviewable draft",()=>{
 const h=harness([]),r=record(0,{playerId:null,providerPlayerId:"provider-17",sourceIdentity:"prizepicks"});
 assert.equal(h.store.add({...r,providerPlayerId:null},"NBA").ok,false);
 assert.equal(h.store.add(r,"NBA").ok,true);h.board([r]);h.env.models.set(h.key(r),model({...r,playerId:"known-canonical"}));
 const a=h.store.analyze();assert.equal(a.legs[0].ok,false);assert.equal(a.legs[0].probability,null);assert.equal(h.store.count(),1);
});
test("sport/day changes and non-authoritative filters never delete selected props",()=>{
 const h=harness(),before=h.store.snapshot();
 h.store.updateBoard([],"NFL",{scopeId:"NFL-next",day:"2026-12-18",authoritative:true,generatedAt:ISO(NOW)});
 h.store.updateBoard([],"NBA",{scopeId:"NBA-next",day:"2026-12-18",authoritative:true,generatedAt:ISO(NOW)});
 assert.deepEqual(h.store.snapshot(),before);close(h.store.analyze().expected_return,-.0592);
 h.board([],"NBA",{authoritative:false});assert.equal(h.store.analyze().expected_return,null);assert.equal(h.store.count(),2);
});
test("moved lines, removed partner offers, stale evidence and started games pause without rewriting",()=>{
 for(const change of[{line:26.5},{sourceCurrent:false,sourceAvailability:"saved_only"},{seen:NOW-31*60000},
  {capturedAt:ISO(NOW+1000)},{paused:"Availability hold"},{game:{id:"g0",start:ISO(NOW+3600000),state:"live"}}]){
  const h=harness(),original=clone(h.store.snapshot().legs[0].record);h.board([{...h.records[0],...change},h.records[1]]);
  const a=h.store.analyze();assert.equal(a.legs[0].ok,false,JSON.stringify(change));assert.equal(a.expected_return,null);
  assert.deepEqual(h.store.snapshot().legs[0].record,original);
 }
 const h=harness();h.env.now=NOW+3600000;assert.match(h.store.analyze().legs[0].reason,/started/);
 assert.equal(h.store.count(),2);assert.equal(h.store.add(record(2),"NBA").ok,false);
});
test("same-line fresh capture may refresh analysis but never the selected receipt",()=>{
 const h=harness(),selected=h.store.snapshot().legs[0].record;
 const current={...h.records[0],seen:NOW-60000,capturedAt:ISO(NOW-30000)};
 h.env.models.set(h.key(current),model(current,"NBA",{p:.62,saved:ISO(NOW)}));h.board([current,h.records[1]]);
 close(h.store.analyze().legs[0].probability,.62);assert.deepEqual(h.store.snapshot().legs[0].record,selected);
});
test("availability refresh and unavailable push mass block even positive current model estimates",()=>{
 const h=harness();h.env.hold="Availability hold: player is out.";assert.equal(h.store.analyze().expected_return,null);
 h.env.hold=null;h.env.models.get(h.key(h.records[0])).context.flags=["availability"];assert.equal(h.store.analyze().legs[0].ok,false);
});
test("exact market and research blend stay informational until all existing study gates pass",()=>{
 const h=harness();h.env.market=marketReport(h,false);let a=h.store.analyze();
 close(a.legs[0].probability,.56);close(a.legs[0].market.market_probability,.5);close(a.legs[0].market.blend_probability,.53);
 assert.equal(a.legs[0].market.used_for_probability,false);assert.equal(a.qualified,false);
 h.env.market=marketReport(h,true);a=h.store.analyze();close(a.legs[0].probability,.53);
 assert.equal(a.legs[0].kind,"validated_blend");assert.equal(a.legs[0].research_only,true);assert.equal(a.qualified,false);
});
test("market mismatch, incomplete sample and missing market push evidence cannot promote a blend",()=>{
 for(const mutate of[
  (r,h)=>r.sports.NBA.candidates[0].line=26.5,
  (r,h)=>r.sports.NBA.candidates[0].observed=ISO(NOW-500000),
  (r,h)=>r.sports.NBA.experiment.cohorts[0].sample_plan.pending_count=1,
  (r,h)=>r.sports.NBA.experiment.cohorts[0].metrics_descriptive_only=true,
  (r,h)=>h.env.models.get(h.key(h.records[0])).market_reference.books[0].bookmaker="another book",
  (r,h)=>h.env.models.get(h.key(h.records[0])).market_reference.books[0].push_probability=null
 ]){const h=harness();h.env.market=marketReport(h,true);mutate(h.env.market,h);
  close(h.store.analyze().legs[0].probability,.56);assert.equal(h.store.analyze().legs[0].market.used_for_probability,false);
 }
});
test("blank amount stays unavailable, zero is real zero, and nonfinite inputs are rejected",()=>{
 const h=harness();h.store.setStake(null);assert.equal(h.store.analyze().expected_net,null);
 h.store.setStake(0);assert.equal(h.store.analyze().expected_net,0);
 for(const value of[NaN,Infinity,-1,"10",{}])assert.equal(h.store.setStake(value).ok,false);
 assert.equal(h.store.setFormat("parlay").ok,false);
});
