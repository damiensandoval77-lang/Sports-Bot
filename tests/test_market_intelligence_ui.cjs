const {test} = require("node:test");
const assert = require("node:assert/strict");
const api = require("../docs/dames-picks/market-intelligence.js");
const now = Date.parse("2026-12-18T01:00:00Z");

function candidate(change = {}) {
  return {id:"candidate-1",sport:"NBA",game:"game-1",fixture:"game-1",pid:"player-1",player:"Player A",stat:"PTS",line:25.5,side:1,
    observed:"2026-12-18T00:50:00Z",start:"2026-12-18T02:00:00Z",reference_observed_at:"2026-12-18T00:52:00Z",
    model_probability:.6,market_probability:.54,blend_probability:.57,disagreement:.06,robust_probability_floor:.51,
    reference_books:["Book A","Book B"],method_spread:.007,reason:"Unvalidated research estimate.",...change};
}
function experiment(change = {}) {
  return {status:"prospective_research",validated:false,train_samples:100,train_games:50,holdout_samples:20,holdout_games:10,
    blend_weight:.5,reason:"Prospective evidence is still accumulating.",metrics:{model:{brier:.24,log_loss:.67},market:{brier:.23,log_loss:.66},blend:{brier:.22,log_loss:.65}},...change};
}
function position(change = {}) {
  return {id:"paper-1",format:"2_power",units:.25,conservative_expected_return:.04,payout_verified:true,validation_verified:true,
    quote_observed_at:"2026-12-18T00:55:00Z",candidate_ids:["candidate-1","candidate-2"],
    starts:["2026-12-18T02:00:00Z","2026-12-18T03:00:00Z"],...change};
}
function portfolio(change = {}) {
  return {status:"paper_allocation",paper_only:true,execution_enabled:false,budget_units:1,allocated_units:.25,unallocated_units:.75,
    positions:[position()],frozen_at:"2026-12-18T00:56:00Z",reason:"Paper research only.",...change};
}
function report(change = {}) {
  const sport={coverage:{candidate_count:1,reference_matched:1,reference_unavailable:0,paired_settled:20,games:10,closing_available:0},
    candidates:[candidate()],experiment:experiment(),portfolio:portfolio(),closing:{status:"pending",samples:0,games:0,mean_probability_shift:null,
      mean_closing_reference_ev:null,comparable_contracts_only:true,reason:"No closing quotes yet."},diagnostics:{}};
  return {schema:api.SCHEMA,generated:"2026-12-18T00:56:00Z",source:{status:"available",generated:"2026-12-18T00:54:00Z",quote_count:2},sports:{NBA:sport,NFL:{...sport,candidates:[]}},...change};
}
test("current exact-line comparisons preserve separate model, market and research blend probabilities",()=>{
  const v=api.view(report(),"NBA",now,"2026-12-17");assert.equal(v.status,"ready");assert.equal(v.matched.length,1);
  assert.equal(v.matched[0].model_probability,.6);assert.equal(v.matched[0].market_probability,.54);assert.equal(v.matched[0].blend_probability,.57);
  assert.ok(Math.abs(v.matched[0].disagreement-.06)<1e-12);assert.equal(v.matched[0].status,"research_comparison");
  assert.equal(v.experiment.validated,false);assert.equal(api.view(report(),"NFL",now).matched.length,0);
});
test("stale, future, wrong-schema and missing-sport reports never show current candidates or allocations",()=>{
  for(const change of [{schema:"wrong"},{generated:"bad"},{generated:"2026-12-18T01:01:00Z"},{sports:{}}])
    assert.equal(api.view(report(change),"NBA",now).status,"unavailable");
  const stale=api.view(report({generated:"2026-12-17T23:30:00Z"}),"NBA",now);
  assert.equal(stale.status,"stale");assert.deepEqual(stale.matched,[]);assert.equal(stale.portfolio,null);
  assert.ok(stale.experiment); // Past descriptive results remain explicitly historical.
  assert.equal(api.view(report(),"MLB",now).status,"unavailable");
});
test("game start, original quote age, day and strict identity types govern current rows",()=>{
  for(const change of [{start:"2026-12-18T01:00:00Z"},{observed:"2026-12-18T00:30:00Z"},{observed:"2026-12-18T01:01:00Z"},
    {observed:"2026-12-18T00:50:00"},{pid:null},{model_probability:null},{model_probability:".6"},{model_probability:NaN},
    {model_probability:Infinity},{line:null},{side:true},{side:"1"},{sport:"NFL"}])
    assert.equal(api.candidateView(candidate(change),"NBA",now),null,JSON.stringify(change));
  assert.equal(api.candidateView(candidate(),"NBA",now,"2026-12-18"),null);
  assert.ok(api.candidateView(candidate({sport:"NFL",observed:"2026-12-17T14:00:00Z",reference_observed_at:"2026-12-17T14:01:00Z"}),"NFL",now));
  assert.equal(api.candidateView(candidate({sport:"NFL",observed:"2026-12-17T13:00:00Z"}),"NFL",now),null);
});
test("missing, stale, misaligned or malformed market evidence does not become a zero or a valid blend",()=>{
  for(const change of [{market_probability:null},{market_probability:".54"},{market_probability:NaN},{market_probability:Infinity},
    {reference_books:[]},{reference_books:null},{reference_books:true},{reference_observed_at:"2026-12-18T01:01:00Z"},
    {reference_observed_at:"2026-12-18T00:30:00Z"},{reference_observed_at:"2026-12-18T00:34:00Z"}]){
    const v=api.candidateView(candidate(change),"NBA",now);assert.ok(v);assert.equal(v.market_probability,null);assert.equal(v.blend_probability,null);
    assert.equal(v.disagreement,null);assert.equal(v.robust_probability_floor,null);assert.equal(v.status,"reference_unavailable");
  }
  assert.equal(api.bookCount(["Book A","book a",{bookmaker:"Book B"}]),2);
  assert.equal(api.bookCount(["Book A",{}]),null);
  assert.equal(api.candidateView(candidate({market_probability:0}),"NBA",now).market_probability,0);
});
test("zero prospective sample never renders scores even if a payload supplies apparent perfect metrics",()=>{
  const x=api.experimentView(experiment({holdout_samples:0,holdout_games:0,metrics:{model:{brier:0,log_loss:0},market:{brier:0,log_loss:0},blend:{brier:0,log_loss:0}}}));
  assert.deepEqual(x.metrics,{model:null,market:null,blend:null});assert.equal(x.validated,false);
  assert.equal(api.experimentView(experiment({holdout_samples:null})),null);
  assert.equal(api.experimentView(experiment({holdout_games:21})),null);
  const bad=api.experimentView(experiment({metrics:{model:{brier:NaN,log_loss:0},market:{brier:2,log_loss:1},blend:{brier:.2,log_loss:-1}}}));
  assert.deepEqual(bad.metrics,{model:null,market:null,blend:null});
  assert.equal(api.experimentView(experiment({blend_weight:null})).blend_weight,null);
  assert.equal(api.experimentView(experiment({blend_weight:0})).blend_weight,0);
});
test("closing value requires comparable original contracts and nonzero observed samples",()=>{
  const closing={status:"available",samples:10,games:6,mean_probability_shift:.03,mean_closing_reference_ev:.08,comparable_contracts_only:true};
  assert.equal(api.closingView(closing).mean_probability_shift,.03);
  assert.equal(api.closingView({...closing,comparable_contracts_only:false}).mean_probability_shift,null);
  assert.equal(api.closingView({...closing,samples:0,games:0}).mean_closing_reference_ev,null);
  assert.equal(api.closingView({...closing,samples:0,games:6}),null);
  assert.equal(api.closingView({...closing,mean_probability_shift:NaN}).mean_probability_shift,null);
});
test("paper allocation requires explicit non-execution, fresh receipts and positive conservative evidence",()=>{
  const v=api.portfolioView(portfolio(),now);assert.equal(v.positions.length,1);assert.equal(v.allocated_units,.25);
  for(const change of [{paper_only:false},{execution_enabled:true},{execution_enabled:null},{budget_units:null},{allocated_units:NaN},{unallocated_units:.9}])
    assert.equal(api.portfolioView(portfolio(change),now),null,JSON.stringify(change));
  for(const change of [{payout_verified:false},{validation_verified:false},{conservative_expected_return:0},{conservative_expected_return:NaN},
    {quote_observed_at:"2026-12-18T00:20:00Z"},{starts:["2026-12-18T00:56:00Z","2026-12-18T03:00:00Z"]},
    {candidate_ids:["same","same"]},{units:.5}]){
    const held=api.portfolioView(portfolio({positions:[position(change)]}),now);assert.equal(held.status,"withheld");assert.equal(held.allocated_units,.25);assert.deepEqual(held.positions,[]);
  }
});
test("started games and expired receipts never replenish a frozen shared paper budget",()=>{
  const saved=portfolio({allocated_elsewhere_units:.25,shared_allocated_units:.5,unallocated_units:.5});
  for(const later of [Date.parse("2026-12-18T01:25:00Z"),Date.parse("2026-12-18T02:00:00Z"),Date.parse("2026-12-18T06:00:00Z")]){
    const historical=api.portfolioView(saved,later);
    assert.equal(historical.status,"historical");assert.deepEqual(historical.positions,[]);
    assert.equal(historical.allocated_units,.25);assert.equal(historical.allocated_elsewhere_units,.25);assert.equal(historical.unallocated_units,.5);
    assert.equal(historical.frozen_at,saved.frozen_at);assert.match(historical.reason,/remains assigned/);
  }
  const startedNow=api.portfolioView(portfolio({positions:[position({starts:["2026-12-18T01:00:00Z","2026-12-18T03:00:00Z"]})]}),now);
  assert.equal(startedNow.status,"historical");assert.equal(startedNow.unallocated_units,.75);
  const invalidFreeze=api.portfolioView(portfolio({frozen_at:"2026-12-18T01:01:00Z"}),now);
  assert.equal(invalidFreeze.status,"withheld");assert.equal(invalidFreeze.allocated_units,.25);assert.deepEqual(invalidFreeze.positions,[]);
});
test("shared paper performance requires settled evidence and does not become per-sport accuracy",()=>{
  const totals={settled_positions:3,fixed_net_units:-.125,growth_net_units:.2,comparable_total_exposure:true,is_bankroll_forecast:false};
  assert.deepEqual(api.performanceView(totals),{settled_positions:3,fixed_net_units:-.125,growth_net_units:.2});
  assert.deepEqual(api.performanceView({...totals,settled_positions:0}),{settled_positions:0,fixed_net_units:null,growth_net_units:null});
  for(const change of [{settled_positions:null},{settled_positions:true},{fixed_net_units:NaN},{growth_net_units:".2"},{comparable_total_exposure:false},{is_bankroll_forecast:true}])
    assert.equal(api.performanceView({...totals,...change}),null);
  const historical=api.portfolioView(portfolio({performance:totals}),Date.parse("2026-12-18T02:00:00Z"));
  assert.equal(historical.status,"historical");assert.equal(historical.performance.settled_positions,3);
});
test("published zero allocation is valid paper abstention and does not imply missing performance",()=>{
  const no=api.portfolioView(portfolio({status:"pass",allocated_units:0,unallocated_units:1,positions:[],reason:"No verified payout quote."}),now);
  assert.equal(no.status,"pass");assert.equal(no.allocated_units,0);assert.equal(no.unallocated_units,1);assert.equal(no.positions.length,0);
});
test("the daily paper budget is shared across sports and cannot be allocated twice",()=>{
  const shared=api.portfolioView(portfolio({allocated_elsewhere_units:.25,shared_allocated_units:.5,unallocated_units:.5}),now);
  assert.equal(shared.allocated_units,.25);assert.equal(shared.allocated_elsewhere_units,.25);assert.equal(shared.unallocated_units,.5);
  assert.equal(api.portfolioView(portfolio({allocated_elsewhere_units:.25,shared_allocated_units:.9,unallocated_units:.5}),now),null);
  assert.equal(api.portfolioView(portfolio({allocated_elsewhere_units:.25}),now),null);
});
test("source limits are explicit and raw/calibrated versions do not duplicate a displayed contract",()=>{
  assert.match(api.sourceView({collection:{NFL:{status:"not_connected"}}},"NFL").message,/not connected/);
  assert.match(api.sourceView({collection:{NFL:{status:"collected",pilot_market:"REC_YDS"}}},"NFL").message,/limited receiving-yards pilot/);
  assert.match(api.sourceView({collection:{NFL:{status:"unavailable_inputs",pilot_market:"REC_YDS"}}},"NFL").message,/inputs are unavailable/);
  assert.match(api.sourceView({collection:{NBA:{status:"collected",pilot_market:"PTS"}}},"NBA").message,/limited points pilot/);
  const data=report();data.sports.NBA.candidates.push(candidate({id:"calibrated-version",probability_kind:"calibrated",qualified:true,model_probability:.58}));
  const current=api.view(data,"NBA",now);assert.equal(current.matched.length,1);assert.equal(current.matched[0].id,"calibrated-version");
  data.sports.NBA.candidates[1].qualified=false;
  assert.equal(api.view(data,"NBA",now).matched[0].id,"candidate-1");
});
function quality(change={}){
  const scored={samples:2,games:2,brier:.305,log_loss:.8047189562};
  return {method_samples:2,methods_same_case_pool:true,automatic_method_or_book_selection:false,
    methods:{proportional:scored,power:{...scored,brier:.3125},shin:{...scored,brier:.31}},
    books:{"Book A":scored,"Book B":{...scored,samples:8,games:3}},...change};
}
test("method scores require identical nonzero cases while book coverage stays separate",()=>{
  const good=api.referenceQualityView(quality());assert.equal(good.method_samples,2);
  assert.deepEqual(good.methods.map(row=>row.name),["proportional","power","shin"]);
  assert.deepEqual(good.books.map(row=>row.samples),[2,8]);
  for(const change of [{method_samples:0},{methods:{...quality().methods,power:{...quality().methods.power,samples:3}}},
    {methods:{...quality().methods,shin:{...quality().methods.shin,brier:null}}},{methods:{}}]){
    const no=api.referenceQualityView(quality(change));assert.deepEqual(no.methods,[]);assert.equal(no.method_samples,null);
  }
  for(const change of [{methods_same_case_pool:false},{automatic_method_or_book_selection:true},{method_samples:"2"}])
    assert.equal(api.referenceQualityView(quality(change)),null);
});
function samplePlan(change={}){
  return {selection_ready:true,status:"frozen",selection_method:"chronological_whole_games",outcome_independent:true,prospectively_frozen:true,plan_digest:"fixed-plan-digest",
    targets:{samples:250,games:30,days:14},minimum_settled:{samples:200,games:30,days:14},progress:{samples:270,games:32,days:15},
    selected_counts:{samples:250,games:30,days:14},selected_case_ids:Array.from({length:250},(_,i)=>"case-"+i),
    frozen_at:"2026-12-17T00:55:00Z",latest_selected_start:"2026-12-17T01:00:00Z",final_deadline:"2026-12-18T01:00:00Z",
    final_grace_complete:true,all_outcomes_verified:true,resolved_count:250,pending_count:0,excluded_count:0,...change};
}
function completedCohort(change={}){
  return {cohort:"NBA|PTS|raw",trained_at:"2026-11-20T01:00:00Z",holdout_samples:250,holdout_games:30,holdout_days:14,
    sample_plan:samplePlan(),validated:true,metrics_descriptive_only:false,...change};
}
test("a fixed future sample cannot validate before its deadline or complete verified outcomes",()=>{
  const frozen=experiment({validated:true,holdout_samples:250,holdout_games:30,metrics_descriptive_only:false,cohorts:[completedCohort()]});
  assert.equal(api.experimentView(frozen,now-1).validated,false);
  const finished=api.experimentView(frozen,now);assert.equal(finished.validated,true);assert.equal(finished.evaluation.complete,true);
  assert.equal(finished.metrics_descriptive_only,false);assert.equal(finished.evaluation.plans[0].selected_counts.samples,250);
  for(const change of [{all_outcomes_verified:false},{final_grace_complete:false},{resolved_count:249,pending_count:1},
    {prospectively_frozen:false},{outcome_independent:false},{selection_method:"best_outcomes"},{frozen_at:"2026-12-17T01:00:00Z"},
    {final_deadline:"2026-12-18T00:59:59Z"},{selected_case_ids:Array(250).fill("duplicate")},{plan_digest:null}]){
    const data={...frozen,cohorts:[completedCohort({sample_plan:samplePlan(change)})]};
    assert.equal(api.experimentView(data,now).validated,false,JSON.stringify(change));
  }
  for(const change of [{holdout_samples:199},{holdout_games:29},{holdout_days:13},{metrics_descriptive_only:true},{validated:false}])
    assert.equal(api.experimentView({...frozen,cohorts:[completedCohort(change)]},now).validated,false);
  const legacy={cohort:"NBA|PTS|raw",trained_at:"2026-11-20T01:00:00Z",evaluation_end:"2026-12-16T01:00:00Z",horizon_complete:true,validated:true};
  assert.equal(api.experimentView({...frozen,cohorts:[legacy]},now).validated,false);
  assert.equal(api.experimentView({...frozen,cohorts:[]},now).validated,false);
});
test("collecting and missed selection plans show metadata progress without inventing a fixed sample",()=>{
  const gathering=samplePlan({selection_ready:false,status:"collecting_prospective_sample",prospectively_frozen:false,plan_digest:null,
    progress:{samples:249,games:29,days:13},selected_counts:{samples:0,games:0,days:0},selected_case_ids:[],frozen_at:null,latest_selected_start:null,
    final_deadline:null,final_grace_complete:false,all_outcomes_verified:false,resolved_count:0,pending_count:0,excluded_count:0});
  const view=api.samplePlanView(gathering,now);assert.equal(view.complete,false);assert.equal(view.selection_ready,false);
  assert.deepEqual(view.progress,{samples:249,games:29,days:13});assert.equal(view.final_deadline,null);
  const ongoing=api.experimentView(experiment({validated:true,cohorts:[completedCohort({sample_plan:gathering})]}),now);
  assert.equal(ongoing.validated,false);assert.equal(ongoing.metrics_descriptive_only,true);assert.equal(ongoing.evaluation.collecting,1);
  const training=api.experimentView(experiment({cohorts:[completedCohort({trained_at:null,sample_plan:{...gathering,status:"awaiting_training",progress:{samples:0,games:0,days:0}}})]}),now);
  assert.equal(training.validated,false);assert.equal(training.evaluation.training,1);assert.equal(training.evaluation.collecting,0);
  const missed=api.samplePlanView({...gathering,status:"selection_window_missed",progress:{samples:400,games:40,days:20}},now+7*86400000);
  assert.equal(missed.status,"selection_window_missed");assert.equal(missed.complete,false);assert.equal(missed.selection_ready,false);
  for(const change of [{targets:{samples:249,games:30,days:14}},{progress:{samples:null,games:0,days:0}},{progress:{samples:true,games:0,days:0}},
    {selected_case_ids:["unfrozen-case"]},{plan_digest:"premature-digest"},{resolved_count:1}])
    assert.equal(api.samplePlanView({...gathering,...change},now),null);
});
test("whole-game overshoot stays in the fixed sample and every selected outcome is required",()=>{
  const plan=samplePlan({progress:{samples:262,games:31,days:14},selected_counts:{samples:262,games:31,days:14},
    selected_case_ids:Array.from({length:262},(_,i)=>"full-game-case-"+i),resolved_count:262,excluded_count:62});
  const view=api.samplePlanView(plan,now);assert.equal(view.selected_counts.samples,262);assert.equal(view.complete,true);
  const cohort=completedCohort({sample_plan:plan,holdout_samples:200,holdout_games:30,holdout_days:14});
  assert.equal(api.experimentView(experiment({validated:true,holdout_samples:200,holdout_games:30,metrics_descriptive_only:false,cohorts:[cohort]}),now).validated,true);
  const unresolved=samplePlan({...plan,resolved_count:261,pending_count:1});
  assert.equal(api.samplePlanView(unresolved,now).complete,false);
});
function structuralRow(change={}){
  return {sport:"NBA",player:"Player A",pid:"player-1",game:"game-1",stat:"PTS",line:25.5,start:"2026-12-18T02:00:00Z",
    scope:"sportsbook_prices_not_prizepicks_payouts",recommendation:false,
    sources:[{bookmaker:"Book A",side:"More",decimal_odds:2.2,observed_at:"2026-12-18T00:50:00Z",captured_at:"2026-12-18T00:51:00Z"},
      {bookmaker:"Book B",side:"Less",decimal_odds:1.90909,observed_at:"2026-12-18T00:50:00Z",captured_at:"2026-12-18T00:51:00Z"}],
    expected_net_return:.02,push_settlement_unresolved:false,...change};
}
function structures(change={}){
  const arb=structuralRow(),gap=structuralRow({target:arb.sources[0],benchmark_probability:.5,reference_book_count:1,reference_books:["Book B"],
    benchmark_method:"proportional_leave_one_book_out",fair_probability_is_known:false,expected_net_return:.1});
  const middle=structuralRow({line:48.5,upper_line:51.5,range_inclusive:[49,51],middle_probability:null,expected_net_return:null,break_even_middle_probability_range:[1/41,1/41]});
  return {counts:{arbitrage_price_sets:1,positive_arbitrage_arithmetic:1,leave_one_book_out_cases:1,positive_quote_gaps:1,middle_price_ranges:1},
    arbitrage:[arb],quote_gaps:[gap],middles:[middle],unavailable_reasons:{},...change};
}
const structuralSummary={schema:"DAMES_MARKET_STRUCTURES_V1",status:"research_available"};
test("structure examples are bounded research and a point forecast cannot supply middle probability",()=>{
  const result=api.structuresView(structures(),structuralSummary,"NBA",now);
  assert.equal(result.examples.length,3);assert.deepEqual(result.examples.map(row=>row.kind),["arbitrage","gap","middle"]);
  const middle=result.examples[2];assert.deepEqual(middle.range,[49,51]);assert.equal(middle.middle_probability,null);assert.equal(middle.expected_net_return,null);
  assert.equal(middle.break_even[0],1/41);
  const unknown=api.structuralExample(structuralRow({push_settlement_unresolved:true,expected_net_return:.3}),"arbitrage","NBA",now);
  assert.equal(unknown.expected_net_return,null);
  const invalidMiddle={...structures().middles[0],middle_probability:.99};
  assert.equal(api.structuralExample(invalidMiddle,"middle","NBA",now),null);
  assert.equal(api.structuralExample({...structures().middles[0],expected_net_return:.5},"middle","NBA",now),null);
});
test("stale, started, mismatched or incomplete structural sources cannot be current examples",()=>{
  const base=structuralRow();
  for(const change of [{sport:"NFL"},{recommendation:true},{line:null},{start:"2026-12-18T01:00:00Z"},{scope:"prizepicks"},
    {sources:[{...base.sources[0],captured_at:"2026-12-18T01:01:00Z"},base.sources[1]]},
    {sources:[{...base.sources[0],observed_at:"2026-12-18T00:30:00Z"},base.sources[1]]},
    {sources:[base.sources[0],{...base.sources[1],side:"More"}]},{expected_net_return:NaN}])
    assert.equal(api.structuralExample(structuralRow(change),"arbitrage","NBA",now),null);
  assert.equal(api.structuralExample({...structures().quote_gaps[0],reference_books:["Book A"]},"gap","NBA",now),null);
  assert.equal(api.structuresView(structures({counts:{arbitrage_price_sets:null}}),structuralSummary,"NBA",now),null);
  assert.equal(api.structuresView(structures(),{schema:"wrong"},"NBA",now),null);
  const data=report({structural_research:structuralSummary});data.sports.NBA.structures=structures();data.sports.NBA.diagnostics.reference_quality=quality();
  assert.equal(api.view(data,"NBA",now).structures.examples.length,3);
  const historical=api.view({...data,generated:"2026-12-17T23:30:00Z"},"NBA",now);
  assert.equal(historical.structures,null);assert.equal(historical.reference_quality.methods.length,3);
});
