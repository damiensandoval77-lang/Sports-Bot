const test=require('node:test'),assert=require('node:assert/strict');
require('../docs/dames-picks/feeds.js');const m=globalThis.DamesPicksModel;
function row(){const p={player_id:'P',game_id:'G',team:'WAS',opponent:'NYG',target:'REC',line:'4.5',p_more:'0.6',pick:'More',captured_at:'2026-11-13T00:00:00Z'};const x={schema:'NFL_OPPONENT_FEATURES_V1',method:'NFL_MATCHUP_RESIDUAL_V1',calibrated:false,research_only:true,artifact_sha256:'a'.repeat(64),observed_at:'2026-11-12T23:59:00Z',captured_at:p.captured_at,player_id:p.player_id,game_id:p.game_id,team:p.team,opponent:p.opponent,target:p.target,original_line:4.5,direction:'MORE',modeled_more_probability:.6,selected_probability:.6,opponent_features:{OPP_ALLOW_REC_L6:5},model_feature_names:['OPP_ALLOW_REC_L6']};return{p,x}}
const tip='2026-11-13T01:15:00Z';
test('uses exact fresh pregame opponent evidence without replacing original',()=>{let{p,x}=row();p.matchup_evidence=JSON.stringify(x);assert.equal(m.nflMatchupPreview(p,tip).rate,.6);assert.equal(p.p_more,'0.6')});
test('never certifies legacy or malformed records',()=>{let{p}=row();for(const v of [undefined,'null','{}','invalid']){p.matchup_evidence=v;assert.equal(m.nflMatchupPreview(p,tip),null)}});
test('rejects wrong identity, line, probability, timestamp, missing input and unconsumed input',()=>{for(const[field,value]of [['opponent','DAL'],['game_id','BAD'],['original_line',5.5],['selected_probability',.9],['captured_at',tip],['observed_at',tip],['opponent_features',{}],['model_feature_names',[]],['artifact_sha256','bad'],['calibrated',true]]){let{p,x}=row();x[field]=value;p.matchup_evidence=JSON.stringify(x);assert.equal(m.nflMatchupPreview(p,tip),null,field)}});
test('retains exact pregame evidence after kickoff but rejects late capture',()=>{let{p,x}=row();p.captured_at=tip;x.captured_at=tip;p.matchup_evidence=JSON.stringify(x);assert.equal(m.nflMatchupPreview(p,tip),null)});
test('verified preview keeps both strict side probabilities for mean/median disagreement',()=>{let{p,x}=row();p.pick='Less';p.line='4';p.p_more='0.3';Object.assign(x,{schema:'NFL_OPPONENT_FEATURES_V2',method:'NFL_MATCHUP_RESIDUAL_V2',direction:'LESS',original_line:4,modeled_more_probability:.3,modeled_less_probability:.5,modeled_push_probability:.2,selected_probability:.5});p.matchup_evidence=JSON.stringify(x);const h=m.nflMatchupPreview(p,tip);assert.equal(h.moreRate,.3);assert.equal(h.lessRate,.5);assert.equal(h.pushRate,.2);});

test('V2 integer under excludes push mass and enforces normalized triplet',()=>{let{p,x}=row();p.pick='Less';p.line='4';p.p_more='0.3';Object.assign(x,{schema:'NFL_OPPONENT_FEATURES_V2',method:'NFL_MATCHUP_RESIDUAL_V2',direction:'LESS',original_line:4,modeled_more_probability:.3,modeled_less_probability:.5,modeled_push_probability:.2,selected_probability:.5});p.matchup_evidence=JSON.stringify(x);assert.equal(m.nflMatchupPreview(p,tip).rate,.5);assert.equal(m.nflMatchupPreview(p,tip).pushRate,.2);x.selected_probability=.7;p.matchup_evidence=JSON.stringify(x);assert.equal(m.nflMatchupPreview(p,tip),null);x.selected_probability=.5;x.modeled_push_probability=.1;p.matchup_evidence=JSON.stringify(x);assert.equal(m.nflMatchupPreview(p,tip),null)});

function advanced(target='REC',method='conditional_residuals'){
 const {p,x}=row();Object.assign(p,{season:'2026',week:'10',target,p_less:'.3',p_push:'.1'});
 Object.assign(x,{schema:'NFL_OPPONENT_FEATURES_V2',method:'NFL_MATCHUP_DISTRIBUTION_V3',target,
  model_id:'NFL_ADVANCED_MARKET_V1',probability_method:'chronological_'+method+'_scoring_grid',
  scoring_grid:target==='FPTS'?.02:1,modeled_less_probability:.3,modeled_push_probability:.1,
  predictive_distribution:{schema:'NFL_PREDICTIVE_DISTRIBUTION_V1',target,method,samples:120,
   calibrated:false,calibration_from:[2024,1],calibration_before:[2025,1]}});
 return {p,x};
}
function preview(f){f.p.matchup_evidence=JSON.stringify(f.x);return m.nflMatchupPreview(f.p,tip);}
test('V3 requires the exact target-specific distribution receipt and preserves all three sides',()=>{
 for(const method of ['global_residuals','conditional_residuals']){
  for(const target of ['PASS_YDS','PASS_ATT','PASS_CMP','PASS_RUSH_YDS','RUSH_YDS','RUSH_ATT','REC_YDS','REC','TGT','RUSH_REC_YDS','FPTS']){
   const h=preview(advanced(target,method));assert.equal(h.rate,.6);assert.equal(h.lessRate,.3);assert.equal(h.pushRate,.1);
   assert.equal(h.calibrated,false);assert.equal(h.distributionProof.predictive_distribution.method,method);
  }
 }
 for(const target of ['PASS_TD','PASS_INT','ANY_TD'])for(const method of ['poisson','negative_binomial'])
  assert.equal(preview(advanced(target,method)).rate,.6);
});
test('V3 rejects incomplete, unknown, false-calibrated or incompatible receipts',()=>{
 const changes={schema:'unknown',target:'FPTS',method:'poisson',samples:0,calibrated:true,
  calibration_from:[2025,1],calibration_before:[2024,1]};
 for(const [key,value] of Object.entries(changes)){
  const f=advanced();f.x.predictive_distribution[key]=value;assert.equal(preview(f),null,key);
 }
 for(const receipt of [null,{},[],{...advanced().x.predictive_distribution,samples:true},
  {...advanced().x.predictive_distribution,samples:1.5},
  {...advanced().x.predictive_distribution,calibration_from:['2024',1]},
  {...advanced().x.predictive_distribution,calibration_from:[2024,0]},
  {...advanced().x.predictive_distribution,calibration_before:[2025,24]}]){
  const f=advanced();f.x.predictive_distribution=receipt;assert.equal(preview(f),null);
 }
 for(const [target,method] of [['PASS_TD','global_residuals'],['REC','negative_binomial'],['UNKNOWN','global_residuals']])
  assert.equal(preview(advanced(target,method)),null);
});
test('V3 enforces exclusive historical bounds and its exact scoring grid/model provenance',()=>{
 const f=advanced();f.x.predictive_distribution.calibration_before=[2026,10];assert.equal(preview(f).rate,.6);
 f.x.predictive_distribution.calibration_before=[2026,11];assert.equal(preview(f),null);
 for(const [key,value] of Object.entries({model_id:'NFL_XGB_LGBM_V1',probability_method:'poisson',scoring_grid:.02,
  schema:'NFL_OPPONENT_FEATURES_V1',original_line:5.5,artifact_sha256:'bad',selected_probability:.8,
  observed_at:tip,modeled_push_probability:.2,opponent:'BAD'})){
  const q=advanced();q.x[key]=value;assert.equal(preview(q),null,key);
 }
 const fantasy=advanced('FPTS');fantasy.x.scoring_grid=1;assert.equal(preview(fantasy),null);
 for(const values of [{season:undefined},{week:undefined},{week:'24'},{week:'1.5'}]){
  const q=advanced();Object.assign(q.p,values);assert.equal(preview(q),null);
 }
});
test('new receipt cannot be downgraded to V2 semantics; frozen V2 without it remains accepted',()=>{
 const f=advanced();f.x.method='NFL_MATCHUP_RESIDUAL_V2';assert.equal(preview(f),null);
 delete f.x.predictive_distribution;assert.equal(preview(f).rate,.6);
});

test('archived final cards retain original evidence after latest rotates',()=>{
 const {p,x}=row();Object.assign(p,{player:'Player',position:'WR',stat:'Receptions',target:'REC',proj:'5',odds_type:'standard',model_pct:'60',matchup_evidence:JSON.stringify(x),actual:'6',result:'More',won:'1',grade_status:'graded'});
 const schedule={games:[{game_id:'G',kickoff_utc:tip,status:'final',home_score:7,away_score:3}]};
 const cards=m.reconcileNFLSettlementCards([], [p], [], schedule);
 assert.equal(cards.length,1);assert.equal(cards[0].matchupPreview.rate,.6);
 const legacy=m.reconcileNFLSettlementCards([], [{...p,matchup_evidence:''}], [],schedule);
 assert.equal(legacy[0].matchupPreview,null);
 const invalid=m.reconcileNFLSettlementCards([], [{...p,matchup_evidence:JSON.stringify({...x,opponent:'WRONG'})}], [],schedule);
 assert.equal(invalid[0].matchupPreview,null);
});
test('exact archived active rows remain valid without latest snapshot',()=>{
 const {p,x}=row();Object.assign(p,{player:'Player',stat:'Receptions',proj:'5',odds_type:'standard',matchup_evidence:JSON.stringify(x)});
 const schedule={games:[{game_id:'G',kickoff_utc:tip,status:'in'}]};
 const cards=m.nfl([[p]],schedule);
 assert.equal(cards.length,1);assert.equal(cards[0].matchupPreview.rate,.6);
 assert.equal(cards[0].captured,p.captured_at);
});


test('NFL fallback Under excludes pushes and never invents missing legacy probabilities',()=>{
 const {p,x}=row();Object.assign(p,{player:'Player',position:'WR',stat:'Receptions',proj:'3',odds_type:'standard',pick:'Less',line:'4',p_more:'.3',p_less:'.5',p_push:'.2'});
 const schedule={games:[{game_id:'G',kickoff_utc:tip,status:'in'}]};
 const card=r=>m.nfl([[r]],schedule)[0];
 assert.equal(card(p).chance,.5);
 assert.equal(card({...p,p_less:'',p_push:''}).chance,null);
 assert.equal(card({...p,p_push:'.1'}).chance,null);
 assert.equal(card({...p,pick:'More'}).chance,.3);
 Object.assign(x,{schema:'NFL_OPPONENT_FEATURES_V2',method:'NFL_MATCHUP_RESIDUAL_V2',direction:'LESS',original_line:4,modeled_more_probability:.3,modeled_less_probability:.5,modeled_push_probability:.2,selected_probability:.5});
 assert.equal(card({...p,p_less:'',p_push:'',matchup_evidence:JSON.stringify(x)}).chance,.5);
 assert.equal(card({...p,p_less:'.6',p_push:'.1',matchup_evidence:JSON.stringify(x)}).chance,null);
});
