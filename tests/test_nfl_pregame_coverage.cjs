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

function currentRoster(){
 const f=fixture(),at="2026-12-15T18:00:00Z",tip="2026-12-15T19:00:00Z";
 Object.assign(f.s.games[0],{season:2026,week:15,kickoff_utc:tip});
 Object.assign(f.r,{season:"2026",week:"15",player:"Player One",captured_at:at});
 f.m.captured_at=at;
 Object.assign(f.e,{provider_start_time:tip,observed_at:at,captured_at:at,pregame_roster_guard:{
  schema:"NFL_PREGAME_ROSTER_GUARD_V1",allowed:true,playing_time_verified:false,roster_status:"ACT",
  game_id:"g",player_id:"p",roster_name:"Player One",roster_team:"A",team:"A",observed_at:at,
  season:2026,target_week:15,roster_week:15,reason:"exact_week_active_roster",source_sha256:"d".repeat(64),
  source_url:"https://github.com/nflverse/nflverse-data/releases/download/weekly_rosters/roster_weekly_2026.csv"}});
 return f;
}
function currentCheck(f){
 f.r.matchup_evidence=JSON.stringify(f.e);
 return check([f.r],f.s,f.m,Date.parse(f.m.captured_at)+60000);
}
test("roster receipt is bound to the player, team, week, game and original source time",()=>{
 const f=currentRoster();
 assert.equal(currentCheck(f).status,"HEALTHY");
 assert.equal(currentCheck(f).exact_week_roster_lines,1);
 for(const patch of [{allowed:false},{playing_time_verified:true},{source_sha256:"bad"},
  {source_url:"other"},{roster_week:14},{roster_status:"RES"},{roster_name:"Another Person"},
  {roster_team:"B"},{target_week:16},{player_id:"other"},{game_id:"elsewhere"},
  {observed_at:"2026-12-15T17:14:59Z"},{observed_at:"2026-12-15T18:00:01Z"}]){
  const bad=currentRoster();Object.assign(bad.e.pregame_roster_guard,patch);
  assert.equal(currentCheck(bad).verified_standard_lines,0);
 }
 delete f.e.pregame_roster_guard;
 assert.equal(currentCheck(f).status,"FAILED");
});
test("previous week needs corroborating depth at capture and cannot attest participation",()=>{
 const f=currentRoster(),p=f.e.pregame_roster_guard;
 Object.assign(p,{roster_week:14,reason:"previous_week_active_with_fresh_depth"});
 assert.equal(currentCheck(f).status,"FAILED");
 p.depth_confirmed_asof="2026-12-12T18:00:00Z";
 assert.equal(currentCheck(f).previous_week_with_depth_lines,1);
 p.depth_confirmed_asof="2026-12-12T17:59:59Z";
 assert.equal(currentCheck(f).status,"FAILED");
 p.depth_confirmed_asof=f.m.captured_at;f.r.injury="Out";
 assert.equal(currentCheck(f).status,"FAILED");
});


test('the final half-hour waits for a new snapshot instead of passing old metadata',()=>{
 const f=fixture(), imminent=Date.parse(kick)-25*60000;
 assert.equal(check([f.r],f.s,f.m,now).status,'HEALTHY');
 const waiting=check([f.r],f.s,f.m,imminent);
 assert.equal(waiting.imminent_kickoff_games,1);
 assert.equal(waiting.status,'FAILED');
 assert(waiting.problems.some(p=>p.includes('final half-hour')));
 const next=new Date(imminent-5*60000).toISOString();
 f.r.captured_at=f.e.captured_at=f.e.observed_at=f.m.captured_at=next;
 f.r.matchup_evidence=JSON.stringify(f.e);
 assert.equal(check([f.r],f.s,f.m,imminent).status,'HEALTHY');
});
