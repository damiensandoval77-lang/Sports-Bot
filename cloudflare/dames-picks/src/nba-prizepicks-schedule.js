/* Isolated, opt-in source contract; never runs on a website visit. */
export const SCHEDULE_URL="https://damiensandoval77-lang.github.io/Sports-Bot/nba_schedule.json";
const ms=60000;
const time=s=>typeof s==="string"?Date.parse(s):NaN;
const names=(a,b)=>a.home===b.home_team&&a.away===b.away_team;
export function matchPregame(events,schedule,now,prior=new Map()){
 const stamp=time(schedule?.generated_at);
 if(!Array.isArray(events)||!Array.isArray(schedule?.games)||!(stamp<=now&&now-stamp<=12*60*ms))return [];
 return events.flatMap(e=>{
  const t=time(e?.commence_time);
  if(e?.sport_key!=="basketball_nba"||!/^[a-f0-9]{32}$/.test(e?.id||"")||!Number.isFinite(t))return [];
  if(events.filter(other=>other?.id===e.id).length!==1)return [];
  const matches=schedule.games.filter(g=>typeof g?.home==="string"&&typeof g?.away==="string"&&
   names(g,e)&&Math.abs(time(g.start)-t)<=15*ms);
  if(matches.length!==1||matches[0].game_state!=="pre")return [];
  const canonical=matches[0];
  if(!/^(?:401\d{6}|002\d{7})$/.test(String(canonical.id)))return [];
  const deadline=Math.min(time(canonical.start),t);
  if(deadline-now<10*ms||deadline-now>40*ms||prior.has(e.id))return [];
  return [{event:e,canonical,deadline}];
 }).sort((a,b)=>a.deadline-b.deadline||a.event.id.localeCompare(b.event.id));
}
export function sameQuoteEvent(body,event,deadline,now){
 return now<deadline&&body?.id===event.id&&body.sport_key==="basketball_nba"&&
  body.home_team===event.home_team&&body.away_team===event.away_team&&
  time(body.commence_time)===time(event.commence_time);
}
export function eligibleQuote(row,deadline,now){
 const observed=time(row?.market_observed_at),captured=time(row?.collected_at);
 return row?.bookmaker==="prizepicks"&&row.market_key==="player_points"&&
  row.is_alternate===false&&row.market_tier==="standard"&&
  now-30*ms<=observed&&observed<=captured&&captured<=now&&now<deadline;
}
export function verifiedStarterQuota({used,last,remaining},max=1){
 return last===0&&Number.isSafeInteger(used)&&used>=0&&
   Number.isSafeInteger(remaining)&&remaining>=max+1&&used+remaining===500;
}
