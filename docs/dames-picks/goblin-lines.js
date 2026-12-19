/* Source-tagged alternate lines. The standard slate and its validation stay separate. */
((root)=>{
 "use strict";
 const SCHEMA="DAME_GOBLIN_CANDIDATES_V1",ZONE="America/New_York";
 const SPORTS=new Set(["NBA","NFL"]),SOURCES=new Set(["prizepicks_partner"]);
 const STATS={NBA:new Set(["PTS","REB","AST","PRA"]),NFL:new Set(["PASS_CMP","PASS_ATT","PASS_YDS","PASS_TD","PASS_INT","PASS_RUSH_YDS","RUSH_ATT","RUSH_YDS","RUSH_TD","REC","REC_YDS","REC_TD","RUSH_REC_YDS","ANY_TD","FPTS","TGT"])};
 const finite=x=>typeof x==="number"&&Number.isFinite(x),clean=x=>typeof x==="string"?x.trim():"";
 const id=x=>(typeof x==="string"||Number.isSafeInteger(x)&&x>0)&&String(x).trim()&&!/[\x00-\x1f]/.test(String(x))?String(x).trim():"";
 const norm=x=>clean(x).normalize("NFKD").toLowerCase().replace(/[^a-z0-9]/g,"");
 const stamp=x=>typeof x==="string"&&/(?:Z|[+-]\d\d:\d\d)$/i.test(x)?Date.parse(x):NaN;
 // Alternate offers expire independently of the longer saved standard NFL board.
 const ageLimit=sport=>30*60000;
 const nflLabels={PASS_YDS:"Pass Yards",PASS_ATT:"Pass Attempts",PASS_CMP:"Pass Completions",PASS_TD:"Pass TDs",
  PASS_INT:"INT",PASS_RUSH_YDS:"Pass+Rush Yds",RUSH_YDS:"Rush Yards",RUSH_ATT:"Rush Attempts",
  REC_YDS:"Receiving Yards",REC:"Receptions",TGT:"Rec Targets",RUSH_REC_YDS:"Rush+Rec Yds",
  ANY_TD:"Anytime TDs",FPTS:"Fantasy Score"};
 const sha=x=>typeof x==="string"&&/^[0-9a-f]{64}$/.test(x);
 function nflScopeReady(report,now){
  const s=report?.coverage?.NFL,e=report?.nfl_evaluation;
  return reportValid(report,now)&&s?.source==="existing_nfl_private_relay"&&
   ["observed","no_qualified_model_offers"].includes(s.status)&&
   e?.schema==="NFL_GOBLIN_PROSPECTIVE_EVALUATION_V1"&&e.validated===false&&e.automatic_wagers===false&&
   stamp(e.generated_at)===stamp(report.generated_at)&&stamp(s.checked_at)<=stamp(e.generated_at)&&
   now-stamp(s.checked_at)<ageLimit("NFL")&&Array.isArray(e.predictions)&&
   Number.isSafeInteger(s.eligible)&&s.eligible===e.predictions.length&&Array.isArray(s.verified_offers);
 }
 function nflCandidates(report,source,now){
  if(!nflScopeReady(report,now)||source?.league!=="NFL"||source.status!=="complete")return [];
  const s=report.coverage.NFL,e=report.nfl_evaluation;
  const offers=new Map(),conflicts=new Set();
  for(const o of s.verified_offers){
   const key=id(o?.provider_projection_id);
   if(!key)continue;
   if(offers.has(key)&&JSON.stringify(offers.get(key))!==JSON.stringify(o))conflicts.add(key);
   else offers.set(key,o);
  }
  const out=[];
  for(const p of e.predictions){
   if(!p||!sha(p.id)||!sha(p.artifact)||!sha(p.receipt_sha256)||p.validated!==false||
    !id(p.player_id)||!id(p.game_id)||!clean(p.player)||!clean(p.team)||!Object.hasOwn(nflLabels,p.stat)||
    !["More","Less"].includes(p.side)||!finite(p.line)||p.line<0||!finite(p.projection)||
    !finite(p.raw_estimate)||p.raw_estimate<.65||p.raw_estimate>1||
    !finite(p.push_probability)||p.push_probability<0||p.raw_estimate+p.push_probability>1+1e-8||
    !["NFL_MATCHUP_RESIDUAL_V2","NFL_MATCHUP_POISSON_V2","NFL_MATCHUP_DISTRIBUTION_V3"].includes(p.method))continue;
   const key=id(p.provider_projection_id),o=offers.get(key);
   const observed=stamp(p.observed_at),captured=stamp(p.captured_at),tip=stamp(p.start);
   if(!o||conflicts.has(key)||o.game_id!==p.game_id||o.player_id!==p.player_id||o.team!==p.team||
    o.stat!==p.stat||o.line!==p.line||o.receipt_sha256!==p.receipt_sha256||
    !Array.isArray(o.sides)||!o.sides.includes(p.side)||stamp(o.observed_at)!==observed||
    !(observed<=captured&&captured===stamp(s.checked_at)&&captured<=stamp(e.generated_at)&&
      now<tip&&tip-now>=120000&&now-observed<ageLimit("NFL")))continue;
   const games=source.games?.filter(g=>id(g.id)===id(p.game_id))||[];
   if(games.length!==1)continue;
   const g=games[0];
   if(g.state!=="scheduled"||stamp(g.start)!==tip||!clean(g.away_code)||!clean(g.home_code)||
    ![g.away_code,g.home_code].includes(p.team))continue;
   out.push({id:p.id,sport:"NFL",tier:"goblin",status:"eligible",source:"prizepicks_partner",
    game_id:p.game_id,fixture:g.away_code+" @ "+g.home_code,start:p.start,player_id:p.player_id,
    player:p.player,team:p.team,stat:p.stat,line:p.line,side:p.side,provider_projection_id:key,
    captured_at:p.captured_at,observed_at:p.observed_at,forecast_captured_at:p.captured_at,
    projection:p.projection,model_reference:p.artifact,receipt_sha256:p.receipt_sha256,
    probability:{value:p.raw_estimate,push:p.push_probability,method:p.method,calibrated:false,
     line:p.line,side:p.side,model_reference:p.artifact,reference:p.receipt_sha256}});
  }
  return out;
 }
 function nflResultSummary(report){
  const e=report?.nfl_evaluation,r=e?.deduplicated_results;
  const fields=["records","wins","losses","pushes","voids","pending","overdue","conflicting","games"];
  if(e?.schema!=="NFL_GOBLIN_PROSPECTIVE_EVALUATION_V1"||e.validated!==false||r?.validated!==false||
   !fields.every(k=>Number.isSafeInteger(r[k])&&r[k]>=0)||
   r.records!==r.wins+r.losses+r.pushes+r.voids+r.pending+r.overdue+r.conflicting||r.games>r.records)return null;
  return {...r,hit_rate:r.wins+r.losses?r.wins/(r.wins+r.losses):null};
 }
 const etDay=t=>{
  if(!finite(t))return "";
  const parts=new Intl.DateTimeFormat("en-CA",{timeZone:ZONE,year:"numeric",month:"2-digit",day:"2-digit"}).formatToParts(t);
  return ["year","month","day"].map(key=>parts.find(p=>p.type===key)?.value).join("-");
 };
 function reportValid(report,now=Date.now()){
  const generated=stamp(report?.generated_at);
  return report?.schema===SCHEMA&&Array.isArray(report.candidates)&&generated<=now&&now-generated<90*60000;
 }
 function probability(candidate){
  const p=candidate?.probability;
  return p&&finite(p.value)&&p.value>=0&&p.value<=1&&p.calibrated===false&&
   p.line===candidate.line&&p.side===candidate.side&&clean(p.method)&&clean(candidate.model_reference)&&
   p.model_reference===candidate.model_reference?p.value:null;
 }
 function fixtureMatches(fixture,game){
  const alias=x=>norm(x)==="laclippers"?"losangelesclippers":norm(x),parts=clean(fixture).split(" @ ").map(alias);
  return parts.length===2&&parts.every(Boolean)&&parts[0]!==parts[1]&&
   [game?.away_code,game?.away_name,game?.away].map(alias).includes(parts[0])&&
   [game?.home_code,game?.home_name,game?.home].map(alias).includes(parts[1]);
 }
 function draftRecord(candidate,source,now=Date.now()){
  const c=candidate,sport=c?.sport;
  if(!SPORTS.has(sport)||source?.league!==sport||source.status!=="complete"||!Array.isArray(source.games)||
   c.tier!=="goblin"||c.status!=="eligible"||!["More","Less"].includes(c.side)||!SOURCES.has(c.source)||
   !id(c.id)||!id(c.game_id)||!id(c.player_id)||!id(c.provider_projection_id)||!clean(c.player)||!clean(c.team)||
   !STATS[sport].has(c.stat)||!finite(c.line)||c.line<0)return null;
  const observed=stamp(c.observed_at),captured=stamp(c.captured_at),start=stamp(c.start);
  if(!(observed<=captured&&captured<=now&&now<start&&now-observed<ageLimit(sport)))return null;
  const matches=source.games.filter(g=>id(g?.id)===id(c.game_id));
  if(matches.length!==1)return null;
  const game=matches[0];
  if(stamp(game.start)!==start||game.state!=="scheduled"||!fixtureMatches(c.fixture,game)||
   ![game.away_code,game.home_code].includes(c.team))return null;
  const side=c.side==="More"?1:-1,estimate=probability(c),projection=finite(c.projection)?c.projection:null;
  const conditional=typeof c.probability?.conditional_on_playing==="boolean"?c.probability.conditional_on_playing:null;
  const forecast=stamp(c.forecast_captured_at)<=captured?c.forecast_captured_at:null;
  return {kind:"quote",marketTier:"goblin",goblinSide:side,goblinCandidateId:id(c.id),
   game:{...game},player:c.player,playerId:id(c.player_id),team:c.team,stat:c.stat,target:c.stat,market:c.stat,
   line:c.line,projection,estimate,estimateLabel:"Unvalidated estimate",
   estimateNote:estimate===null?"Exact-line estimate unavailable":
    "Unvalidated estimate for this exact line and direction"+(conditional===true?", conditional on the player playing":"")+".",
   signal:{text:"Goblin · "+c.side,side,color:"neutral"},sourceVerified:true,source:c.source,sourceIdentity:"prizepicks",
   quoteId:id(c.provider_projection_id),providerProjectionId:id(c.provider_projection_id),
   providerPlayerId:id(c.provider_player_id)||null,providerStart:c.start,capturedAt:c.captured_at,
   quoteObservedAt:c.observed_at,seen:observed,sourceCurrent:true,sourceAvailability:"observed",
   status:"Current Goblin line",researchOnly:true,rawQuote:c,standardLine:finite(c.standard_line)?c.standard_line:null,
   forecastCapturedAt:forecast,
   slipSelection:{schema:"DAMES_SELECTED_FORECAST_V1",source:"goblin_candidate",side,projection,estimate,
    label:"Unvalidated "+c.side+" estimate",conditional_on_playing:conditional,
    forecast_captured_at:forecast,model_reference:clean(c.model_reference)||null}};
 }
 function records(report,source,{day=null,now=Date.now()}={}){
  if(!reportValid(report,now))return [];
  const byId=new Map(),conflicts=new Set();
  const candidates=source?.league==="NFL"?nflCandidates(report,source,now):report.candidates;
  for(const c of candidates){
   const key=id(c?.id);if(!key)continue;
   if(byId.has(key)&&JSON.stringify(byId.get(key))!==JSON.stringify(c))conflicts.add(key);
   else byId.set(key,c);
  }
  return [...byId.entries()].filter(([key])=>!conflicts.has(key)).map(([,c])=>
   stamp(c.captured_at)<=stamp(report.generated_at)?draftRecord(c,source,now):null)
   .filter(r=>r&&(!day||etDay(stamp(r.game.start))===day))
   .map(r=>source.league==="NFL"?{...r,stat:nflLabels[r.target],market:nflLabels[r.target],
    book:"PrizePicks",captureLabel:"Captured"}:r)
   .sort((a,b)=>(b.estimate??-1)-(a.estimate??-1)||stamp(a.game.start)-stamp(b.game.start)||
    a.player.localeCompare(b.player)||a.stat.localeCompare(b.stat)||a.line-b.line||a.goblinSide-b.goblinSide);
 }
 function availabilityHold(record,sport,availability,now){
  if(sport==="NFL")return record?.rawQuote?.sport==="NFL"&&sha(record.rawQuote.receipt_sha256)&&
    now-stamp(record.rawQuote.observed_at)<ageLimit("NFL")?"":"NFL offer evidence needs refresh";
  if(sport!=="NBA")return "";
  try{
   if(availability?.fresh?.(now)!==true)return "Availability needs review";
   if(availability?.permits?.(record.playerId,record.team,record.game.start,now)!==true)return "Player availability needs review";
   return "";
  }catch{return "Availability needs review";}
 }
 function sameOffer(a,b){
  const key=r=>JSON.stringify([r?.marketTier,r?.goblinCandidateId,r?.game?.id,r?.game?.start,r?.playerId,
   r?.team,r?.stat,r?.line,r?.goblinSide,r?.providerProjectionId,r?.slipSelection]);
  return !!a&&!!b&&key(a)===key(b);
 }
 function boardDays(source,{day,rows=[],previousScopes=[]}={}){
  if(!SPORTS.has(source?.league))return [];
  const prefix="goblin:"+source.league+":";
  const games=Array.isArray(source.games)?source.games:[];
  const days=new Set([day,...games.map(g=>etDay(stamp(g?.start))),...rows.map(r=>etDay(stamp(r?.game?.start)))]);
  // Empty refreshed days must replace previously published boards, including
  // fixtures no longer in the schedule. Other sports keep their own evidence.
  for(const scope of previousScopes)if(typeof scope==="string"&&scope.startsWith(prefix))days.add(scope.slice(prefix.length));
  return [...days].filter(value=>typeof value==="string"&&/^\d{4}-\d{2}-\d{2}$/.test(value));
 }
 function combinedRows(report,source,{day=null,now=Date.now(),availability=null}={}){
  const p=report?.hit_rate_selection?.model_council?.prediction_view,scope=report?.coverage?.NBA;
  if(!reportValid(report,now)||source?.league!=="NBA"||source.status!=="complete"||
   p?.schema!=="DAMES_COMBINED_NBA_PREDICTIONS_V1"||p.mode!=="default_nba_predictions"||
   p.validated!==false||p.automatic_wagers!==false||!Array.isArray(p.predictions)||
   stamp(p.generated_at)!==stamp(report.generated_at)||scope?.status!=="observed"||
   !(stamp(scope.checked_at)<=now&&now-stamp(scope.checked_at)<ageLimit("NBA")))return [];
  const alternates=new Map(records(report,source,{now}).map(r=>[r.goblinCandidateId,r]));
  const baselines=report.hit_rate_selection?.current||[];
  if(!Array.isArray(baselines))return [];
  const accepted=new Map(),conflicts=new Set();
  for(const r of p.predictions){
   if(!r||!id(r.id)||!id(r.player_id)||!id(r.game_id)||!clean(r.player)||!clean(r.team)||
    !STATS.NBA.has(r.stat)||!["standard","goblin"].includes(r.tier)||!["More","Less"].includes(r.side)||
    r.source!=="prizepicks_partner"||!id(r.provider_projection_id)||r.validated!==false||
    !finite(r.line)||r.line<0||!finite(r.projection)||!finite(r.raw_estimate)||r.raw_estimate<.65||r.raw_estimate>1||
    !finite(r.rank_score)||r.rank_score<0||r.rank_score>r.raw_estimate+1e-10||
    !Number.isInteger(r.models_agree)||r.models_agree<4||r.models_agree>5)continue;
   const start=stamp(r.start),seen=stamp(r.observed_at),captured=stamp(r.captured_at);
   if(!(seen<=captured&&captured===stamp(scope.checked_at)&&captured<=stamp(report.generated_at)&&
      now<start&&now-seen<ageLimit("NBA"))||day&&etDay(start)!==day)continue;
   if(!(stamp(r.original_forecast_at)<=captured&&stamp(r.vector_forecast_at)<=captured))continue;
   const games=source.games?.filter(g=>id(g.id)===id(r.game_id))||[];
   if(games.length!==1||games[0].state!=="scheduled"||stamp(games[0].start)!==start||
      !fixtureMatches(r.fixture,games[0])||![games[0].away_code,games[0].home_code].includes(r.team))continue;
   if(availabilityHold({playerId:r.player_id,team:r.team,game:games[0]},"NBA",availability,now))continue;
   if(r.tier==="goblin"){
    const a=alternates.get(id(r.id));
    if(!a||a.playerId!==r.player_id||a.team!==r.team||a.stat!==r.stat||
     id(a.game.id)!==id(r.game_id)||a.line!==r.line||a.goblinSide!==(r.side==="More"?1:-1)||
     a.providerProjectionId!==id(r.provider_projection_id)||a.estimate!==r.raw_estimate||
     stamp(a.capturedAt)!==captured)continue;
   }else{
    const matching=baselines.filter(b=>b&&id(b.game_id)===id(r.game_id)&&id(b.player_id)===id(r.player_id)&&
      b.team===r.team&&b.stat===r.stat&&stamp(b.start)===start&&b.baseline_line===r.line&&
      b.baseline_side===r.side&&b.baseline_probability===r.raw_estimate&&stamp(b.observed_at)===seen);
    if(matching.length!==1)continue;
   }
   if(accepted.has(r.id)&&JSON.stringify(accepted.get(r.id))!==JSON.stringify(r))conflicts.add(r.id);
   else accepted.set(r.id,r);
  }
  return [...accepted.values()].filter(r=>!conflicts.has(r.id)).sort((a,b)=>
   b.rank_score-a.rank_score||Number(a.tier!=="standard")-Number(b.tier!=="standard")||a.id.localeCompare(b.id));
 }
 const api={SCHEMA,ageLimit,etDay,reportValid,probability,fixtureMatches,draftRecord,records,
  availabilityHold,sameOffer,boardDays,combinedRows,nflScopeReady,nflCandidates,nflResultSummary};
 if(typeof module==="object"&&module.exports)module.exports=api;
 const doc=root.document;if(!doc)return;
 const node=(tag,cls,text)=>{const el=doc.createElement(tag);if(cls)el.className=cls;if(text)el.textContent=text;return el;};
 const display=stat=>root.DamesToday?.displayMarket?.(stat)||({PTS:"Points",REB:"Rebounds",AST:"Assists",PRA:"PRA"}[stat]||stat);
 const state={report:null,busy:false,version:0};
 const boardSignatures=new Map();let queued=false;
 function schedule(){if(!queued){queued=true;queueMicrotask(()=>{queued=false;render();});}}
 function dailyRankReview(report,source){
  const host=doc.getElementById("app-results-research");
  if(!host)return;
  let section=doc.getElementById("hit-rate-daily-review");
  if(!section){section=node("section","goblin-lines");section.id="hit-rate-daily-review";host.append(section);}
  const d=report?.hit_rate_selection?.daily_ranks;
  section.hidden=source?.league!=="NBA"||d?.schema!=="DAMES_HIT_RATE_DAILY_V1"||d.research_only!==true||d.validated!==false;
  if(section.hidden)return;
  const fmt=r=>finite(r?.hit_rate)&&r.hit_rate>=0&&r.hit_rate<=1&&Number.isSafeInteger(r.wins)&&Number.isSafeInteger(r.losses)?
   (100*r.hit_rate).toFixed(1)+"% ("+r.wins+"/"+(r.wins+r.losses)+")":"No settled decisions";
  const title=node("h2","","Daily top 1 / 3 / 5 · Paper results");
  const note=node("p","goblin-lines-status","Frozen before the first NBA tip. One selection per player. Incomplete provider scope; no real-money recommendations.");
  const days=node("p","goblin-lines-status",(Number.isSafeInteger(d.frozen_days)?d.frozen_days:0)+" frozen slate days. Full-size cohorts only; short lists are not filled after games.");
  const rows=[1,3,5].map(k=>{
   const a=d.top?.[String(k)]?.standard,b=d.top?.[String(k)]?.combined;
   return node("p","goblin-lines-status","Top "+k+" · standard "+fmt(a)+" · combined "+fmt(b)+" · full days "+(a?.full_size_days??0)+"/"+(b?.full_size_days??0)+" (standard/combined)");
  });
  section.replaceChildren(title,note,days,...rows);
 }
 function paperReview(report,source,day,now){
  const host=doc.getElementById("app-results-research");
  if(!host)return;
  let section=doc.getElementById("hit-rate-paper-review");
  if(!section){section=node("section","goblin-lines");section.id="hit-rate-paper-review";host.append(section);}
  const p=report?.hit_rate_selection;
  section.hidden=source?.league!=="NBA"||p?.schema!=="DAMES_HIT_RATE_PAPER_V1";
  if(section.hidden)return;
  const rows=reportValid(report,now)&&Array.isArray(p.current)?p.current.filter(r=>
   r.selected&&etDay(stamp(r.start))===day&&stamp(r.start)>now&&stamp(r.observed_at)<=now&&now-stamp(r.observed_at)<30*60000&&
   source.games?.some(g=>String(g.id)===String(r.game_id)&&g.state==="scheduled"&&stamp(g.start)===stamp(r.start))&&
   root.DS5OfficialAvailability?.fresh?.(now)===true&&root.DS5OfficialAvailability?.permits?.(r.player_id,r.team,r.start,now)===true):[];
  const fmt=r=>finite(r?.hit_rate)?(100*r.hit_rate).toFixed(1)+"% ("+r.wins+"/"+(r.wins+r.losses)+")":"No settled decisions";
  const h=node("h2","","Hit-rate comparison · Paper test");
  const status=node("p","goblin-lines-status","Standard and Goblin lines use the same frozen model. No tier is automatically preferred. Unvalidated research only; not betting recommendations.");
  const performance=node("p","goblin-lines-status","Matched results: standard "+fmt(p.paired_baseline)+" · combined "+fmt(p.paired_selected)+". "+p.trials+" frozen trials · "+p.passes+" passes.");
  const count=node("p","goblin-lines-status",rows.length+" current research selections meeting the experimental 65% estimate threshold.");
  section.replaceChildren(h,status,performance,count);
 }
 function nflReview(report,source){
  const host=doc.getElementById("app-results-research");
  if(!host)return;
  let section=doc.getElementById("nfl-goblin-results");
  if(!section){section=node("section","goblin-lines");section.id="nfl-goblin-results";host.append(section);}
  const r=nflResultSummary(report);
  section.hidden=source?.league!=="NFL"||!r;
  if(section.hidden)return;
  const rate=r.hit_rate===null?"No settled decisions":(r.hit_rate*100).toFixed(1)+"% ("+r.wins+"/"+(r.wins+r.losses)+")";
  section.replaceChildren(node("h2","","NFL Goblin results"),
   node("p","goblin-lines-status",rate+" · "+r.records+" first player/market/game records · "+r.games+" games"),
   node("p","goblin-lines-status",r.pending+" pending · "+r.pushes+" pushes · "+r.voids+" voids · "+r.overdue+" overdue · "+r.conflicting+" conflicts"),
   node("p","goblin-lines-status","Original offered-side model forecasts. Not calibrated. No automatic entries."));
 }
 function render(){
  const now=Date.now(),source=root.DS5DashboardSource?.(),sport=source?.league||"",all=records(state.report,source,{now});
  const ready=reportValid(state.report,now)&&source?.status==="complete"&&SPORTS.has(sport)&&
   (sport!=="NFL"||nflScopeReady(state.report,now));
  nflReview(state.report,source);
  const day=doc.getElementById("app-day")?.value||etDay(now),
   days=boardDays(source,{day,rows:all,previousScopes:boardSignatures.keys()});
  paperReview(state.report,source,day,now);
  dailyRankReview(state.report,source);
  for(const key of days){
   const rows=all.filter(r=>etDay(stamp(r.game.start))===key),scope="goblin:"+sport+":"+key;
   const meta={scopeId:scope,day:key,marketTier:"goblin",generatedAt:state.report?.generated_at||null,authoritative:ready};
   const signature=JSON.stringify([rows,meta]);
   if(root.DamesSlipBuilder?.updateBoard&&boardSignatures.get(scope)!==signature){
    root.DamesSlipBuilder.updateBoard(rows,sport,meta);boardSignatures.set(scope,signature);
   }
  }

 }
 async function refresh(){
  if(state.busy)return;state.busy=true;
  try{
   const response=await root.fetch(new URL("../goblin_candidates.json",root.location.href),{cache:"no-store",signal:AbortSignal.timeout(10000)});
   if(!response.ok)throw Error("Alternate offer feed unavailable");
   const report=await response.json();
   if(report?.schema!==SCHEMA||!Array.isArray(report.candidates))throw Error("Invalid alternate offer feed");
   state.report=report;state.version++;
  }catch{state.report=null;state.version++;}finally{state.busy=false;render();
   doc.dispatchEvent(new CustomEvent("ds5:alternate-lines-updated"));
  }
 }
 root.DamesGoblinLines={...api,refresh,render,snapshot:()=>state.report,version:()=>state.version};
 function start(){
  render();refresh();
  for(const event of ["ds5:data-updated","ds5:market-cache-updated","ds5:roster-context-updated","ds5:availability-updated","ds5:view-changed"])
   doc.addEventListener(event,schedule);
  doc.addEventListener("dames:slip-changed",schedule);
  for(const event of ["input","change"])doc.addEventListener(event,e=>{
   if(["app-day","app-prop-search","app-stat-filter","app-game-filter"].includes(e.target?.id))schedule();
  });
  doc.addEventListener("click",e=>{if(e.target?.closest?.(".simple-clear-filters"))schedule();});

  doc.addEventListener("visibilitychange",()=>{if(!doc.hidden){render();refresh();}});
  setInterval(()=>{if(!doc.hidden){render();refresh();}},60000);
 }
 if(doc.readyState==="loading")doc.addEventListener("DOMContentLoaded",start,{once:true});else start();
})(typeof window!=="undefined"?window:globalThis);
