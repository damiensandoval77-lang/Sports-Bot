const {test} = require("node:test");
const assert = require("node:assert/strict");
const api = require("../docs/dames-picks/slip-value.js");
const close = (a, b) => assert.ok(Math.abs(a - b) < 1e-10, `${a} != ${b}`);
const now = Date.parse("2026-12-18T01:00:00Z");
function comparison(change = {}) {
  const ps = [.60, .61], payouts = api.basePayouts(2, "power"), math = api.evaluate(ps, payouts);
  return {sport:"NBA", format:"2_power", status:"qualified", payout_verified:true, calibration_verified:true,
    independence_assumed:true, research_only:false, payouts:Object.fromEntries(payouts.map((n,i)=>[i,n])), ...math,
    payout_quote:{verified:true,offered:true,format:"2_power",id:"receipt",source:"observed_offer",payout_vector:payouts,leg_ids:["leg-0","leg-1"],observed_at:"2026-12-18T00:55:00Z"},
    stress:{kind:"sensitivity_scenario_not_confidence_interval",probability_drop:.02,expected_return:.0266},
    legs:ps.map((p,i)=>({leg_id:"leg-"+i,sport:"NBA",player:"Player "+i,pid:"p"+i,game:"g"+i,team:"T"+i,stat:"PTS",line:25.5,side:1,p,push_probability:0,
      observed:"2026-12-18T00:50:00Z",capture:"2026-12-18T00:51:00Z",start:"2026-12-18T02:00:00Z"})), ...change};
}
function report(change = {}) {
  return {schema:api.SCHEMA, generated:"2026-12-18T00:55:00Z", coverage:{NBA:{candidates:2,calibrated:2,eligible:2}},
    comparisons:[], pass_reasons:[], performance:{}, recommendation:{NBA:comparison()}, ...change};
}
test("base payouts and exact unequal-probability arithmetic", () => {
  close(api.evaluate([.56,.56], api.basePayouts(2,"power")).expected_return, -.0592);
  close(api.equalBreakEven(api.basePayouts(2,"power")), 1/Math.sqrt(3));
  const ps=[.58,.57,.56,.55,.57], payouts=api.basePayouts(5,"flex"), got=api.evaluate(ps,payouts);
  let expected=0; const brute=Array(6).fill(0);
  for(let mask=0;mask<32;mask++){let probability=1,hits=0;ps.forEach((p,i)=>{const hit=(mask>>i)&1;probability*=hit?p:1-p;hits+=hit;});brute[hits]+=probability;expected+=probability*payouts[hits];}
  close(got.expected_return,expected-1); got.distribution.forEach((p,i)=>close(p,brute[i]));
  const one=api.basePayouts(2,"power");one[2]=999;assert.equal(api.basePayouts(2,"power")[2],3);
});
test("half and partial returns remain losses rather than profit", () => {
  const result=api.evaluate([.5,.5],api.basePayouts(2,"flex"));
  close(result.any_return_probability,.75);close(result.profit_probability,.25);
  close(result.partial_return_probability,.5);close(result.loss_probability,.75);
  close(result.expected_return,-.25);
  const partial=api.evaluate([1,1,1,0,0],api.basePayouts(5,"flex"));
  close(partial.expected_return,-.6);close(partial.profit_probability,0);close(partial.any_return_probability,1);
});
test("blank, null, malformed and non-finite chances never become zero", () => {
  for(const input of ["", " ", null, undefined, NaN, Infinity, "56%", "56oops", "-1", "101", [], {}])assert.equal(api.parsePercent(input),null,String(input));
  close(api.parsePercent("56.5"),.565);close(api.parsePercent(0),0);close(api.parsePercent("100"),1);
  for(const p of [null,undefined,NaN,Infinity,".6",-1,2])assert.equal(api.evaluate([p,.6],[0,0,3]).ok,false);
  for(const pay of [null,undefined,NaN,Infinity,"3",-1])assert.equal(api.evaluate([.6,.6],[0,0,pay]).ok,false);
  assert.equal(api.evaluate([.6],[0,3]).ok,false);assert.equal(api.basePayouts(7,"power"),null);
});
test("fresh, supported recommendation requires explicit verified gates", () => {
  assert.ok(api.recommendation(report(),"NBA",now,"2026-12-17"));
  assert.equal(api.recommendation(report(),"NFL",now),null);
  for(const change of [{payout_verified:false},{calibration_verified:false},{independence_assumed:false},{research_only:true},{status:"research"},{expected_return:99},
    {payout_quote:null},{stress:{kind:"sensitivity_scenario_not_confidence_interval",probability_drop:.02,expected_return:-.01}}])
    assert.equal(api.recommendation(report({recommendation:{NBA:comparison(change)}}),"NBA",now),null,JSON.stringify(change));
  for(const change of [{schema:"UNSUPPORTED"},{generated:"bad"},{generated:"2026-12-18T01:05:00Z"},{generated:"2026-12-17T23:30:00Z"},{comparisons:null}])
    assert.equal(api.recommendation(report(change),"NBA",now),null,JSON.stringify(change));
  assert.equal(api.status(report({generated:"2026-12-17T23:30:00Z"}),"NBA",now).code,"stale");
});
test("started, missing, duplicate, wrong-day or malformed legs cannot appear", () => {
  for(const change of [{start:"2026-12-18T01:00:00Z"},{start:null},{p:null},{p:".6"},{line:null},{player:""},{pid:null},{game:null},
    {observed:"2026-12-18T00:30:00Z"},{capture:"2026-12-18T01:01:00Z"},{push_probability:null},{push_probability:.8}]) {
    const row=comparison();Object.assign(row.legs[0],change);
    assert.equal(api.recommendation(report({recommendation:{NBA:row}}),"NBA",now),null,JSON.stringify(change));
  }
  for(const field of ["game","pid"]){const row=comparison();row.legs[1][field]=row.legs[0][field];assert.equal(api.recommendation(report({recommendation:{NBA:row}}),"NBA",now),null);}
  assert.equal(api.recommendation(report(),"NBA",now,"2026-12-18"),null);
  assert.equal(api.recommendation(report(),"NBA",Date.parse("2026-12-18T02:00:00Z")),null);
});
test("a payout quote can expire before the report and valid tie-aware comparisons are not treated as binary",()=>{
  const row=comparison(); row.payout_quote.observed_at="2026-12-18T00:30:00Z";
  assert.equal(api.recommendation(report({recommendation:{NBA:row}}),"NBA",now),null);
  // With .1 tie mass on pick one, an additional .1*.61 outcome pays1.5x.
  const tied=comparison({assumes_no_dnp_or_reboot:true,expected_return:.1895,profit_probability:.427,any_return_probability:.427,loss_probability:.573});tied.legs[0].push_probability=.1;
  assert.equal(api.validComparison(tied,"NBA",now),true);
  tied.legs[0].push_probability=null;assert.equal(api.validComparison(tied,"NBA",now),false);
});
test("push comparisons cannot hide invented return or probability metrics",()=>{
  for(const change of [{expected_return:99},{profit_probability:.9},{loss_probability:.1}]){
    const tied=comparison({assumes_no_dnp_or_reboot:true,expected_return:.1895,profit_probability:.427,any_return_probability:.427,loss_probability:.573,...change});
    tied.legs[0].push_probability=.1;
    assert.equal(api.validComparison(tied,"NBA",now),false,JSON.stringify(change));
    assert.equal(api.recommendation(report({recommendation:{NBA:tied}}),"NBA",now),null);
  }
});
test("recommendation recalculates stress instead of trusting an unsupported positive number",()=>{
  const row=comparison(),ps=[.58,.58];row.legs.forEach((leg,i)=>leg.p=ps[i]);
  Object.assign(row,api.evaluate(ps,[0,0,3]));
  assert.ok(row.expected_return>0);assert.ok(api.evaluate(ps.map(p=>p-.02),[0,0,3]).expected_return<0);
  assert.equal(api.recommendation(report({recommendation:{NBA:row}}),"NBA",now),null);
});
test("canonical fixture aliases, one-team slips and timezone-free receipts fail closed",()=>{
  for(const mutate of [
    row=>row.legs.forEach(leg=>leg.fixture="same-fixture"),
    row=>row.legs[1].team=row.legs[0].team,
    row=>row.legs[0].observed="2026-12-18T00:50:00",
    row=>row.payout_quote.observed_at="2026-12-18T00:55:00",
    row=>row.payout_quote.leg_ids=[undefined,undefined]
  ]){
    const row=comparison();mutate(row);
    assert.equal(api.recommendation(report({recommendation:{NBA:row}}),"NBA",now),null);
  }
});
test("PASS is retained when recommendations are absent, regardless of positive research EV", () => {
  const row=comparison({status:"research",payout_verified:false});
  const r=report({recommendation:{NBA:null},comparisons:[row],pass_reasons:[{sport:"NBA",code:"calibration",message:"Calibration pending.",count:2}]});
  const state=api.status(r,"NBA",now);assert.equal(state.code,"pass");assert.match(state.reason,/Calibration pending/);assert.equal(state.chosen,undefined);
});
