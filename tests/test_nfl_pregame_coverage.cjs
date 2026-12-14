const {test}=require('node:test'),assert=require('node:assert/strict');
const {check}=require('../scripts/check_nfl_pregame_coverage.cjs');
const now=Date.parse('2026-11-15T17:00:00Z'),capture='2026-11-15T16:50:00Z',kick='2026-11-15T18:00:00Z';
function fixture(){const r={position:'WR',odds_type:'standard',captured_at:capture,game_id:'g',player_id:'p',target:'REC',team:'A',opponent:'B',line:'3',pick:'More',p_more:'.6',p_less:'.2',p_push:'.2'};const e={training_support:{verified:true,source:'NFL_TRAINING_RULES_V1',target:'REC',position:'WR',position_allowed:true,history_games:5,current_season_history_games:5,rules:{TGT_L5:{value:3,minimum:2}}},provider_game_id:'NFL_game_test',provider_team:'A',provider_start_time:kick,schema:'NFL_OPPONENT_FEATURES_V2',method:'NFL_MATCHUP_POISSON_V2',calibrated:false,research_only:true,artifact_sha256:'a'.repeat(64),observed_at:capture,captured_at:capture,game_id:'g',player_id:'p',target:'REC',team:'A',opponent:'B',original_line:3,direction:'MORE',modeled_more_probability:.6,modeled_less_probability:.2,modeled_push_probability:.2,selected_probability:.6,opponent_features:{OPP_ALLOW_REC_L6:5},model_feature_names:['OPP_ALLOW_REC_L6']};r.matchup_evidence=JSON.stringify(e);return {r,e,s:{games:[{game_id:'g',kickoff_utc:kick,status:'scheduled',home:'A',away:'B'}]},m:{captured_at:capture}};}
function run(f){return check([f.r],f.s,f.m,now);}
test('correct integer distribution passes, push distinct',()=>{assert.equal(run(fixture()).status,'HEALTHY')});
test('V3 capture passes the same public relay gate only with complete chronological receipt',()=>{
 const f=fixture();Object.assign(f.r,{season:'2026',week:'10'});
 Object.assign(f.e,{method:'NFL_MATCHUP_DISTRIBUTION_V3',model_id:'NFL_ADVANCED_MARKET_V1',
  probability_method:'chronological_conditional_residuals_scoring_grid',scoring_grid:1,
  predictive_distribution:{schema:'NFL_PREDICTIVE_DISTRIBUTION_V1',target:'REC',method:'conditional_residuals',samples:120,
   calibrated:false,calibration_from:[2024,1],calibration_before:[2025,1]}});
 f.r.matchup_evidence=JSON.stringify(f.e);assert.equal(run(f).status,'HEALTHY');
 f.e.predictive_distribution.calibration_before=[2026,11];f.r.matchup_evidence=JSON.stringify(f.e);
 assert.equal(run(f).status,'FAILED');
});
for(const [name,mutate] of Object.entries({event:f=>delete f.e.provider_game_id,wrongkick:f=>f.e.provider_start_time='2026-11-22T18:00:00Z',wrongteam:f=>f.e.provider_team='B',missing:f=>delete f.r.matchup_evidence,storage:f=>f.r.p_push="0",legacy:f=>{f.e.schema='NFL_OPPONENT_FEATURES_V1';f.e.method='NFL_MATCHUP_POISSON_V1'},sum:f=>f.e.modeled_push_probability=.3,identity:f=>f.e.player_id='wrong',posttip:f=>{f.r.captured_at=kick;f.e.captured_at=kick;f.m.captured_at=kick},unused:f=>f.e.model_feature_names=[],mixed:f=>f.m.captured_at='2026-11-15T16:49:00Z'}))test(name+' fails',()=>{const f=fixture();mutate(f);if(name!=='missing')f.r.matchup_evidence=JSON.stringify(f.e);assert.equal(run(f).status,'FAILED')});
test('no rows near kickoff is alert, never fabricated',()=>{const f=fixture();const r=check([],f.s,f.m,now);assert.equal(r.status,'FAILED');assert.equal(r.verified_standard_lines,0)});
test('old forecast fails within90min near kickoff',()=>{const f=fixture();f.m.captured_at=f.r.captured_at=f.e.captured_at=f.e.observed_at='2026-11-15T14:00:00Z';f.r.matchup_evidence=JSON.stringify(f.e);assert(run(f).problems.some(p=>p.includes('90 minutes')))});
test('no post-tip recertification of missing historical row',()=>{const f=fixture();delete f.r.matchup_evidence;const r=check([f.r],f.s,f.m,Date.parse(kick)+1);assert.equal(r.available_standard_lines,0);assert.equal(f.r.matchup_evidence,undefined)});

test('self-consistent quote evidence cannot override canonical game teams',()=>{const f=fixture();f.s.games[0].home='C';f.s.games[0].away='D';const r=run(f);assert.equal(r.status,'FAILED');assert.equal(r.verified_standard_lines,0);assert(r.problems.some(p=>p.includes('teams do not match')))});
test('schedule without both teams fails closed',()=>{const f=fixture();delete f.s.games[0].away;assert.equal(run(f).status,'FAILED')});
test('either home-away orientation is valid',()=>{const f=fixture();f.s.games[0].home='B';f.s.games[0].away='A';assert.equal(run(f).status,'HEALTHY')});
