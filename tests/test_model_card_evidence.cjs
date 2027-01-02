const {test}=require('node:test'),a=require('node:assert/strict');
const cards=require('../docs/dames-picks/model-card-evidence.js');
const {collect}=require('../docs/dames-picks/game-lines.js');
const {partner,returnedFeed}=require('./fixtures/nba_returned_scope.cjs');
const now=Date.parse('2026-12-14T01:42:00Z');
function quote(){
 const q={league:'NBA',source:'the_odds_api',bookmaker:'prizepicks',is_standard:true,
  canonical_game_id:'401910103',event_id:'a'.repeat(32),event_start:'2026-12-14T02:00:00Z',
  matchup:'New Orleans Pelicans @ Sacramento Kings',player:'Zion Williamson',market_key:'player_points',line:10,
  observed_at:'2026-12-14T01:30:00Z',captured_at:'2026-12-14T01:31:00Z'};
 const p={method:'CHRONOLOGICAL_VALIDATION_EMPIRICAL_RESIDUALS_UNCALIBRATED',calibrated:false,
  reference_id:'b'.repeat(64),model_reference:'c'.repeat(64),reference_sha256:'d'.repeat(64),
  reference_generated_at:'2026-12-14T00:45:00Z',calibration_train_before:'2026-12-01',calibration_from:'2026-12-01',
  calibration_through:'2026-12-10',training_cutoff:'2026-12-13',sample_size:1000,
  support:'nonnegative_integer',rounding:'nearest_integer_half_up',counts:{more:350,less:550,push:100},more:.35,less:.55,push:.1};
 q.model_attachment={schema:'NBA_EXACT_LINE_MODEL_COMPARISON_V1',calibrated:false,research_only:true,
  eligible_for_top_picks:false,kind:'FROZEN_PRETIP_COMPARISON',attached_at:q.captured_at,
  forecast_captured_at:'2026-12-14T00:45:00Z',quote_observed_at:q.observed_at,quote_captured_at:q.captured_at,
  event_id:q.event_id,canonical_game_id:q.canonical_game_id,event_start:q.event_start,forecast_start:q.event_start,
  matchup:q.matchup,forecast_game:q.matchup,player:q.player,forecast_player:q.player,player_id:'1629627',team:'NOP',
  away_team:'NOP',home_team:'SAC',market_key:q.market_key,stat:'PTS',line:q.line,projection:12,
  model_reference:p.model_reference,error_reference_id:p.reference_id,identity_method:'UNIQUE_EXACT_FULL_NAME_TEAM_FIXTURE_STAT',
  availability:{status:'not_listed',observed_at:'2026-12-13T23:45:00Z'},probability:p};
 return q;
}
test('NBA research keeps the projected side probability but cannot give a pick',()=>{
 const q=quote(),x=cards.nba(q,now);a.equal(x.projection,12);a.equal(x.signal.text,'Research only');a.equal(x.estimate,.35);
 a.equal(x.signal.side,null);a.equal(x.researchOnly,true);
 a.equal(x.estimateLabel,'Model estimate');a.match(x.estimateNote,/10.0% push/);
 q.model_attachment.projection=8;const under=cards.nba(q,now);a.equal(under.signal.text,'Research only');a.equal(under.estimate,.55);
 q.model_attachment.projection=10.1;a.equal(cards.nba(q,now).signal.text,'PASS · thin edge');a.equal(cards.nba(q,now).estimate,null);
});
test('NBA requires exact original player, stat, game, line and pretip sources',()=>{
 for(const [key,value] of Object.entries({player:'Other Player',canonical_game_id:'different',event_id:'b'.repeat(32),market_key:'player_assists',line:11,captured_at:'2026-12-14T02:01:00Z'})){
  const q=quote();q[key]=value;a.equal(cards.nba(q,now),null,key);
 }
 for(const [key,value] of Object.entries({forecast_player:'Zion',forecast_game:'Sacramento Kings @ New Orleans Pelicans',team:'LAC',forecast_captured_at:'2026-12-14T01:32:00Z',projection:NaN})){
  const q=quote();q.model_attachment[key]=value;a.equal(cards.nba(q,now),null,key);
 }
});
test('invalid probability proof hides only percentage, preserving genuine point forecast',()=>{
 for(const [key,value] of Object.entries({reference_id:'other',model_reference:'f'.repeat(64),reference_generated_at:'2026-12-14T00:46:00Z',calibration_train_before:'2026-12-11',sample_size:10,more:.9,calibrated:true})){
  const q=quote();q.model_attachment.probability[key]=value;const x=cards.nba(q,now);a.equal(x.projection,12);a.equal(x.estimate,null,key);
 }
});
function conditionalQuote(){
 const q=quote();q.model_attachment.probability.method='CHRONOLOGICAL_PROJECTION_BIN_EMPIRICAL_RESIDUALS_UNCALIBRATED';
 q.model_attachment.probability.conditioning={schema:'MODEL_PROJECTION_QUARTILES_V1',feature:'model_projection',
  boundary_rule:'lower_inclusive_upper_exclusive',bin_index:1,cuts:[10,20,30],lower:10,upper:20,
  bin_sample_sizes:[1100,1000,1200,1300],population_sample_size:4600,
  parent_reference_id:'e'.repeat(64),selection_evidence_sha256:'f'.repeat(64)};
 return q;
}
test('conditional NBA probability uses the exact projection bin with unchanged strict sides and pushes',()=>{
 const q=conditionalQuote(),x=cards.nba(q,now);a.equal(x.estimate,.35);a.equal(x.projection,12);
 a.equal(x.estimateLabel,'Model estimate');a.match(x.estimateNote,/10.0% push/);
 const c=q.model_attachment.probability.conditioning;
 q.model_attachment.projection=10;a.equal(cards.nba(q,now).estimate,null); // Valid bin, Pass has no chosen side.
 q.line=9;q.model_attachment.line=9;a.equal(cards.nba(q,now).estimate,.35); // Inclusive lower boundary.
 q.model_attachment.projection=20;a.equal(cards.nba(q,now).estimate,null); // Upper boundary belongs to next bin.
 q.model_attachment.projection=30;c.bin_index=3;c.lower=30;c.upper=null;
 c.bin_sample_sizes=[1100,1300,1200,1000];a.equal(cards.nba(q,now).estimate,.35); // Unbounded final bin.
});
test('conditional proof rejects wrong bins, boundaries, sample counts and parent/selection hashes',()=>{
 const changes={schema:'other',feature:'actual_points',boundary_rule:'upper_inclusive',bin_index:4,
  cuts:[10,10,30],lower:9,upper:21,bin_sample_sizes:[1100,1001,1200,1299],population_sample_size:4601,
  parent_reference_id:'not-a-hash',selection_evidence_sha256:'F'.repeat(64)};
 for(const [key,value] of Object.entries(changes)){
  const q=conditionalQuote();q.model_attachment.probability.conditioning[key]=value;
  const x=cards.nba(q,now);a.equal(x.projection,12);a.equal(x.estimate,null,key);
 }
 for(const c of [null,[],{}, { ...conditionalQuote().model_attachment.probability.conditioning,bin_index:true},
  {...conditionalQuote().model_attachment.probability.conditioning,cuts:[10,20,NaN]},
  {...conditionalQuote().model_attachment.probability.conditioning,bin_sample_sizes:[999,1000,1200,1401]}]){
  const q=conditionalQuote();q.model_attachment.probability.conditioning=c;a.equal(cards.nba(q,now).estimate,null);
 }
 const q=conditionalQuote();q.model_attachment.projection=9.9;a.equal(cards.nba(q,now).estimate,null);
});
test('conditional proof still requires exact counts and pregame model provenance; legacy remains unchanged',()=>{
 for(const [key,value] of Object.entries({reference_id:'other',reference_sha256:'bad',model_reference:'a'.repeat(64),
  reference_generated_at:'2026-12-14T00:46:00Z',calibration_train_before:'2026-12-11',counts:{more:351,less:549,push:100},more:.9})){
  const q=conditionalQuote();q.model_attachment.probability[key]=value;a.equal(cards.nba(q,now).estimate,null,key);
 }
 a.equal(cards.nba(quote(),now).estimate,.35);
 for(const c of [null,conditionalQuote().model_attachment.probability.conditioning]){
  const q=quote();q.model_attachment.probability.conditioning=c;a.equal(cards.nba(q,now).estimate,null);
 }
 const archived=conditionalQuote();a.equal(cards.nba(archived,Date.parse(archived.event_start)).estimate,.35);
 const original=JSON.stringify(archived);cards.nba(archived,now);a.equal(JSON.stringify(archived),original);
});
test('archive keeps genuine frozen estimates and source times, never creates retrospective probability',()=>{
 const q=quote();const x=cards.nba(q,Date.parse(q.event_start));a.equal(x.archived,true);a.equal(x.estimate,.35);
 q.model_attachment.kind='ARCHIVED_PRETIP_COMPARISON';q.model_attachment.attached_at='2026-12-14T02:01:00Z';
 const old=cards.nba(q,Date.parse('2026-12-14T02:02:00Z'));a.equal(old.projection,12);a.equal(old.estimate,null);
});
test('latest official OUT suppresses upcoming attachment but never rewrites archived evidence',()=>{
 globalThis.DS5OfficialAvailability={out:()=>true};
 try{a.equal(cards.nba(quote(),now),null);a.equal(cards.nba(quote(),Date.parse('2026-12-14T02:00:00Z')).projection,12);}
 finally{delete globalThis.DS5OfficialAvailability;}
});
test('game details reuse exactly the validated NBA card comparison',()=>{
 const q=quote(),game={id:q.canonical_game_id,start:q.event_start,state:'scheduled',away_name:'New Orleans Pelicans',home_name:'Sacramento Kings',away_code:'NOP',home_code:'SAC'};
 const result=collect({league:'NBA',games:[game],picks:[]},{league:'NBA',gameId:game.id},now,{market:{NBA:{quotes:[q]}}});
 a.equal(result.lines.length,1);a.deepEqual(result.lines[0].comparison,cards.nba(q,now));
});
function nfl(){return {line:10,projection:12,direction:'LESS',captured:'2026-12-14T01:31:00Z',
 matchupPreview:{sport:'NFL',method:'NFL_MATCHUP_RESIDUAL_V2',calibrated:false,opponentAwareVerified:true,
  asOf:'2026-12-14T01:31:00Z',rate:.55,moreRate:.35,lessRate:.55,pushRate:.1}};}
test('NFL mean/selected-side disagreement displays exact lower chance without altering saved direction',()=>{
 const p=nfl(),x=cards.nfl(p,{});a.equal(x.text,'Over');a.equal(x.estimate,.35);a.equal(p.direction,'LESS');
 a.equal(x.estimateLabel,'Model estimate');p.projection=8;a.equal(cards.nfl(p,{}).estimate,.55);
});
test('NFL legacy V1, missing sides, normalized errors, unverified or mismatched capture stay unavailable',()=>{
 for(const [key,value] of Object.entries({method:'NFL_MATCHUP_RESIDUAL_V1',moreRate:undefined,lessRate:.6,opponentAwareVerified:false,asOf:'2026-12-14T01:32:00Z'})){
  const p=nfl();p.matchupPreview[key]=value;a.equal(cards.nfl(p,{}).estimate,null,key);
 }
});
test('NFL V3 cards reuse the validated full receipt, retaining the displayed side even below50%',()=>{
 require('../docs/dames-picks/feeds.js');const model=globalThis.DamesPicksModel,p=nfl();p.target='REC';
 p.matchupPreview.method='NFL_MATCHUP_DISTRIBUTION_V3';p.matchupPreview.forecastSeason=2026;p.matchupPreview.forecastWeek=14;
 p.matchupPreview.distributionProof={schema:'NFL_OPPONENT_FEATURES_V2',method:'NFL_MATCHUP_DISTRIBUTION_V3',
  model_id:'NFL_ADVANCED_MARKET_V1',probability_method:'chronological_conditional_residuals_scoring_grid',scoring_grid:1,
  predictive_distribution:{schema:'NFL_PREDICTIVE_DISTRIBUTION_V1',target:'REC',method:'conditional_residuals',
   samples:120,calibrated:false,calibration_from:[2024,1],calibration_before:[2025,1]}};
 const x=cards.nfl(p,model);a.equal(x.estimate,.35);a.equal(x.estimateLabel,'Model estimate');a.equal(p.direction,'LESS');
 a.equal(cards.nfl(p,{}).estimate,null);p.matchupPreview.distributionProof.predictive_distribution.samples=0;
 a.equal(cards.nfl(p,model).estimate,null);delete p.matchupPreview.distributionProof;a.equal(cards.nfl(p,model).estimate,null);
});
test('calibrated estimate requires exact displayed direction; uncalibrated fallback cannot promote itself',()=>{
 const p=nfl();p.direction='MORE';const x=cards.nfl(p,{hitEstimate:()=>({calibrated:true,rate:.61})});a.equal(x.estimate,.61);a.equal(x.estimateLabel,'Hit estimate');
 delete p.matchupPreview;a.equal(cards.nfl(p,{hitEstimate:()=>({calibrated:false,rate:.9})}).estimate,null);
});
function departure(changes={}){return {status:'OFFICIAL_TRADE_VERIFIED',player_id:'1629627',player:'Zion Williamson',
 departed_team:'NOP',destination_team:'BKN',effective_at:'2026-12-11T18:30:00Z',observed_at:'2026-12-14T01:00:00Z',
 sources:['https://www.nba.com/pelicans/news/fixture-transfer','https://www.nba.com/nets/news/fixture-transfer',
 'https://www.nba.com/player/1629627/zion-williamson'],...changes};}
test('roster proof requires observed official releases and the same numeric player profile',()=>{
 a.equal(cards.validDeparture(departure(),now),true);
 for(const r of [departure({observed_at:'2026-12-14T01:43:00Z'}),departure({effective_at:'2026-12-14T01:41:00Z'}),
  departure({player_id:'999'}),departure({sources:['https://example.com/transfer']}),departure({destination_team:'NOP'})])
  a.equal(cards.validDeparture(r,now),false);
});
test('latest verified return is allowed and conflicting destinations stay unresolved',()=>{
 const start='2026-12-14T02:00:00Z',proof={roster_departures:[departure()]};
 a.equal(cards.departedBefore('1629627','NOP',start,[proof],now),true);
 a.equal(cards.departedBefore('1629627','BKN',start,[proof],now),false);
 proof.roster_departures.push(departure({departed_team:'BKN',destination_team:'NOP',effective_at:'2026-12-12T18:30:00Z'}));
 a.equal(cards.departedBefore('1629627','NOP',start,[proof],now),false);
 a.equal(cards.departedBefore('1629627','BKN',start,[proof],now),true);
 proof.roster_departures.push(departure({departed_team:'BKN',destination_team:'LAL',effective_at:'2026-12-12T18:30:00Z'}));
 for(const team of ['NOP','BKN','LAL'])a.equal(cards.departedBefore('1629627',team,start,[proof],now),true);
 a.equal(cards.departedBefore('1629627','SAC',start,[proof],now),false);
 a.equal(cards.departedBefore('1629627','NOP','2026-12-10T02:00:00Z',[proof],now),false);
});
test('current roster evidence suppresses an old upcoming attachment without rewriting archived evidence',()=>{
 const q=quote(),original=JSON.stringify(q);cards.setRosterDepartures({roster_departures:[departure()]},now);
 a.equal(cards.nba(q,now),null);
 a.equal(cards.nba(q,Date.parse(q.event_start)).projection,12);
 a.equal(JSON.stringify(q),original);
});
test('reviewed Herb Jones label binds to the exact NBA identity and observation time',()=>{
 const q=JSON.parse(JSON.stringify(quote()).replaceAll('2026-12-14T','2026-12-16T').replaceAll('2026-12-13T','2026-12-15T'));
 const x=q.model_attachment;
 q.player=x.player='Herb Jones';
 x.identity_method='EXPLICIT_OFFICIAL_PLAYER_ALIAS';
 x.player_id='1630529';x.forecast_player='Herbert Jones';
 x.identity_alias={player_id:x.player_id,player:x.forecast_player,team:'NOP',
  observed_at:'2026-12-15T02:29:00+00:00',sources:['https://www.nba.com/player/1630529','https://www.nba.com/player/1630529/herbert_jones']};
 const stamp=Date.parse(q.captured_at);
 a.equal(cards.nba(q,stamp).playerId,x.player_id);
 a.equal(cards.nba(q,stamp).forecastPlayer,'Herbert Jones');
 a.equal(q.player,'Herb Jones');
 x.identity_alias.team='SAC';a.equal(cards.nba(q,stamp),null);
 x.identity_alias.team='NOP';x.identity_alias.observed_at='2026-12-13T02:29:00Z';
 a.equal(cards.nba(q,stamp),null);
});
test('partner receipt requires the same two teams, observed two-sided standard price and exact frozen player',()=>{
 const q=quote(),x=q.model_attachment;
 Object.assign(q,{source:"prizepicks_partner",event_id:"pp:205012",provider_projection_id:"12345",
  provider_player_id:"222",odds_type:"standard",allowed_wager_types:"under_or_over",duration:"Full",
  is_promo:false,provider_team:"NOP",provider_opponent:"SAC",provider_start_time:q.event_start,
  provider_updated_at:q.observed_at,observed_at:q.captured_at});
 x.event_id=q.event_id;x.quote_observed_at=q.observed_at;
 x.player_id="100001"; // Separate fixture from the permanent departure receipt above.
 a.equal(cards.nba(q,now).projection,12);
 for(const bad of [{provider_team:"SAC",provider_opponent:"NOP"},{provider_opponent:"PHX"},
   {duration:"Half"},{is_promo:true},{allowed_wager_types:"over"},{provider_start_time:q.captured_at},
   {provider_updated_at:q.event_start},{provider_player_id:""},{odds_type:"demon"},{event_id:"bad"}])
   a.equal(cards.nba({...q,...bad},now),null);
});

test('research labels distinguish stale and archived comparisons without promoting picks',()=>{
 const q=quote();for(const [at,label] of [[Date.parse('2026-12-14T02:00:00Z'),'Archived']]){const x=cards.nba(q,at);a.equal(x.signal.text,label);a.equal(x.signal.side,null);a.equal(x.researchOnly,true);}
});

function oldPartner(){
 const q=quote();q.observed_at=q.captured_at='2026-12-14T00:55:00Z';q.event_start='2026-12-14T05:00:00Z';
 // Avoid the independently verified departure fixture used in the roster tests.
 q.model_attachment.player_id='100001';return partner(q);
}
test('a genuine repeat refreshes only the line clock and expires after thirty minutes',()=>{
 const q=oldPartner(),original=JSON.stringify(q),seen='2026-12-14T01:40:00Z';
 const feed=returnedFeed([q],seen),context=cards.lineContext(feed,now);
 a.ok(context);a.equal(cards.nba(q,now).signal.text,'Stale line');
 const view=cards.nba(q,now,context),evidence=cards.lineObservation(q,context,now);
 a.equal(view.signal.text,'Research only');a.equal(view.estimate,.35);a.equal(view.signal.side,null);
 a.equal(view.forecastCapturedAt,'2026-12-14T00:45:00Z');a.equal(evidence.observedAt,seen);
 a.equal(JSON.stringify(q),original,'the saved source and probability receipt stay unchanged');
 a.equal(cards.nba(q,Date.parse(seen)+30*60000,context).signal.text,'Stale line');
 a.equal(cards.lineObservation(q,context,Date.parse(seen)+91*60000),null);
 a.equal(cards.nba(q,now,{}).signal.text,'Stale line','a fabricated context cannot renew a line');
 a.equal(cards.lineObservation(q,context,Date.parse(q.event_start)),null);
});
test('unavailable, future, stale, incomplete, ambiguous and malformed scopes cannot renew a line',()=>{
 const q=oldPartner();
 const mutations=[
  f=>f.status='unavailable',f=>f.partnerCoverage.status='unavailable',
  f=>f.partnerCoverage.last_success='2026-12-14T01:43:00Z',
  f=>f.partnerCoverage.raw_scope_receipt.checked_at='2026-12-14T01:43:00Z',
  f=>f.partnerCoverage.raw_scope_receipt.page_observations=[],
  f=>f.partnerCoverage.raw_scope_receipt.page_observations[0].current_page=2,
  f=>f.partnerCoverage.raw_scope_receipt.page_observations[0].observed_at='2026-12-14T01:43:00Z',
  f=>f.partnerCoverage.raw_scope_receipt.page_observations[0].returned_projection_ids=['999'],
  f=>f.partnerCoverage.raw_scope_receipt.standard_rows[0].quote.observed_at='2026-12-14T01:39:59Z',
  f=>f.partnerCoverage.raw_scope_receipt.standard_rows[0].quote.allowed_wager_types='over',
  f=>f.partnerCoverage.raw_scope_receipt.standard_rows[0].quote.odds_type='demon',
  f=>f.partnerCoverage.raw_scope_receipt.standard_rows[0].quote.duration='Half',
  f=>f.partnerCoverage.raw_scope_receipt.standard_rows[0].quote.player_identity_verified=true,
  f=>f.partnerCoverage.raw_scope_receipt.standard_rows[0].quote.raw_stat_type='Assists',
  f=>f.partnerCoverage.raw_scope_receipt.unclassified_rows=1,
  f=>f.partnerCoverage.raw_scope_receipt.declared_total_count=2,
  f=>f.partnerCoverage.accepted=0,
  f=>f.partnerCoverage.raw_scope_receipt.standard_rows[0]={provider_projection_id:'12345',quote:null,reason:'parse_error'}
 ];
 for(const mutate of mutations){const f=returnedFeed([q],'2026-12-14T01:40:00Z');mutate(f);
  a.equal(cards.lineContext(f,now),null,String(mutate));a.equal(cards.nba(q,now,cards.lineContext(f,now)).signal.text,'Stale line');}
 a.equal(cards.lineContext(returnedFeed([q],'2026-12-13T23:59:00Z'),now),null);
 const conflict={...q,provider_projection_id:'999',player:'Another display label',provider_team:'SAC',provider_opponent:'NOP',line:11};
 a.equal(cards.lineContext(returnedFeed([q],'2026-12-14T01:40:00Z',[q,conflict]),now),null,
  'different mutable labels cannot hide a duplicate stable provider player market');
});
test('only the exact returned contract is current; a complete absence retains the saved receipt',()=>{
 const q=oldPartner(),context=cards.lineContext(returnedFeed([q],'2026-12-14T01:40:00Z'),now);
 for(const change of [{line:11},{provider_player_id:'333'},{provider_team:'SAC',provider_opponent:'NOP'},
  {canonical_game_id:'401910104'},{event_id:'pp:205013'},{player:'Other player'},
  {event_start:'2026-12-14T04:59:00Z'},{market_key:'player_assists'},{allowed_wager_types:'over'},{duration:'Half'}])
  a.notEqual(cards.lineObservation({...q,...change},context,now)?.status,'current',JSON.stringify(change));
 a.equal(cards.lineObservation({...q,provider_projection_id:'777'},context,now)?.status,'current',
  'provider projection ID can rotate; the stable provider player and whole exact contract must still match');
 for(const key of ['provider_updated_at','observed_at','captured_at','event_start','provider_start_time'])
  a.equal(cards.lineObservation({...q,[key]:q[key].replace(/Z$/,'')},context,now),null,'original clocks require timezone evidence: '+key);
 a.equal(cards.lineObservation({...q,provider_start_time:'2026-12-14T05:01:00Z',matchup:q.matchup.toLowerCase()},context,now)?.status,'current',
  'valid provider-lock or label formatting changes do not change the backend exact contract');
 const absent=cards.lineContext(returnedFeed([q],'2026-12-14T01:40:00Z',[]),now);
 a.equal(cards.lineObservation(q,absent,now).status,'saved_only');a.equal(cards.nba(q,now,absent).signal.text,'Stale line');
 a.equal(cards.lineContext({status:'available',partnerCoverage:{status:'observed',checked_at:'2026-12-14T01:40:00Z',
  games:{[q.canonical_game_id]:{saved_only_ids:[q.provider_projection_id]}}}},now),null);
});
test('a later exact returned line outranks an older conflicting quote without rewriting either capture',()=>{
 const q=oldPartner(),seen='2026-12-14T01:40:00Z';
 const other={...quote(),event_start:q.event_start,line:11,observed_at:'2026-12-14T01:35:00Z',captured_at:'2026-12-14T01:35:00Z'};
 delete other.model_attachment;
 const feed=returnedFeed([q,other],seen,[q]);
 const game={id:q.canonical_game_id,start:q.event_start,state:'scheduled',away_code:'NOP',home_code:'SAC',away_name:'New Orleans Pelicans',home_name:'Sacramento Kings'};
 const result=()=>collect({league:'NBA',games:[game],picks:[]},{league:'NBA',gameId:game.id},now,{market:{NBA:feed}}).lines[0];
 a.equal(result().line,q.line);a.equal(result().status,'Current standard lines');
 a.equal(result().seen,Date.parse(q.observed_at));a.equal(result().latestLineObservedAt,seen);
 other.observed_at=other.captured_at='2026-12-14T01:41:00Z';
 a.equal(result().line,11,'a newer real quote still wins over the earlier returned receipt');
});

const playerFixture=require('./fixtures/ds5_player_current_line_20261218.json');
function playerLab(feed,at){
 const source=require('node:fs').readFileSync(require('node:path').join(__dirname,'../docs/dames-picks/concept-3-connected.js'),'utf8');
 const body=source.slice(source.indexOf('const labKeys='),source.indexOf('\nfunction savedFixture('));
 const q=feed.quotes[0],x=q.model_attachment;
 const state={league:'NBA',stat:x.stat,selected:{player:x.forecast_player,player_id:x.player_id,team:x.team}};
 const game={id:q.canonical_game_id,start:x.forecast_start,state:'scheduled',away_code:x.away_team,home_code:x.home_team,
  away_name:x.forecast_game.split(' @ ')[0],home_name:x.forecast_game.split(' @ ')[1]};
 const env={feed,at};
 class Clock extends Date {static now(){return env.at;}}
 const lab=new Function('window','state','gameRows','selectedEvent','norm','validDate','n','Date',body+
  ';return {select:nbaLabComparison,model:detailModel,note:typeof lineAvailabilityNote==="function"?lineAvailabilityNote:null};')(
  {DS5ModelCards:cards,DS5MarketCacheSnapshot:()=>({NBA:env.feed})},state,()=>[game],()=>game,
  value=>String(value||'').toLowerCase().replace(/[^a-z0-9]/g,''),Date.parse,
  value=>value==null?null:Number(value),Clock);
 return {...lab,env};
}
function genuinePlayerFeed(){return {status:'available',quotes:structuredClone(playerFixture.board.quotes),
 partnerCoverage:structuredClone(playerFixture.board.partner_coverage)};}
test('Players uses the genuine repeated Kenrich line without renewing its original forecast or probability',()=>{
 const feed=genuinePlayerFeed(),original=JSON.stringify(feed),q=feed.quotes[0],at=Date.parse(playerFixture.now);
 const lab=playerLab(feed,at),pick=lab.select(),model=lab.model(pick);
 a.equal(cards.nba(q,at).signal.text,'Stale line','the original quote alone is genuinely old');
 a.equal(model.signal.text,'Research only');a.equal(model.signal.side,null);a.equal(model.researchOnly,true);
 a.equal(model.projection,9.032925835588784);a.equal(Math.round(model.estimate*100),51);
 a.equal(pick.captured,'2026-12-18T07:02:05.519587+00:00');
 a.equal(model.forecastCapturedAt,'2026-12-18T06:28:13.328770+00:00');
 a.equal(model.lineObservation.observedAt,'2026-12-18T08:31:59.364016+00:00');
 a.match(lab.note(pick,model),/Exact line rechecked/);
 a.equal(JSON.stringify(feed),original);
});
test('Players revalidates source proof at use time and distinguishes saved-only from a fresh exact line',()=>{
 const at=Date.parse(playerFixture.now),feed=genuinePlayerFeed(),lab=playerLab(feed,at),pick=lab.select();
 const mutations=[f=>f.status='unavailable',f=>f.partnerCoverage.status='unavailable',
  f=>f.partnerCoverage.checked_at='2026-12-18T08:39:00Z',
  f=>f.partnerCoverage.raw_scope_receipt.unclassified_rows=1];
 for(const change of mutations){const changed=genuinePlayerFeed();change(changed);lab.env.feed=changed;
  const model=lab.model(pick);a.equal(model.signal.text,'Stale line');a.equal(model.lineObservation,null);
  a.equal(lab.note(pick,model),'Current line availability is unverified.');}
 const changed=genuinePlayerFeed(),q=changed.quotes[0];
 const returned=changed.partnerCoverage.raw_scope_receipt.standard_rows.find(r=>r.quote?.provider_player_id===q.provider_player_id&&r.quote?.market_key===q.market_key);
 returned.quote.line=9.5;lab.env.feed=changed;
 let model=lab.model(pick);a.equal(model.signal.text,'Stale line');a.equal(model.lineObservation.status,'saved_only');
 a.match(lab.note(pick,model),/did not return this saved line/);
 lab.env.feed=feed;lab.env.at=Date.parse(feed.partnerCoverage.checked_at)+30*60000;
 model=lab.model(pick);a.equal(model.signal.text,'Stale line');
 a.match(lab.note(pick,model),/last rechecked/);a.match(lab.note(pick,model),/availability is unverified/);
 lab.env.at=Date.parse(feed.partnerCoverage.checked_at)+91*60000;
 a.equal(lab.model(pick).lineObservation,null);
});
test('Players chooses the current line then newest same-price original evidence, while conflicting prices stay withheld',()=>{
 const first=oldPartner(),later=structuredClone(first),seen='2026-12-14T01:40:00Z';
 later.observed_at=later.captured_at='2026-12-14T01:20:00Z';
 Object.assign(later.model_attachment,{quote_observed_at:later.observed_at,quote_captured_at:later.captured_at,
  attached_at:later.captured_at,forecast_captured_at:'2026-12-14T01:00:00Z',projection:13});
 for(const quotes of [[first,later],[later,first]]){
  const lab=playerLab(returnedFeed(quotes,seen,[first]),now),pick=lab.select();
  a.equal(pick.originalQuote,later);a.equal(lab.model(pick).projection,13);
  a.equal(lab.model(pick).forecastCapturedAt,'2026-12-14T01:00:00Z');
 }
 const conflict=structuredClone(first);Object.assign(conflict,{source:'the_odds_api',event_id:'a'.repeat(32),line:11,observed_at:seen,captured_at:seen});
 Object.assign(conflict.model_attachment,{event_id:conflict.event_id,line:conflict.line,quote_observed_at:seen,quote_captured_at:seen,attached_at:seen});
 const lab=playerLab(returnedFeed([first,conflict,later],seen,[first]),now);
 a.equal(lab.select(),null,'a third same-price version cannot clear equal-time price ambiguity');
 conflict.observed_at=conflict.captured_at='2026-12-14T01:41:00Z';
 Object.assign(conflict.model_attachment,{quote_observed_at:conflict.observed_at,quote_captured_at:conflict.captured_at,attached_at:conflict.captured_at});
 a.equal(lab.select().originalQuote,conflict,'a genuinely later quote can resolve the earlier ambiguity');
});
test('Odds API Paul Reed Jr uses the reviewed Detroit identity only with exact evidence',()=>{
 const q=JSON.parse(JSON.stringify(quote()).replaceAll('2026-12-14T','2027-01-02T').replaceAll('2026-12-13T','2027-01-01T'));
 const x=q.model_attachment;
 q.player=x.player='Paul Reed Jr';
 q.matchup=x.matchup=x.forecast_game='Orlando Magic @ Detroit Pistons';
 q.line=x.line=9;
 x.away_team='ORL';x.home_team=x.team='DET';
 x.identity_method='EXPLICIT_OFFICIAL_PLAYER_ALIAS';
 x.player_id='1630194';x.forecast_player='Paul Reed';
 x.identity_alias={"player_id":"1630194","player":"Paul Reed","team":"DET","observed_at":"2026-12-23T21:52:36+00:00","sources":["https://www.nba.com/player/1630194/paul-reed","https://www.nba.com/pistons/player/1630194/paul_reed"]};
 const stamp=Date.parse(q.captured_at),before=JSON.stringify(q);
 a.equal(cards.nbaIdentity(q,stamp)?.playerId,'1630194');
 a.equal(cards.nba(q,stamp)?.forecastPlayer,'Paul Reed');
 a.equal(JSON.stringify(q),before);
 for(const change of [
  y=>y.player_id='0000000',y=>y.identity_alias.team='ORL',
  y=>y.identity_alias.sources.pop(),y=>y.identity_alias.observed_at=q.captured_at,
  y=>y.forecast_player='Paul Reed Sr',y=>y.line=8.5
 ]){
  const altered=JSON.parse(before);change(altered.model_attachment);
  a.equal(cards.nbaIdentity(altered,stamp),null);
 }
 const other=partner(q,{provider_team:'DET',provider_opponent:'ORL'});
 a.equal(cards.nbaIdentity(other,stamp),null);
});
