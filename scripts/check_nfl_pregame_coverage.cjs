/* Fail closed on incomplete new captures. Never backfill a pregame forecast. */
const fs=require('node:fs'), path=require('node:path');
require('../docs/dames-picks/feeds.js');
const M=globalThis.DamesPicksModel;
const {pointOnly,METHOD}=require('./nfl_recent_catch_rate_receipt.cjs');
// Private producer d3b150427 introduced the weekly roster receipt. Never
// manufacture one for pre-rollout archives, or use roster status as a grade.
const rosterRollout=Date.parse("2026-12-14T23:19:57Z");
const rosterName=s=>typeof s==="string"?s.normalize("NFKD").replace(/[^\x00-\x7F]/g,"").toLowerCase()
 .replace(/[.']/g,"").replace(/-/g," ").replace(/\b(jr|sr|ii|iii|iv|v)\b/g,"").trim().replace(/\s+/g," "):"";
function rosterVerified(r,g,e){
 const p=e?.pregame_roster_guard;
 const time=s=>typeof s==="string"&&/(Z|[+-]\d\d:\d\d)$/.test(s)?Date.parse(s):NaN;
 const captured=time(r.captured_at),observed=time(p?.observed_at);
 if(!p||p.schema!=="NFL_PREGAME_ROSTER_GUARD_V1"||p.allowed!==true||p.playing_time_verified!==false||
    p.season!==g.season||p.season!==Number(r.season)||p.target_week!==g.week||p.target_week!==Number(r.week)||
    p.game_id!==g.game_id||p.game_id!==r.game_id||!r.player_id||p.player_id!==r.player_id||
    p.team!==r.team||p.roster_team!==r.team||p.roster_status!=="ACT"||
    !rosterName(r.player)||rosterName(r.player)!==rosterName(p.roster_name)||
    ["out","doubtful"].includes(String(r.injury||"").trim().toLowerCase())||
    p.source_url!=="https://github.com/nflverse/nflverse-data/releases/download/weekly_rosters/roster_weekly_"+p.season+".csv"||
    !/^[a-f0-9]{64}$/.test(p.source_sha256)||!(observed<=captured&&captured-observed<=45*60000))return false;
 if(p.reason==="exact_week_active_roster")return p.roster_week===g.week;
 const depth=time(p.depth_confirmed_asof);
 return p.reason==="previous_week_active_with_fresh_depth"&&g.week>1&&p.roster_week===g.week-1&&
  depth<=captured&&captured-depth<=72*3600000&&(!r.depth_asof||time(r.depth_asof)===depth);
}
function check(rows,schedule,manifest,now=Date.now()){
 const games=new Map((schedule.games||[]).map(g=>[g.game_id,g]));
 const problems=[], upcoming=new Map(), weeklyTeams=new Map();let available=0,verified=0,integers=0,imminent=0;
 let exactRoster=0,priorRoster=0;
 for(const g of games.values()){
  const t=Date.parse(g.kickoff_utc),until=t-now;
  if(g.status!=='final'&&until>0&&until<=2*3600000){
   upcoming.set(g.game_id,0);
   if(until<=30*60000)imminent++;
  }
 }
 for(const r of rows){
  if(r.odds_type!=='standard')continue;
  const g=games.get(r.game_id),t=Date.parse(g?.kickoff_utc);
  if(!g||!Number.isFinite(t)){problems.push('Standard line has no verified kickoff: '+r.game_id);continue;}
  // Old in-game history is immutable, not recertified by this new-capture gate.
  if(t<=now)continue;
  available++;if(Number.isInteger(Number(r.line)))integers++;
  // Evidence and quote can agree with each other yet name the wrong opponent.
  // Bind them to the independently published schedule, not just its kickoff.
  const team=String(r.team||'').toUpperCase(),opponent=String(r.opponent||'').toUpperCase();
  const home=String(g.home||'').toUpperCase(),away=String(g.away||'').toUpperCase();
  if(!home||!away||home===away||!((team===home&&opponent===away)||(team===away&&opponent===home))){
   problems.push('Standard line teams do not match scheduled game: '+[r.game_id,r.player_id,team,opponent].join('/'));
   continue;
  }
  let e;try{e=JSON.parse(r.matchup_evidence||'null')}catch(_){}
  if(now>=rosterRollout||e?.pregame_roster_guard){
   const key=[g.season,g.week,r.player_id].join("/");
   if(!rosterVerified(r,g,e)||(weeklyTeams.has(key)&&weeklyTeams.get(key)!==team)){
    problems.push("Unverified or conflicting pregame roster: "+[r.game_id,r.player_id,team].join("/"));
    continue;
   }
   weeklyTeams.set(key,team);
   if(e.pregame_roster_guard.roster_week===g.week)exactRoster++;else priorRoster++;
  }
  const sideFields=e&&['less','push'].every(k=>r['p_'+k]!==''&&r['p_'+k]!=null&&Number.isFinite(Number(r['p_'+k]))&&Math.abs(Number(r['p_'+k])-Number(e['modeled_'+k+'_probability']))<=1e-8);
  const validDistribution=e?.method===METHOD?pointOnly(r,g.kickoff_utc):!!M.nflMatchupPreview(r,g.kickoff_utc)&&e?.schema==='NFL_OPPONENT_FEATURES_V2'&&sideFields;
  if(!M.nflFutureEvidenceVerified(r,g.kickoff_utc)||r.captured_at!==manifest.captured_at||!validDistribution){
   problems.push('Missing/invalid V2 pregame distribution: '+[r.game_id,r.player_id,r.target,r.line].join('/'));
  }else{
   verified++;
   if(upcoming.has(r.game_id))upcoming.set(r.game_id,upcoming.get(r.game_id)+1);
  }
 }
 for(const [id,n] of upcoming)if(!n)problems.push('No available standard lines captured within 2 hours of kickoff: '+id);
 const age=now-Date.parse(manifest.captured_at);
 if(!Number.isFinite(age)||age < -15*60000)problems.push('Invalid/future capture timestamp');
 if(upcoming.size&&age>90*60000)problems.push('Capture older than 90 minutes within 2 hours of kickoff');
 // Match the NFL Goblin feed freshness window near kickoff. The relay's
 // existing retries can then pick up a capture that was still publishing.
 if(imminent&&age>30*60000)problems.push('Capture older than 30 minutes in the final half-hour before kickoff');
 return {status:problems.length?'FAILED':'HEALTHY',captured_at:manifest.captured_at,available_standard_lines:available,verified_standard_lines:verified,integer_lines:integers,near_kickoff_games:upcoming.size,imminent_kickoff_games:imminent,exact_week_roster_lines:exactRoster,previous_week_with_depth_lines:priorRoster,problems};
}
function main(){
 const root=process.argv[2]||'docs/nfl/data',read=f=>fs.readFileSync(path.join(root,f),'utf8');
 const manifest=JSON.parse(read('latest_2026.json'));
 const report=check(manifest.files.flatMap(f=>M.csv(read(f))),JSON.parse(read('schedule_2026.json')),manifest);
 console.log(JSON.stringify(report,null,2));
 if(process.env.GITHUB_STEP_SUMMARY)fs.appendFileSync(process.env.GITHUB_STEP_SUMMARY,'\n### NFL pregame coverage\n```json\n'+JSON.stringify(report,null,2)+'\n```\n');
 if(report.problems.length){console.error('::error::NFL pregame coverage incomplete. Preserve previous public data; retry real capture before kickoff.');process.exitCode=1;}
}
if(require.main===module)main();module.exports={check};
