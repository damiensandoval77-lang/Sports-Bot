/* Published results and device-local watchlist. No forecast or settlement writes. */
(function () {
"use strict";
const date = v => Date.parse(v);
const validNumber = v => v !== null && v !== undefined && v !== "" && Number.isFinite(Number(v));
const eastern = new Intl.DateTimeFormat("en-CA", {timeZone:"America/New_York", year:"numeric", month:"2-digit", day:"2-digit"});
const dateET = v => Number.isFinite(date(v)) ? eastern.format(new Date(v)) : "";
const finalSources = new Set(["NBA_CDN_FINAL","ESPN_FINAL"]);
const inactiveSources = new Set([...finalSources,"NBA_OFFICIAL_INACTIVE_CROSSCHECKED","VERIFIED_FINAL_BOXSCORE_DNP_CROSSCHECKED","ESPN_FINAL_BOX_ABSENT_INJURY_LISTED"]);
function nbaRows(ledger) {
 if (ledger?.status !== "FROZEN_NEW_AI_ALL_MARKET" || !Array.isArray(ledger.records)) throw Error("NBA frozen source unavailable");
 return unique(ledger.records.flatMap(r => {
  if (r.pickem_tier !== "standard" || r.standard_line_two_sided_verified !== true || r.research_only !== true ||
    !r.player_id || !r.game || !r.team || !["PTS","AST","REB","PRA"].includes(r.stat) || !validNumber(r.line) ||
    !(date(r.market_updated)<=date(r.captured_at)&&date(r.captured_at)<date(r.start))) return [];
  const eventDate=dateET(r.start), side=r.estimated_hit_chance?.modeled_direction;
  let result=r.grade==="PENDING"?"pending":null;
  if (r.grade==="GRADED" && r.source_game_id && finalSources.has(r.final_source) && validNumber(r.actual) &&
      ["More","Less"].includes(side)) {
   const push=r.actual===r.line;
   if(push && r.direction_hit===null) result="push";
   if(!push && typeof r.direction_hit==="boolean" && r.direction_hit===(side==="More"?r.actual>r.line:r.actual<r.line))result=r.direction_hit?"win":"loss";
  }
  if (r.grade==="EXCLUDED_VERIFIED_DNP" && r.source_game_id && inactiveSources.has(r.final_source) && r.verified_dnp_reason && r.actual===null) result="void";
  return result?[{key:JSON.stringify([r.player_id,r.team,r.game,r.start,r.stat,r.line]),day:eventDate,stat:r.stat,result}]:[];
 }));
}
// Keep only the columns used by this view. The publisher's full CSV also
// embeds scoring provenance on every row; retaining it costs phone memory.
function parseCSV(csv,withEvidence=false) {
 const needed=new Set(["grade_status","game_id","odds_type","target","line","player_id","captured_at","actual","result","won"]);
 if(withEvidence)for(const field of ["team","position","matchup_evidence"])needed.add(field);
 const header=[],rows=[];
 let cols=null,column=0,row={},field="",quoted=false,started=false;
 const keep=()=>!cols||needed.has(cols[column]);
 function finishField(){
  if(!cols)header.push(field);
  else if(keep())row[cols[column]]=field;
  column++;field="";started=false;
 }
 function finishRow(){
  finishField();
  if(!cols){
   if(![...needed].every(k=>header.includes(k)))throw Error("Unknown published CSV layout");
   cols=header;
  }else if(column===cols.length&&row.odds_type==="standard") rows.push(row);
  column=0;row={};
 }
 for(let i=0;i<csv.length;i++){
  const c=csv[i];
  if(quoted){if(c==='"'&&csv[i+1]==='"'){if(keep())field+='"';i++;}else if(c==='"')quoted=false;else if(keep())field+=c;}
  else if(c==='"'&&!started){quoted=true;started=true;}
  else if(c===',')finishField();
  else if(c==='\n')finishRow();
  else if(c==='\r'&&csv[i+1]==='\n')continue;
  else {started=true;if(keep())field+=c;}
 }
 if(quoted)throw Error("Incomplete published CSV");
 if(column||started)finishRow();
 if(!cols)throw Error("Empty published CSV");
 return rows;
}
function unique(rows){
 const map=new Map();
 for(const row of rows){if(!map.has(row.key))map.set(row.key,row);else if(map.get(row.key)?.result!==row.result||map.get(row.key)?.proof!==row.proof)map.set(row.key,null);}
 return [...map.values()].filter(Boolean);
}
function nflRows(graded, pending, schedule,checkEvidence=null){
 if(!Array.isArray(schedule?.games))throw Error("NFL schedule unavailable");
 const dates=new Map(schedule.games.map(g=>[g.game_id,g.kickoff_utc]));
 return unique([...parseCSV(graded,!!checkEvidence).map(r=>[r,false]),...parseCSV(pending).map(r=>[r,true])].flatMap(([r,isPending])=>{
  const kickoff=dates.get(r.game_id),day=dateET(kickoff);
  if(r.odds_type!=="standard" || !r.player_id || !r.target || !validNumber(r.line) || !day || !(date(r.captured_at)<date(kickoff)))return [];
  let result=isPending && r.grade_status&&!r.result&&!r.won?"pending":null;
  if(!isPending){
   if(["void_verified_inactive","void_verified_no_offensive_snap"].includes(r.grade_status)&&r.result==="Void")result="void";
   if(r.grade_status==="graded"&&validNumber(r.actual)){
    if(r.result==="Push"&&Number(r.actual)===Number(r.line)&&!r.won)result="push";
    if(["More","Less"].includes(r.result)&&["0","1"].includes(r.won))result=r.won==="1"?"win":"loss";
   }
  }
  const proof=checkEvidence&&["win","loss"].includes(result)?{proof:checkEvidence(r,kickoff)}:{};
  return result?[{key:JSON.stringify([r.game_id,r.player_id,r.target,Number(r.line)]),day,stat:r.target,result,...proof}]:[];
 }));
}
function invalidFixtures(health){
 const n=health?.standard_invalid_fixtures, rows=health?.standard_invalid_fixture_records;
 if(!Number.isSafeInteger(n)||n<1||!Array.isArray(rows)||rows.length!==n||
    health.source_snapshot_status!=="verified"||n>health.standard_quarantined_team_conflicts||
    !Number.isSafeInteger(health.standard_quarantined_team_conflicts)||
    health.standard_quarantined_team_conflicts>health.standard_pending_picks||
    health.standard_unresolved_excluding_invalid!==health.standard_pending_picks-n)return 0;
 const seen=new Set();
 for(const r of rows){
  const key=JSON.stringify([r?.game_id,r?.player_id,r?.target]);
  if(!r?.game_id||!r.player_id||!r.target||seen.has(key)||r.decision!=="EXCLUDE_INVALID_FIXTURE"||
     !r.verified_game_id||r.game_id===r.verified_game_id||!r.team||!r.weekly_team||r.team===r.weekly_team)return 0;
  seen.add(key);
 }
 return n;
}
function fixtureBreakdown(rows,health,schedule){
 const n=invalidFixtures(health);
 if(!n)return [];
 const games=new Map((schedule?.games||[]).map(g=>[g.game_id,g]));
 const counts=new Map(rows.filter(r=>r.result==="pending").map(r=>[JSON.stringify([r.day,r.stat]),r.count]));
 const excluded=[];
 for(const r of health.standard_invalid_fixture_records){
  const g=games.get(r.game_id), a=games.get(r.verified_game_id), day=dateET(g?.kickoff_utc);
  const key=JSON.stringify([day,r.target]);
  if(!day||!counts.get(key)||g.status!=="final"||a?.status!=="final"||g.week!==a.week||g.week!==r.week||
    ![g.home,g.away].includes(r.team)||[g.home,g.away].includes(r.weekly_team)||
    ![a.home,a.away].includes(r.weekly_team)||!(date(r.captured_at)<date(g.kickoff_utc)))return [];
  counts.set(key,counts.get(key)-1);
  excluded.push({day,stat:r.target,result:"pending",count:1});
 }
 return excluded;
}
function nflGradeBuckets(snapshot,health){
 if(snapshot?.schema!=="NFL_FROZEN_STANDARD_DAY_STAT_V1"||snapshot?.status!=="verified"||!Array.isArray(snapshot.rows)||
    health?.official_grading_scope!=="FROZEN_STANDARD_LINE_ONLY"||health.source_snapshot_status!=="verified"||
    snapshot.season!==2026||health.season!==snapshot.season||snapshot.rows.length>20000)throw Error("Published NFL result detail unavailable");
 const seen=new Set(),results=new Set(["win","loss","push","void","pending"]);
 for(const r of snapshot.rows){
  const key=JSON.stringify([r?.day,r?.stat,r?.result]);
  if(!/^\d{4}-\d{2}-\d{2}$/.test(r?.day)||!/^[-A-Z0-9_]+$/.test(r?.stat)||!results.has(r?.result)||
     !Number.isSafeInteger(r?.count)||r.count<1||r.count>100000||seen.has(key))throw Error("Invalid published NFL result detail");
  seen.add(key);
 }
 const t=summarize(snapshot.rows);
 if(t.win!==health.standard_wins||t.decisions!==health.standard_settled||t.decisions+t.push!==health.standard_graded_picks_including_pushes||
   t.pending!==health.standard_pending_picks||t.voided!==(health.standard_void_picks??t.voided)||t.voided>health.void_picks)throw Error("Published NFL result detail is out of sync");
 return snapshot.rows;
}
// Keep the published ledger intact. Split decisions by the original evidence
// available to the player card, independently for each date and stat filter.
function nflDecisionScope(rows,filters={}){
 const groups={supported:[],withheld:[],legacy:[]};
 for(const r of rows){
  if(!["win","loss"].includes(r.result))continue;
  let total=0;
  for(const [group,subset] of Object.entries(groups)){
   const count=r[group];
   if(!Number.isSafeInteger(count)||count<0||count>r.count)return null;
   total+=count;
   if(count)subset.push({...r,count});
  }
  if(total!==r.count)return null;
 }
 return Object.fromEntries(Object.entries(groups).map(([key,subset])=>[key,summarize(subset,filters)]));
}
function summarize(rows,{stat="",from="",to=""}={}){
 let win=0,loss=0,push=0,voided=0,pending=0;
 for(const r of rows){
  if((stat&&stat!==r.stat)||(from&&r.day<from)||(to&&r.day>to))continue;
  if(r.result==="win")win+=r.count??1;
  if(r.result==="loss")loss+=r.count??1;
  if(r.result==="push")push+=r.count??1;
  if(r.result==="void")voided+=r.count??1;
  if(r.result==="pending")pending+=r.count??1;
 }
 const decisions=win+loss;
 return {win,loss,push,voided,pending,decisions,rate:decisions?100*win/decisions:null};
}
function latestDecisionDay(rows,{stat="",from="",to=""}={}){
 let latest="";
 for(const r of rows)if(["win","loss"].includes(r.result)&&/^\d{4}-\d{2}-\d{2}$/.test(r.day)&&
    (!stat||r.stat===stat)&&(!from||r.day>=from)&&(!to||r.day<=to)&&r.day>latest)latest=r.day;
 return latest;
}
function recentSummary(rows,days=30,now=Date.now(),stat=""){
 if(days!==15&&days!==30)throw Error("Unsupported recent-results window");
 const to=eastern.format(now);
 // Shift calendar dates, not New York wall-clock milliseconds (DST can alter a day).
 const from=new Date(Date.parse(to+"T00:00:00Z")-(days-1)*86400000).toISOString().slice(0,10);
 return {...summarize(rows,{stat,from,to}),from,to};
}
function nbaSummary(ledger,now=Date.now()){
 return recentSummary(nbaRows(ledger),30,now);
}
function nbaRecentResearchRows(snapshot){
 if(snapshot?.schema!=="NBA_PROSPECTIVE_RESEARCH_DAY_STAT_V1"||snapshot.research_only!==true||
    !Number.isFinite(date(snapshot.generated_at))||!Array.isArray(snapshot.rows)||snapshot.rows.length>20000)
  throw Error("Published NBA forecast outcomes unavailable");
 const latest=dateET(snapshot.generated_at), seen=new Set();
 for(const r of snapshot.rows){
  const k=JSON.stringify([r?.day,r?.stat,r?.result]);
  if(!/^\d{4}-\d{2}-\d{2}$/.test(r?.day||"")||r.day>latest||
     dateET(r.day+"T17:00:00Z")!==r.day||!["PTS","REB","AST","PRA"].includes(r.stat)||
     !["win","loss"].includes(r.result)||!Number.isSafeInteger(r.count)||r.count<1||r.count>100000||seen.has(k))
   throw Error("Invalid published NBA forecast outcome");
  seen.add(k);
 }
 return snapshot.rows;
}

function exactGameProjections(source,game){
 return (source.picks||[]).filter(p=>p && (p.sport||source.league)===source.league && validNumber(p.projection) &&
  validNumber(p.line) && date(p.captured)<date(game.start) &&
  !/demon|goblin|alternate|alt[ _-]?line/i.test(p.marketTier||p.lineVariant||p.lineType||p.variant||"") && source.matchEvent?.(p,game));
}
function exactGameModelOnly(archive,game,now=Date.now(),officialOut=()=>false){
 const empty={rows:[],excluded:0};
 const tip=date(game?.start);
 if(archive?.status!=="IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE"||!Array.isArray(archive.predictions)||
   !game?.away_name||!game?.home_name||!game?.away_code||!game?.home_code||game.away_code===game.home_code||!Number.isFinite(tip))return empty;
 const name=game.away_name+" @ "+game.home_name, latest=new Map();
 for(const p of archive.predictions){
  const captured=date(p?.captured_at);
  if(p?.is_pregame_prediction!==true||p.line!==null||p.direction!==null||
     !p.player_id||!p.player||!p.stat||!validNumber(p.projection)||
     p.game!==name||date(p.start)!==tip||![game.away_code,game.home_code].includes(p.team)||
     !(captured<tip&&captured<=now))continue;
  const key=JSON.stringify([p.player_id,p.stat]), old=latest.get(key);
  if(!old||captured>old.captured)latest.set(key,{p,captured,conflict:false});
  else if(captured===old.captured&&(p.projection!==old.p.projection||p.team!==old.p.team||p.player!==old.p.player))old.conflict=true;
 }
 let excluded=0;const rows=[];
 for(const {p,conflict} of latest.values()){
  if(conflict)continue;
  if(officialOut(p,game,now)){excluded++;continue;}
  rows.push({player:p.player,playerId:p.player_id,stat:p.stat,projection:p.projection,line:null});
 }
 rows.sort((a,b)=>a.player.localeCompare(b.player)||a.stat.localeCompare(b.stat));
 return {rows,excluded};
}
function goblinResultsSummary(snapshot){
 if(snapshot?.schema!=="DAMES_NBA_GOBLIN_RESULTS_V1"||!Number.isFinite(date(snapshot.generated_at))||
    !Array.isArray(snapshot.days)||snapshot.days.length>35)throw Error("Goblin results unavailable");
 const seen=new Set(),keys=["games","offers","win","loss","push","void","unresolved"];
 let latest=null,first="",games=0,win=0,loss=0,push=0,voided=0,pending=0,pendingGames=0;
 for(const r of snapshot.days){
  if(!r||!/^\d{4}-\d{2}-\d{2}$/.test(r.day)||!Number.isFinite(date(r.day))||seen.has(r.day)||
      !keys.every(k=>Number.isSafeInteger(r[k])&&r[k]>=0)||
      r.games<1||r.games>r.offers||r.offers!==r.win+r.loss+r.push+r.void+r.unresolved)throw Error("Invalid Goblin result receipt");
  seen.add(r.day);
  if(r.day>dateET(snapshot.generated_at))continue;
  if(r.unresolved){pending+=r.unresolved;pendingGames+=r.games;continue;}
  games+=r.games;win+=r.win;loss+=r.loss;push+=r.push;voided+=r.void;
  if(!first||r.day<first)first=r.day;
  if(!latest||r.day>latest.day)latest={...r,rate:r.win+r.loss?100*r.win/(r.win+r.loss):null};
 }
 return {first,latest,games,win,loss,push,voided,pending,pendingGames,rate:win+loss?100*win/(win+loss):null};
}
function latestSettledGoblinDay(snapshot){return goblinResultsSummary(snapshot).latest;}
// Preserve one unfinished prior slate across the Eastern-date rollover without
// adding its partial results to the completed-slate headline or Today's counts.
function previousPendingGoblinDay(snapshot,now=Date.now()){
 goblinResultsSummary(snapshot); // Reject malformed, duplicate or unbalanced rows.
 const day=eastern.format(now),published=dateET(snapshot.generated_at);
 return snapshot.days.reduce((latest,r)=>r.day<day&&r.day<=published&&r.unresolved>0&&(!latest||r.day>latest.day)?r:latest,null);
}
if(typeof module==="object"&&module.exports){module.exports={goblinResultsSummary,previousPendingGoblinDay,latestDecisionDay,latestSettledGoblinDay,invalidFixtures,fixtureBreakdown,nbaRows,nflRows,nflGradeBuckets,nflDecisionScope,summarize,recentSummary,nbaRecentResearchRows,exactGameProjections,exactGameModelOnly,dateET,nbaSummary,context};return;}
window.DS5PublishedResults={nbaSummary,invalidFixtures};

const h=(tag,text)=>{const e=document.createElement(tag);if(text!==undefined)e.textContent=text;return e;};
const btn=(text,action)=>{const e=h("button",text);e.type="button";e.addEventListener("click",action);return e;};
const q=s=>document.querySelector(s);
const pubRoot=new URL("../",document.currentScript.src);
const get=async(path)=>{
 const r=await fetch(new URL(path,pubRoot),{cache:"no-store",signal:AbortSignal.timeout(20000)});
 if(!r.ok)throw Error("Published source unavailable");
 return r.json();
};
const loads=new Map();
function cachedResult(key,force,work){
 const prior=loads.get(key);
 if(prior&&(!prior.done||(!force&&Date.now()-prior.done<60000)))return prior.promise;
 const entry={done:0};
 entry.promise=work().then(data=>{entry.done=Date.now();return data;})
  .catch(error=>{if(loads.get(key)===entry)loads.delete(key);throw error;});
 loads.set(key,entry);
 return entry.promise;
}
function load(sport,force=false){
 return cachedResult(sport,force,()=>sport==="NBA"
  ?get("lagged_matchup_all_market_ledger.json").then(ledger=>({rows:nbaRows(ledger)}))
  :Promise.all([get("nfl/data/standard_results_breakdown_2026.json"),get("nfl/data/grading_health_2026.json")])
   .then(async ([detail,health])=>{
     const rows=nflGradeBuckets(detail,health);
     const schedule=invalidFixtures(health)?await get("nfl/data/schedule_2026.json").catch(()=>null):null;
     return {rows,health,excluded:fixtureBreakdown(rows,health,schedule)};
   }));
}
function loadNBARecentResearch(force=false){
 return cachedResult("NBA:recent-forecast-results",force,()=>get("nba_research_recent_results.json").then(nbaRecentResearchRows));
}
function loadNBAEvidence(force=false){
 return cachedResult("NBA:details",force,()=>Promise.all([
  get("nba_prospective_comparison_audit.json").catch(()=>null),
  get("nba_forecast_accountability.json").catch(()=>null)
 ]).then(([audit,queue])=>({audit,queue})));
}
function context(sport,{rows,audit,queue,health}){
 let first="",last="";
 for(const {day} of rows){if(!first||day<first)first=day;if(day>last)last=day;}
 const parts=[first?sport+" · "+first+" to "+last+" ET":"No verified results"];
 if(sport==="NFL"){
  const held=health?.standard_quarantined_team_conflicts,retry=health?.standard_retryable_pending;
  const invalid=invalidFixtures(health);
  if(invalid)
   parts.push("Season · "+invalid+" wrong-game entries excluded · "+health.standard_unresolved_excluding_invalid+" awaiting review or grading");
  else if(Number.isInteger(held)&&Number.isInteger(retry)&&held+retry===health.standard_pending_picks)
   parts.push("Season pending · "+held+" held for conflicting teams · "+retry+" awaiting grading");
 }else{
  const summary=audit?.summary,states=summary?.statuses;
  parts.push(audit?.research_only===true&&states&&Number.isFinite(date(audit.generated_at))?
   "Separate exact-line research through "+dateET(audit.generated_at)+" ET · "+(states.GRADED_RESEARCH||0)+" graded · "+(states.VOID_VERIFIED_DNP||0)+" verified DNP voids · "+(states.EXCLUDED_VERIFIED_TRANSFER||0)+" verified transfers excluded · "+(states.PENDING_VERIFIED_FINAL||0)+" awaiting finals":"Research grades unavailable");
  const results=summary?.direction_results;
  if(audit?.research_only===true&&Number.isFinite(date(audit.generated_at))&&results&&
     [results.HIT,results.MISS,results.PUSH,results.PASS].every(n=>Number.isSafeInteger(n)&&n>=0)&&
     results.HIT+results.MISS+results.PASS+results.PUSH===states?.GRADED_RESEARCH){
   const decisions=results.HIT+results.MISS;
   if(decisions)parts.push("Research only · "+results.HIT+" wins / "+results.MISS+" losses ("+
    (100*results.HIT/decisions).toFixed(1)+"%) · "+results.PASS+" passes · "+results.PUSH+" pushes. Separate from the main record. Multiple lines can cover the same player.");
  }
  const t=queue?.totals;
  parts.push(Number.isInteger(t?.overdue)&&Number.isInteger(t?.open_started)?
   "Forecasts without lines · "+t.open_started+" open · "+t.overdue+" overdue as of "+dateET(queue.checked_at)+" ET":"Forecast status unavailable");
 }
 return parts;
}
const key="ds5.results-watchlist.v1";
const listKey=(sport,id)=>JSON.stringify([sport,String(id)]);
const state={games:{},players:{}};
function validBucket(v){
 return v&&typeof v==="object"&&!Array.isArray(v)?Object.fromEntries(Object.entries(v).filter(([k,e])=>
  ["NBA","NFL"].includes(e?.sport)&&typeof e.id==="string"&&typeof e.label==="string"&&listKey(e.sport,e.id)===k).slice(0,100)):{};
}
try{const x=JSON.parse(localStorage.getItem(key)||"{}");state.games=validBucket(x.games);state.players=validBucket(x.players);}catch{}
let storageMessage="";
function toggle(bucket,sport,id,label){
 const k=listKey(sport,id);
 if(state[bucket][k])delete state[bucket][k];
 else if(Object.keys(state[bucket]).length<100)state[bucket][k]={sport,id:String(id),label};
 else {storageMessage="Watchlist is full. Remove an item first.";return;}
 try{localStorage.setItem(key,JSON.stringify(state));storageMessage="";}catch{storageMessage="Browser storage unavailable; changes last only in this tab.";}
}
function field(label,input){const el=h("label",label);input.setAttribute("aria-label",label);el.append(input);return el;}
const select=opts=>{const el=h("select");for(const [value,label] of opts){const o=h("option",label);o.value=value;el.append(o);}return el;};
function panel(id,title){
 const el=h("section");el.className="ds5-summary ds5-extra-panel";el.id=id;
 const heading=h("h2",title);heading.id=id+"-title";el.setAttribute("aria-labelledby",heading.id);el.append(heading);
 return el;
}
function install(){
 const lower=q(".ds5-lower-grid");if(!lower)return;
 const simple=document.body.dataset.appShell==="simple";
 const results=panel("ds5-official-results","Grading & Results");
 const watch=panel("ds5-watchlist","Watchlist & Game View");
 const wrapper=h("div");wrapper.className="ds5-extra-grid";wrapper.append(results,watch);lower.after(wrapper);
 const source=()=>window.DS5DashboardSource?.();
 const league=select([["NBA","NBA"],["NFL","NFL"]]); if(source()?.league==="NFL")league.value="NFL";
 const market=select([["","All stats"]]);
 const from=h("input"),to=h("input");from.type=to.type="date";
 const filters=h("div");filters.className="ds5-extra-filters";
 filters.append(field("Sport",league),field("Stat",market),field("From (ET)",from),field("To (ET)",to));
 const count=h("div");count.setAttribute("aria-live","polite");
 const goblin=h("div"),scorecards=h("div");
 goblin.className="results-scorecard";goblin.id="ds5-goblin-scorecard";goblin.hidden=true;
 goblin.setAttribute("aria-live","polite");
 count.className=simple?"results-scorecard":"";
 scorecards.className="results-scorecards";scorecards.append(count,goblin);
 const today=h("section"),todayHeading=h("h3","Today’s hit rates"),todayDate=h("p");
 const todayStandard=h("p"),todayGoblin=h("p"),previousGoblin=h("p");
 previousGoblin.id="ds5-previous-goblins";previousGoblin.hidden=true;
 previousGoblin.setAttribute("aria-live","polite");
 today.className="daily-results";today.id="ds5-today-hit-rates";today.hidden=true;
 today.setAttribute("aria-labelledby","ds5-today-hit-rates-title");
 todayHeading.id="ds5-today-hit-rates-title";
 todayStandard.id="ds5-today-standard";todayGoblin.id="ds5-today-goblins";
 todayStandard.setAttribute("aria-live","polite");todayGoblin.setAttribute("aria-live","polite");
 today.append(todayHeading,todayDate,todayStandard,todayGoblin,previousGoblin);
 const beginToday=()=>{
  const day=eastern.format(Date.now());
  if(today.dataset.day!==day||today.hidden){
   today.dataset.day=day;todayDate.textContent=day+" ET · All markets · Settled decisions only";
   todayStandard.textContent="Standard forecast · Loading…";
   todayGoblin.textContent="Combined Goblins · Loading…";
   previousGoblin.hidden=true;previousGoblin.replaceChildren();
  }
  today.hidden=false;return day;
 };
 function paintTodayRow(row,label,r,empty,suffix){
  row.replaceChildren(h("span",label+" · "));
  if(r&&r.win+r.loss>0){
   const rate=100*r.win/(r.win+r.loss);
   row.append(h("strong",rate.toFixed(1)+"%"),h("span"," · "+r.win.toLocaleString()+"–"+r.loss.toLocaleString()));
  }else row.append(h("span",empty));
  if(suffix)row.append(h("small"," · "+suffix));
 }
 function drawTodayStandard(rows){
  const day=beginToday();
  paintTodayRow(todayStandard,"Standard forecast",rows&&summarize(rows,{from:day,to:day}),
   rows===null?"Results unavailable":"No graded comparisons yet",
   rows===null?"":"Graded so far; not official locked picks");
 }
 function drawTodayGoblin(snapshot){
  const day=beginToday();
  const r=snapshot.days.find(row=>row.day===day&&row.day<=dateET(snapshot.generated_at));
  paintTodayRow(todayGoblin,"Combined Goblins",r,"No graded offers yet",
   r?r.unresolved?r.unresolved.toLocaleString()+" pending · Partial slate":
   "All saved offers resolved":"No saved slate for today");
  const previous=previousPendingGoblinDay(snapshot);
  previousGoblin.hidden=!previous;
  if(previous)paintTodayRow(previousGoblin,"Previous slate still grading · "+previous.day+" ET · Combined Goblins",previous,
   "No graded offers yet",previous.unresolved.toLocaleString()+" pending · Partial slate");
  else previousGoblin.replaceChildren();
 }
 let goblinRequest=0, goblinLoaded=false;
 async function drawGoblin(sport,force){
  const request=++goblinRequest;
  goblin.hidden=!simple||sport!=="NBA";
  if(goblin.hidden){goblinLoaded=false;goblin.replaceChildren();today.hidden=true;previousGoblin.hidden=true;previousGoblin.replaceChildren();return;}
  beginToday();
  if(!goblinLoaded)goblin.replaceChildren(h("h3","Combined Goblins"),h("p","Loading results…"));
  try {
   const data=await cachedResult("NBA:goblin-results",force,()=>get("nba_goblin_results.json").then(snapshot=>({snapshot,summary:goblinResultsSummary(snapshot)})));
   if(request!==goblinRequest||!active()||league.value!==sport)return;
   drawTodayGoblin(data.snapshot);
   const r=data.summary;
   const headline=h("p");headline.className="simple-results-headline";
   if(r.rate!==null)headline.append(h("strong",r.rate.toFixed(1)+"%"));
   goblin.replaceChildren(h("h3","Combined Goblins"),headline,h("p",
    r.rate===null?"No fully graded slate yet":r.win.toLocaleString()+"–"+r.loss.toLocaleString()+
     " · "+r.games+(r.games===1?" game":" games")+" · Completed saved slates "+r.first+(r.first!==r.latest.day?" to "+r.latest.day:"")));
   if(r.latest)goblin.append(h("p","Latest completed slate: "+r.latest.day+" · "+
    r.latest.win+"–"+r.latest.loss+" · "+r.latest.games+(r.latest.games===1?" game":" games")));
   if(r.pending)goblin.append(h("p",r.pending.toLocaleString()+" pending offers on incomplete slates covering "+r.pendingGames+" games; excluded from this hit rate."));
   goblinLoaded=true;
  }catch{if(request===goblinRequest&&active()&&league.value===sport){
   beginToday();paintTodayRow(todayGoblin,"Combined Goblins",null,"Results unavailable","");
   previousGoblin.hidden=true;previousGoblin.replaceChildren();
   if(!goblinLoaded)goblin.replaceChildren(h("h3","Combined Goblins"),h("p","Results unavailable"));
  }}
 }

 const recent=h("div");recent.className="recent-results";recent.hidden=true;
 recent.setAttribute("aria-label","Recent hit rate");
 const recentLabel=h("span","Recent hit rate");recentLabel.className="recent-results-label";
 const recentToggle=h("div");recentToggle.className="recent-results-toggle";
 recentToggle.setAttribute("role","group");recentToggle.setAttribute("aria-label","Recent hit-rate period");
 const recentValue=h("p");recentValue.className="recent-results-value";
 recentValue.setAttribute("aria-live","polite");recentValue.setAttribute("aria-atomic","true");
 let recentDays=30,recentRows=null,recentSport="",recentStat="";
 const dayButtons=new Map();
 function renderRecent(){
  if(!recentSport)return;
  // The two windows must use the same population, even after the first official grade.
  const usingForecasts=recentSport==="NBA",r=recentSummary(recentRows||[],recentDays,Date.now(),recentStat);
  recentLabel.textContent=usingForecasts?"Recent Standard forecast hit rate":"Recent Standard hit rate";
  recentValue.dataset.recordScope=usingForecasts?"nba-forecasts":"standard";
  for(const [days,button] of dayButtons)button.setAttribute("aria-pressed",String(days===recentDays));
  const span=h("span",r.decisions?r.win.toLocaleString()+"–"+r.loss.toLocaleString()+" · "+r.decisions.toLocaleString()+(usingForecasts?" graded forecasts":" decisions"):(recentRows===null?"Graded forecasts unavailable":usingForecasts?"No graded forecasts":"No graded decisions"));
  recentValue.replaceChildren(...(r.rate===null?[span]:[h("strong",r.rate.toFixed(1)+"%"),span]));
  const latest=latestDecisionDay(recentRows||[],{stat:recentStat,from:r.from,to:r.to});
  if(latest)recentValue.append(h("small","Graded through "+latest+(usingForecasts?" · Forecast comparisons, not official locked picks":"")));
  recentValue.dataset.from=r.from;recentValue.dataset.to=r.to;
  recentValue.title="Game dates "+r.from+" through "+r.to+" (ET)"+(recentStat?" · "+recentStat:"");
  recent.hidden=false;
 }
 for(const days of [15,30]){
  const button=btn(days+" days",()=>{recentDays=days;renderRecent();});
  button.setAttribute("aria-pressed",String(recentDays===days));dayButtons.set(days,button);recentToggle.append(button);
 }
 recent.append(recentLabel,recentToggle,recentValue);
 const resultsDisclosure=h("details");
 const definition=h("p","Standard lines saved before the game. Hit rate = wins ÷ (wins + losses). Pushes, verified inactive voids and pending grades are not decisions.");definition.className="results-definition";
 const scope=h("div");scope.className="simple-card-meta";scope.id="ds5-results-scope";
 const detailBody=h("div"),diagnostics=h("details"),filterPanel=h("details");
 diagnostics.id="app-results-details";diagnostics.className="simple-result-details";
 diagnostics.append(h("summary","Details"),definition,detailBody);
 filterPanel.className="simple-result-filters";filterPanel.append(h("summary","Filter results"),filters);
 const historyLink=h("a","Saved pick history");
 historyLink.href="saved-history-audit.html";historyLink.className="simple-card-meta";
 resultsDisclosure.append(h("summary","Explore published results"));
 if(simple){
  diagnostics.append(scope,filterPanel,historyLink);
  resultsDisclosure.append(today,scorecards,recent,diagnostics);
 }else {
  resultsDisclosure.append(definition,scope,filters,count,historyLink);
 }
 results.append(resultsDisclosure);
 let generation=0,paintedSport="",paintedDetails=false;
 const active=()=>!document.hidden&&(!simple||document.body.dataset.appView==="results");
 function nbaCompactScorecard(researchRows,archiveRows,filters,archiveStatus,archiveOpen){
  const headline=h("p");headline.className="simple-results-headline";
  const current=researchRows&&summarize(researchRows,filters);
  if(current?.rate!=null)headline.append(h("strong",current.rate.toFixed(2)+"%"));
  const summary=current?.decisions?current.win.toLocaleString()+"–"+current.loss.toLocaleString()+
   " · Graded through "+latestDecisionDay(researchRows,filters):current?
   "No graded Standard forecast comparisons for these filters.":"Standard forecast results unavailable.";
  count.replaceChildren(h("h3","Standard forecast results"),headline,h("p",summary),
   h("p","Forecast comparisons, not official locked picks."));
  if(!current)count.append(btn("Retry forecasts",()=>drawResults(false,true)));
  const archive=h("details");archive.open=archiveOpen;archive.append(h("summary","Official Standard archive"));
  const a=archiveRows&&summarize(archiveRows,filters);
  archive.append(h("p",a?.decisions?a.rate.toFixed(2)+"% · "+a.win.toLocaleString()+"–"+a.loss.toLocaleString()+
   " · Graded through "+latestDecisionDay(archiveRows,filters):archiveStatus||"No official graded picks for these filters."));
  if(archiveStatus==="Official archive unavailable.")archive.append(btn("Retry archive",()=>drawResults(false,true)));
  count.append(archive);
 }
 async function drawResults(resetMarket=false,force=false){
  if(!active())return;
  const id=++generation, sport=league.value,withDetails=!simple||diagnostics.open;
  void drawGoblin(sport,force);
  if(paintedSport!==sport){count.textContent="Loading "+sport+" results…";recent.hidden=true;recentRows=null;}
  try {
   const compactNBA=simple&&sport==="NBA";
   const requestedStat=resetMarket?"":market.value;
   const archiveLoad=load(sport,force).catch(error=>{if(!compactNBA)throw error;return {rows:[],archiveUnavailable:true};});
   let researchRows=null;
   if(compactNBA){
    researchRows=await loadNBARecentResearch(force).catch(()=>null);
    if(id!==generation||!active()||league.value!==sport)return;
    drawTodayStandard(researchRows);
    recentSport=sport;recentRows=researchRows;recentStat=requestedStat;renderRecent();
    if(!from.value||!to.value||from.value<=to.value){
     nbaCompactScorecard(researchRows,null,{stat:requestedStat,from:from.value,to:to.value},
      "Loading official archive…",count.querySelector("details")?.open===true);
    }
   }
   let data=await archiveLoad;if(id!==generation||!active())return;
   if(sport==="NBA"&&withDetails){
    data={...data,...await loadNBAEvidence(force)};if(id!==generation||!active())return;
   }
   paintedSport=sport;paintedDetails=withDetails;
   const {rows}=data,notes=context(sport,data);
   if(data.archiveUnavailable)notes[0]="Official archive unavailable.";
   scope.replaceChildren(...(simple?notes.slice(0,1):notes).map(text=>h("p",text)));
   detailBody.replaceChildren(...(simple?notes.slice(1):[]).map(text=>h("p",text)));
   market.replaceChildren(...select([["","All stats"],...[...new Set([...rows,...(researchRows||[])].map(r=>r.stat))].sort().map(s=>[s,s])]).children);
   market.value=[...market.options].some(option=>option.value===requestedStat)?requestedStat:"";
   const stat=market.value;
   if(simple){recentSport=sport;recentRows=sport==="NBA"?researchRows:rows;recentStat=stat;renderRecent();}
   if(from.value&&to.value&&from.value>to.value){count.textContent="The end date must be on or after the start date.";return;}
   const filters={stat,from:from.value,to:to.value},a=summarize(rows,filters);
   const headline=h("p");headline.className="simple-results-headline";
   if(compactNBA){
    nbaCompactScorecard(researchRows,data.archiveUnavailable?null:rows,filters,
     data.archiveUnavailable?"Official archive unavailable.":"",count.querySelector("details")?.open===true);
   }else if(simple&&a.rate!==null){
    headline.append(h("strong",a.rate.toFixed(2)+"%"));
    const through=latestDecisionDay(rows,filters);
    count.replaceChildren(h("h3",sport==="NBA"?"Official Standard archive":"Standard"),headline,
     h("p",a.win.toLocaleString()+"–"+a.loss.toLocaleString()+(stat||from.value||to.value?" · Filtered":" · Full record")));
    if(through)count.append(h("p","Graded through "+through+(sport==="NBA"?". Recent forecast results are separate.":".")));
    if(from.value||to.value||stat)scope.append(h("p",[stat,from.value?"From "+from.value:"",to.value?"Through "+to.value:""].filter(Boolean).join(" · ")));
   }else if(simple)count.replaceChildren(h("h3",sport==="NBA"?"Official Standard archive":"Standard"),h("p","No graded picks for these filters"));
   else count.replaceChildren(h("p",a.rate===null?"No decisions for these filters.":(sport==="NFL"?"Full ledger · ":"")+a.rate.toFixed(2)+"% hit rate · "+a.win+"/"+a.decisions+" decisions"));
   const extra=simple?detailBody:count;
   if(sport==="NFL"&&a.decisions){
    const split=nflDecisionScope(rows,filters),note=h("p");
    note.id="nfl-decision-scope";
    if(!split)note.textContent="Pregame evidence breakdown unavailable. The full ledger may include grades withheld from player cards.";
    else{
     const {supported:s,withheld:w,legacy:l}=split;
     note.textContent=(s.decisions?s.win+"/"+s.decisions+" ("+s.rate.toFixed(2)+"%) with provider and training evidence.":"No decisions with both provider and training evidence.")+
      (w.decisions?" The full ledger includes "+w.decisions+" withheld from player cards for missing evidence.":"")+
      (l.decisions?" "+l.decisions+" decisions predate these checks.":"");
    }
    if(simple){
     const caveat=h("p");caveat.id="nfl-results-qualification";
     caveat.textContent=!split?"Evidence quality is unavailable. See Details.":split.withheld.decisions||split.legacy.decisions?"Includes decisions with incomplete or older evidence. See Details.":"Provider and training evidence verified.";
     extra.append(caveat);
    }
    extra.append(note);
    if(split){
     const breakdown=h("details");
     breakdown.append(h("summary","NFL results by evidence quality"));
     for(const [key,title] of [["supported","Verified inputs"],["withheld","Missing evidence"],["legacy","Before evidence checks"]]){
      const row=split[key];
      if(row.decisions)breakdown.append(h("p",title+" · "+row.win+" wins, "+row.loss+" losses · "+row.rate.toFixed(2)+"%"));
     }
     breakdown.append(h("p","Only verified inputs have both provider and training evidence. All groups follow the selected dates and stat."));
     extra.append(breakdown);
    }
   }
   if(sport==="NBA"&&data.audit?.research_only===true&&!from.value&&!to.value&&data.audit.by_stat){
    const report=h("details");
    report.append(h("summary","Research by stat · separate from primary results"));
    for(const key of ["PTS","REB","AST","PRA"]){
     if(stat&&key!==stat)continue;
     const group=data.audit.by_stat[key],r=group?.direction_results;
     if(!r||!["HIT","MISS","PUSH","PASS"].every(k=>Number.isSafeInteger(r[k]??0)&&(r[k]??0)>=0))continue;
     const wins=r.HIT??0,losses=r.MISS??0,n=wins+losses;
     if(!n||n+(r.PUSH??0)+(r.PASS??0)!==group.statuses?.GRADED_RESEARCH)continue;
     report.append(h("p",key+" · "+wins+" wins, "+losses+" losses · "+(100*wins/n).toFixed(1)+"%"+(Number.isFinite(group.mae)?" · average absolute error "+group.mae.toFixed(2):"")));
    }
    if(report.children.length>1){
     report.append(h("p","All research dates. Small samples and repeated lines can exaggerate performance. These are not calibrated odds."));
     extra.append(report);
    }
   }
   const labels={win:"Wins",loss:"Losses",push:"Pushes",voided:"Voids",pending:"Pending"};
   if(sport==="NFL"&&data.excluded?.length){
    a.invalid=summarize(data.excluded,filters).pending;
    a.pending-=a.invalid;
    labels.invalid="Wrong game";
   }else if(sport==="NFL"&&invalidFixtures(data.health))labels.pending="Ungraded incl. exclusions";
   const dl=h("dl");
   for(const [k,label] of Object.entries(labels)){const cell=h("div");cell.append(h("dt",label),h("dd",a[k].toLocaleString()));dl.append(cell);}
   if(!data.archiveUnavailable)extra.append(dl);
   if(simple&&a.pending)extra.append(h("p",a.pending.toLocaleString()+" awaiting grading"));
  }catch{if(id===generation&&active()){paintedSport="";paintedDetails=false;recent.hidden=true;recentRows=null;scope.replaceChildren();detailBody.replaceChildren();count.textContent="Results unavailable. ";count.append(btn("Retry",()=>drawResults(false,true)));}}
 }
 resultsDisclosure.addEventListener("toggle",()=>{if(resultsDisclosure.open&&paintedSport!==league.value)drawResults();});
 diagnostics.addEventListener("toggle",()=>{if(diagnostics.open&&!paintedDetails)drawResults();});
 league.addEventListener("change",()=>drawResults(true));
 if(simple){
  // One sport control drives every destination. Results still load lazily.
  const syncSport=()=>{const next=source()?.league;if(["NBA","NFL"].includes(next)&&league.value!==next){league.value=next;if(resultsDisclosure.open&&active())drawResults(true);}};
  league.closest("label").hidden=true;
  document.addEventListener("ds5:data-updated",syncSport);
  window.DS5ResultsView={open:()=>{syncSport();resultsDisclosure.open=true;},refresh:()=>{syncSport();if(resultsDisclosure.open)drawResults(false,true);}};
 }
 const updateOpen=()=>{if(resultsDisclosure.open&&!document.hidden&&results.getClientRects().length)drawResults(false,true);};
 setInterval(updateOpen,60000);
 document.addEventListener("visibilitychange",updateOpen);
 document.addEventListener("ds5:view-changed",()=>{if(resultsDisclosure.open&&active())drawResults(false,true);});
 for(const el of [market,from,to])el.addEventListener("change",()=>drawResults());
 const oldGrade=lower.querySelector("#ds5-grade-rate")?.closest("section")?.querySelector("button");
 const reveal=()=>{resultsDisclosure.open=true;results.scrollIntoView({block:"start"});resultsDisclosure.querySelector("summary").focus();};
 if(oldGrade&&!simple){const copy=oldGrade.cloneNode(true);copy.textContent="Explore results";copy.setAttribute("aria-label","Explore published grading results");oldGrade.replaceWith(copy);copy.addEventListener("click",reveal);}
 const nav=[...document.querySelectorAll(".ds5-side-nav button")].find(b=>b.textContent.includes("Grading & Results"));
 if(nav&&!simple)nav.addEventListener("click",e=>{e.stopImmediatePropagation();window.DamesUnifiedUI?.open("player");reveal();},true);
 const show=h("details");show.append(h("summary","Open watchlist and games"),h("p","Saved on this browser only. No account sync, emails or push alerts."));
 const games=select([["","Select a game"]]);
 const controls=h("div");controls.className="ds5-extra-filters";controls.append(field("Game",games));
 const actions=h("div"),gameDetail=h("div"),items=h("ul"),notice=h("p");
 notice.setAttribute("role","status");
 show.append(controls,actions,gameDetail,h("h3","Saved players and games"),items,notice);watch.append(show);
 let lastSport="", requestedGame=null,modelOnlyArchive=null,modelOnlyState="";
 function loadModelOnly(){
  if(modelOnlyState==="loading")return;
  modelOnlyState="loading";
  // The same public archive the homepage already uses; no provider request.
  fetch(new URL("ai_no_line_pregame_archive.json",pubRoot),{cache:"no-store",signal:AbortSignal.timeout(12000)})
   .then(r=>{if(!r.ok)throw Error("Unavailable");return r.json();})
   .then(data=>{
    if(data?.status!=="IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE"||!Array.isArray(data.predictions))throw Error("Invalid published archive");
    modelOnlyArchive=data;modelOnlyState="ready";updateWatch();
   })
   .catch(()=>{modelOnlyState="unavailable";updateWatch();});
 }
 function updateWatch(){
  if(!show.open)return;
  const s=source();if(!s||!["NBA","NFL"].includes(s.league)){gameDetail.textContent="Published slate unavailable.";return;}
  const sport=s.league, oldGame=requestedGame?.sport===sport?requestedGame.id:lastSport===sport?games.value:"";lastSport=sport;
  if(requestedGame?.sport===sport&&s.games?.some(g=>String(g.id)===requestedGame.id)) requestedGame=null;
  const now=Date.now(), prior=now-36*3600000, future=now+7*86400000;
  const options=(s.games||[]).filter(g=>g.id&&Number.isFinite(date(g.start))&&(String(g.id)===oldGame||
   state.games[listKey(sport,g.id)]||(date(g.start)>=prior&&date(g.start)<=future))).sort((a,b)=>date(a.start)-date(b.start));
  const label=g=>g.away+" @ "+g.home+" · "+dateET(g.start);
  games.replaceChildren(...select([["","Select a game"],...options.map(g=>[String(g.id),label(g)])]).children);
  if(options.some(g=>String(g.id)===oldGame)) games.value=oldGame;
  const g=options.find(g=>String(g.id)===games.value);
  actions.replaceChildren();gameDetail.replaceChildren();
  if(g){
   const saved=!!state.games[listKey(sport,g.id)];
   actions.append(btn(saved?"Remove saved game":"Save game",()=>{toggle("games",sport,g.id,label(g));updateWatch();}));
   gameDetail.append(h("h3",label(g)));
   if(["live","final"].includes(g.state)&&validNumber(g.awayScore)&&validNumber(g.homeScore))
    gameDetail.append(h("p",(g.state==="live"?"Verified live":"Verified final")+": "+g.away+" "+g.awayScore+" · "+g.home+" "+g.homeScore));
   else gameDetail.append(h("p",date(g.start)>now?"Scheduled · scores not available before the game.":"No current verified score. Last data may be missing or stale."));
   let p=exactGameProjections(s,g), modelOnly=false;
   if(!p.length&&sport==="NBA"){
    if(!modelOnlyState)loadModelOnly();
    if(modelOnlyState==="loading")gameDetail.append(h("p","Checking published model-only forecasts…"));
    if(modelOnlyState==="unavailable"){
     gameDetail.append(h("p","Model-only forecast archive unavailable. No values inferred."),
      btn("Retry forecasts",()=>{loadModelOnly();updateWatch();}));
    }
    if(modelOnlyState==="ready"){
     const fallback=exactGameModelOnly(modelOnlyArchive,g,now,(row,game,time)=>window.DS5OfficialAvailability?.out(row,game,time)===true);
     p=fallback.rows;modelOnly=p.length>0;
     if(fallback.excluded)gameDetail.append(h("p","Officially Out: "+fallback.excluded+" model-only stat forecasts hidden for this game."));
    }
   }
   const table=h("ul");
   for(const row of p.slice(0,30)){
    const entry=h("li",row.player+" · "+row.stat+" projection "+Number(row.projection).toFixed(1)+
     (validNumber(row.line)?" · frozen standard line "+Number(row.line):""));
    if(row.playerId)entry.append(btn(state.players[listKey(sport,row.playerId)]?"Remove player":"Save player",()=>{
     toggle("players",sport,row.playerId,row.player);updateWatch();
    }));
    table.append(entry);
   }
   gameDetail.append(h("p",p.length?(modelOnly?"Published model-only pregame forecasts · no line or hit estimate":"Published pregame projections")+(p.length>30?" · first 30":"")+". Historical projections are not live updates.":"No published standard-line projections matched this exact game."),table);
  } else gameDetail.append(h("p",options.length?"Choose a game to see its schedule, verified score and published projections.":"No published games in the recent or upcoming slate."));
  const chosen=s.selectedPlayer;
  if(chosen){
   const player=(s.formPlayers||[]).find(x=>x.player===chosen&&x.player_id);
   const candidate=s.selectedPick?.player===chosen?s.selectedPick:null;
   const id=player?.player_id||candidate?.playerId;
   if(id) actions.append(btn((state.players[listKey(sport,id)]?"Remove ":"Save ")+chosen,()=>{toggle("players",sport,id,chosen);updateWatch();}));
  }
  items.replaceChildren();
  for(const bucket of ["players","games"])for(const e of Object.values(state[bucket])){
   const item=h("li",e.sport+" · "+e.label+" ");
   if(bucket==="games")item.append(btn("View "+e.label,()=>{
    if(e.sport===sport&&!options.some(g=>String(g.id)===e.id)){notice.textContent="This saved game is not in the currently published schedule.";return;}
    requestedGame=e;
    if(e.sport!==sport)[...document.querySelectorAll(".sport-nav button")].find(b=>b.textContent.trim()===e.sport)?.click();
    updateWatch();
   }));
   item.append(btn("Remove "+e.label,()=>{toggle(bucket,e.sport,e.id,e.label);updateWatch();}));
   items.append(item);
  }
  if(!items.children.length) items.append(h("li","Nothing saved on this browser yet."));
  notice.textContent=storageMessage;
 }
 show.addEventListener("toggle",updateWatch);games.addEventListener("change",updateWatch);
 document.addEventListener("ds5:data-updated",updateWatch);
}
// Interactive can precede the later deferred DS5 shell scripts.
if(document.readyState==="complete") install();
else document.addEventListener("DOMContentLoaded",install,{once:true});
})();
