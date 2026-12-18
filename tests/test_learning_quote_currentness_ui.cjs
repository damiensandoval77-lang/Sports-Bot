const {test}=require('node:test'),assert=require('node:assert/strict');
const cards=require('../docs/dames-picks/model-card-evidence.js');
const learning=require('../docs/dames-picks/model-learning.js');
const market=require('../docs/dames-picks/market-intelligence.js');
const slips=require('../docs/dames-picks/slip-value.js');
const {partner,returnedFeed}=require('./fixtures/nba_returned_scope.cjs');
const now=Date.parse('2026-12-18T01:00:00Z'),seen='2026-12-18T00:55:00Z';
function source(i=0){return partner({league:'NBA',bookmaker:'prizepicks',is_standard:true,
 canonical_game_id:'40191010'+i,event_start:'2026-12-18T03:00:00Z',matchup:'New Orleans Pelicans @ Sacramento Kings',
 player:'Player '+i,market_key:'player_points',line:10.5,observed_at:'2026-12-17T23:50:00Z',captured_at:'2026-12-17T23:50:00Z'},
 {provider_projection_id:'1234'+i,provider_player_id:'222'+i,provider_team:i?'SAC':'NOP',provider_opponent:i?'NOP':'SAC'});}
function row(i=0){const q=source(i);return {id:'candidate-'+i,leg_id:'leg-'+i,sport:'NBA',game:q.canonical_game_id,
 fixture:q.matchup,pid:'nba-'+i,player:q.player,team:q.provider_team,stat:'PTS',line:q.line,side:1,period:'full_game',
 capture:q.captured_at,observed:q.observed_at,start:q.event_start,source:q.source,bookmaker:q.bookmaker,is_standard:true,
 provider_event_id:q.event_id,provider_player_id:q.provider_player_id,provider_player:q.player,provider_opponent:q.provider_opponent,provider_start:q.event_start,
 saved:'2026-12-18T00:56:00Z',chosen:'A',models:{A:12,B:12,C:12,D:12,E:12},context:{flags:[]},reasons:['research only','calibration pending'],
 research_only:true,p:.6,push_probability:0,model_probability:.6,market_probability:.55,reference_observed_at:seen,reference_books:['Book A']};}
function context(){return cards.lineContext(returnedFeed([source(0),source(1)],seen),now);}
test('model and market display use independently replayed currentness without changing original clocks or probabilities',()=>{
 const q=row(),before=JSON.stringify(q),proof=context();assert.ok(proof);
 assert.equal(learning.decision(q,now),'Stale line');assert.equal(learning.decision(q,now,proof),'Research only · not certified');
 assert.equal(market.candidateView(q,'NBA',now),null);
 const view=market.candidateView(q,'NBA',now,undefined,proof);assert.ok(view);assert.equal(view.observed,q.observed);
 assert.equal(view.model_probability,.6);assert.equal(view.market_probability,.55);assert.equal(view.qualified,false);
 assert.equal(JSON.stringify(q),before);assert.equal(learning.qualified(q,now),false);
 assert.equal(cards.learningLineObservation({...q,player:'Canonical Player Name'},proof,now)?.status,'current');
 assert.equal(market.candidateView({...q,reference_observed_at:'2026-12-18T00:39:00Z'},'NBA',now,undefined,proof).market_probability,null);
});
test('fabricated summaries and contexts do not refresh; actual omission and expiry still block',()=>{
 const q={...row(),line_currentness:{status:'current',observed_at:seen}},proof=context();
 assert.equal(cards.learningLineObservation(q,{},now),null);
 assert.equal(market.candidateView(q,'NBA',now,undefined,{}),null);assert.equal(learning.decision(q,now,{}),'Stale line');
 const omitted=cards.lineContext(returnedFeed([source(0)],seen,[]),now);
 assert.equal(cards.learningLineObservation(q,omitted,now).status,'saved_only');
 assert.equal(market.candidateView(q,'NBA',now,undefined,omitted),null);
 for(const changes of [{line:11.5},{provider_player_id:'wrong'},{game:'401910999'},{team:'BOS'},
  {capture:'2026-12-18T01:01:00Z'},{observed:'2026-12-18T01:01:00Z'},{provider_start:'2026-12-18T04:00:00Z'}])
  assert.notEqual(cards.learningLineObservation({...q,...changes},proof,now)?.status,'current',JSON.stringify(changes));
 const expired=Date.parse(seen)+30*60000;assert.equal(market.candidateView(q,'NBA',expired,undefined,proof),null);
 assert.equal(market.candidateView(q,'NBA',Date.parse(q.start),undefined,proof),null);
});
test('research payout display accepts current exact offers while payout and calibration gates remain independent',()=>{
 const legs=[row(0),row(1)];legs[1].fixture='Different @ Fixture';const result=slips.evaluate([.6,.6],[0,0,3]);
 const comparison={sport:'NBA',format:'2_power',status:'research',research_only:true,legs,payouts:{0:0,1:0,2:3},...result};
 assert.equal(slips.validComparison(comparison,'NBA',now),false);
 assert.equal(slips.validComparison(comparison,'NBA',now,undefined,context()),true);
 const report={schema:slips.SCHEMA,generated:seen,coverage:{},comparisons:[comparison],pass_reasons:[],performance:{},recommendation:{NBA:comparison}};
 assert.equal(slips.recommendation(report,'NBA',now),null);
 legs[0].line_currentness={status:'current',observed_at:seen};assert.equal(slips.validComparison(comparison,'NBA',now,undefined,{}),false);
});
test('a newer live scope omission outranks an older valid report receipt',()=>{
 const q=row(),saved=returnedFeed([source(0)],'2026-12-18T00:50:00Z'),live=returnedFeed([source(0)],seen,[]);
 globalThis.DS5MarketCacheSnapshot=()=>({NBA:live});
 try{const proof=cards.learningLineContext({schema:'DAMES_QUOTE_CURRENTNESS_V1',partner_coverage:saved.partnerCoverage},now);
  assert.equal(cards.learningLineObservation(q,proof,now).status,'saved_only');}
 finally{delete globalThis.DS5MarketCacheSnapshot;}
});
