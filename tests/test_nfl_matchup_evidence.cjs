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
