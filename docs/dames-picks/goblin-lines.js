/* Source-tagged alternate lines. The standard slate and its validation stay separate. */
((root)=>{
 "use strict";
 const SCHEMA="DAME_GOBLIN_CANDIDATES_V1",STORAGE_KEY="dames.line-preference.v2",ZONE="America/New_York";
 const SPORTS=new Set(["NBA","NFL"]),SOURCES=new Set(["prizepicks_partner"]);
 const STATS={NBA:new Set(["PTS","REB","AST","PRA"]),NFL:new Set(["PASS_CMP","PASS_ATT","PASS_YDS","PASS_TD","PASS_INT","PASS_RUSH_YDS","RUSH_ATT","RUSH_YDS","RUSH_TD","REC","REC_YDS","REC_TD","RUSH_REC_YDS","ANY_TD","FPTS","TGT"])};
 const finite=x=>typeof x==="number"&&Number.isFinite(x),clean=x=>typeof x==="string"?x.trim():"";
 const id=x=>(typeof x==="string"||Number.isSafeInteger(x)&&x>0)&&String(x).trim()&&!/[\x00-\x1f]/.test(String(x))?String(x).trim():"";
 const norm=x=>clean(x).normalize("NFKD").toLowerCase().replace(/[^a-z0-9]/g,"");
 const stamp=x=>typeof x==="string"&&/(?:Z|[+-]\d\d:\d\d)$/i.test(x)?Date.parse(x):NaN;
 const ageLimit=sport=>sport==="NBA"?30*60000:12*3600000;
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
  for(const c of report.candidates){
   const key=id(c?.id);if(!key)continue;
   if(byId.has(key)&&JSON.stringify(byId.get(key))!==JSON.stringify(c))conflicts.add(key);
   else byId.set(key,c);
  }
  return [...byId.entries()].filter(([key])=>!conflicts.has(key)).map(([,c])=>
   stamp(c.captured_at)<=stamp(report.generated_at)?draftRecord(c,source,now):null)
   .filter(r=>r&&(!day||etDay(stamp(r.game.start))===day))
   .sort((a,b)=>(b.estimate??-1)-(a.estimate??-1)||stamp(a.game.start)-stamp(b.game.start)||
    a.player.localeCompare(b.player)||a.stat.localeCompare(b.stat)||a.line-b.line||a.goblinSide-b.goblinSide);
 }
 function preferred(storage){try{return storage?.getItem(STORAGE_KEY)==="goblin";}catch{return false;}}
 function savePreference(storage,enabled){try{storage?.setItem(STORAGE_KEY,enabled?"goblin":"standard");return true;}catch{return false;}}
 function statusText({enabled=true,ready=false,count=0,filtered=false,sport=""}={}){
  if(!enabled)return "Standard lines remain available. Turn on the Goblin browser to inspect alternate offers.";
  if(!ready)return "Current Goblin lines are unavailable. Standard lines remain available below.";
  if(!count)return filtered?"No current Goblins match these filters. Standard lines remain available below.":
   "No current "+(sport?sport+" ":"")+"Goblins available. Standard lines remain available below.";
  return count+" current Goblin "+(count===1?"line":"lines")+" · Lower payouts; check the exact entry payout in PrizePicks.";
 }
 function availabilityHold(record,sport,availability,now){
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
 const api={SCHEMA,STORAGE_KEY,ageLimit,etDay,reportValid,probability,fixtureMatches,draftRecord,records,
  preferred,savePreference,statusText,availabilityHold,sameOffer,boardDays,combinedRows};
 if(typeof module==="object"&&module.exports)module.exports=api;
 const doc=root.document;if(!doc)return;
 const node=(tag,cls,text)=>{const el=doc.createElement(tag);if(cls)el.className=cls;if(text)el.textContent=text;return el;};
 const display=stat=>root.DamesToday?.displayMarket?.(stat)||({PTS:"Points",REB:"Rebounds",AST:"Assists",PRA:"PRA"}[stat]||stat);
 let storage;try{storage=root.localStorage;}catch{}
 const state={report:null,enabled:preferred(storage),busy:false,notice:"",version:0};
 const mounted=new Map(),boardSignatures=new Map();let queued=false;
 function schedule(){if(!queued){queued=true;queueMicrotask(()=>{queued=false;render();});}}
 function mount(kind,host,before=null){
  if(!host||mounted.has(kind))return;
  const section=node("section","goblin-lines"),heading=node("div","goblin-lines-heading"),title=node("h2","","Goblin lines");
  section.id="goblin-lines-"+kind;title.id=section.id+"-title";section.setAttribute("aria-labelledby",title.id);
  const toggle=node("button","goblin-preference","Prefer Goblins");toggle.type="button";
  toggle.setAttribute("role","switch");toggle.setAttribute("aria-label","Prefer Goblin lines");
  toggle.addEventListener("click",()=>{state.enabled=!state.enabled;savePreference(storage,state.enabled);state.notice="";render();});
  heading.append(title,toggle);
  const status=node("p","goblin-lines-status"),list=node("div","goblin-lines-grid"),more=node("button","goblin-lines-more","Show more Goblins"),notice=node("p","goblin-lines-notice");
  status.setAttribute("role","status");notice.setAttribute("role","status");more.type="button";
  const view={kind,section,toggle,status,list,more,notice,limit:6,last:"",scope:""};
  more.addEventListener("click",()=>{view.limit+=6;render();});
  section.append(heading,status,list,more,notice);host.insertBefore(section,before);mounted.set(kind,view);
 }
 function card(record,league){
  const el=node("article","goblin-line-card"),top=node("div","goblin-line-heading"),side=record.goblinSide===1?"More":"Less";
  const name=node("h3"),open=node("button","goblin-player-open",record.player);open.type="button";
  open.setAttribute("aria-label","View "+record.player+" player details");
  open.addEventListener("click",()=>root.DamesSimpleApp?.selectPlayer?.(record.player,record.stat,record.playerId,record.team,String(record.game.id)));
  name.append(open);top.append(name,node("span","goblin-line-badge","Goblin"));el.append(top);
  el.append(node("p","goblin-line-contract",side+" "+record.line+" "+display(record.stat)));
  const clock=new Intl.DateTimeFormat("en-US",{timeZone:ZONE,weekday:"short",hour:"numeric",minute:"2-digit"});
  el.append(node("p","goblin-line-context",record.game.away_code+" @ "+record.game.home_code+" · "+clock.format(stamp(record.game.start))+" ET"));
  const probabilityText=finite(record.estimate)?(record.estimate*100).toFixed(0)+"% · Unvalidated "+side+" estimate":"Exact-line estimate unavailable";
  el.append(node("p","goblin-line-estimate",probabilityText));
  if(record.slipSelection.conditional_on_playing===true&&finite(record.estimate))
   el.append(node("p","goblin-line-context","Conditional on the player playing"));
  if(finite(record.standardLine)&&(record.goblinSide===1?record.line<record.standardLine:record.line>record.standardLine))
   el.append(node("p","goblin-line-context","Standard line: "+record.standardLine+" · Easier "+side.toLowerCase()+" threshold"));
  const builder=root.DamesSlipBuilder,now=Date.now(),hold=availabilityHold(record,league,root.DS5OfficialAvailability,now);
  const selected=builder?.contains?.(record,league)===true,button=node("button","goblin-line-add",selected?"Added":hold||"+ Add to Slip");
  button.type="button";button.disabled=selected||!!hold||typeof builder?.add!=="function";
  button.setAttribute("aria-pressed",String(selected));button.setAttribute("aria-label","Add "+record.player+" "+side+" "+record.line+" "+display(record.stat)+" Goblin to Slip");
  button.addEventListener("click",()=>{
   const source=root.DS5DashboardSource?.(),at=Date.now();
   const current=records(state.report,source,{now:at}).find(r=>r.goblinCandidateId===record.goblinCandidateId);
   const pause=!current?"This Goblin line is no longer current.":!sameOffer(current,record)?
    "This Goblin line or estimate changed. Review the refreshed card before adding it.":availabilityHold(current,league,root.DS5OfficialAvailability,at);
   if(!current||pause){state.notice=pause;render();return;}
   const result=root.DamesSlipBuilder?.add?.(current,league);
   state.notice=result?.ok?"Added "+current.player+" · "+side+" "+current.line+" "+display(current.stat)+" Goblin to Slip.":result?.reason||"Slip builder is loading.";
   render();
  });
  el.append(button);return el;
 }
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
 function primaryPredictions(report,source,day,now){
  const host=doc.getElementById("goblin-lines-today");
  if(!host)return;
  let section=doc.getElementById("combined-model-predictions");
  if(!section){section=node("section","goblin-lines");section.id="combined-model-predictions";host.before(section);}
  section.hidden=source?.league!=="NBA";
  if(section.hidden)return;
  const rows=combinedRows(report,source,{day,now,availability:root.DS5OfficialAvailability});
  const distinct=new Set(),top=[];
  for(const r of rows){if(distinct.has(r.player_id))continue;distinct.add(r.player_id);top.push(r);if(top.length===5)break;}
  const title=node("h2","","Combined model predictions");
  const status=node("p","goblin-lines-status",rows.length?
    rows.length+" current predictions · Standard + Goblin · "+top.length+" top players":
    "No current combined predictions meet the evidence checks. Pass; no forced picks.");
  const note=node("p","goblin-lines-status","Five-model agreement and historical learning when supported. Ranking score is not a hit probability. Estimates are not yet validated.");
  const list=node("div","goblin-lines-grid");
  for(const r of top){
   const el=node("article","goblin-line-card combined-model-card"),header=node("div","goblin-line-heading"),
    name=node("h3"),open=node("button","goblin-player-open",r.player);
   open.type="button";open.setAttribute("aria-label","View "+r.player+" player details");
   open.addEventListener("click",()=>root.DamesSimpleApp?.selectPlayer?.(r.player,r.stat,r.player_id,r.team,String(r.game_id)));
   name.append(open);header.append(name,node("span","goblin-line-badge",r.tier==="goblin"?"Goblin":"Standard"));
   el.append(header,node("p","goblin-line-contract",r.side+" "+r.line+" "+display(r.stat)),
    node("p","goblin-line-context",r.models_agree+"/5 models agree · Rank "+r.rank_score.toFixed(2)),
    node("p","goblin-line-estimate",(100*r.raw_estimate).toFixed(0)+"% raw estimate · Not yet validated"),
    node("p","goblin-line-context","Combined projection "+r.projection.toFixed(1)+
      (finite(r.learned_win_mass)?" · Historical correction available":" · Historical correction pending")));
   list.append(el);
  }
  section.replaceChildren(title,status,note,list);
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
 function render(){
  const today=doc.getElementById("app-today"),standard=doc.getElementById("app-props-list");
  if(today&&standard?.parentNode===today)mount("today",today,standard);
  const player=doc.getElementById("app-player-detail");if(player)mount("player",player,player.firstChild);
  const now=Date.now(),source=root.DS5DashboardSource?.(),sport=source?.league||"",all=records(state.report,source,{now});
  const ready=reportValid(state.report,now)&&source?.status==="complete"&&SPORTS.has(sport);
  const day=doc.getElementById("app-day")?.value||etDay(now),
   days=boardDays(source,{day,rows:all,previousScopes:boardSignatures.keys()});
  primaryPredictions(state.report,source,day,now);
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
  for(const view of mounted.values()){
   const isPlayer=view.kind==="player",selected=clean(source?.selectedPlayer);
   view.section.hidden=!SPORTS.has(sport)||isPlayer&&!selected;
   const query=isPlayer?"":norm(doc.getElementById("app-prop-search")?.value||""),
    stat=isPlayer?"":doc.getElementById("app-stat-filter")?.value||"",game=isPlayer?"":doc.getElementById("app-game-filter")?.value||"";
   const scope=JSON.stringify([sport,isPlayer?selected:day,query,stat,game]);
   if(view.scope!==scope){view.scope=scope;view.limit=6;}
   const rows=all.filter(r=>(isPlayer?norm(r.player)===norm(selected):etDay(stamp(r.game.start))===day)&&
    (!query||norm(r.player).includes(query))&&(!stat||r.stat===stat)&&(!game||String(r.game.id)===game));
   const shown=state.enabled?rows.slice(0,view.limit):[],signature=JSON.stringify([shown,
    shown.map(r=>[root.DamesSlipBuilder?.contains?.(r,sport),availabilityHold(r,sport,root.DS5OfficialAvailability,now)]),typeof root.DamesSlipBuilder?.add]);
   view.toggle.setAttribute("aria-checked",String(state.enabled));
   view.status.textContent=statusText({enabled:state.enabled,ready,count:rows.length,filtered:!!(query||stat||game),sport});
   if(view.last!==signature){view.last=signature;view.list.replaceChildren(...shown.map(r=>card(r,sport)));}
   view.more.hidden=!state.enabled||rows.length<=view.limit;
   view.notice.hidden=!state.notice;view.notice.textContent=state.notice;
  }
 }
 async function refresh(){
  if(state.busy)return;state.busy=true;
  try{
   const response=await root.fetch(new URL("../goblin_candidates.json",root.location.href),{cache:"no-store",signal:AbortSignal.timeout(10000)});
   if(response.ok){const report=await response.json();if(report?.schema===SCHEMA&&Array.isArray(report.candidates)){state.report=report;state.version++;}}
  }catch{}finally{state.busy=false;render();}
 }
 root.DamesGoblinLines={...api,refresh,render,snapshot:()=>state.report,version:()=>state.version};
 function start(){
  render();refresh();
  for(const event of ["ds5:data-updated","ds5:market-cache-updated","ds5:roster-context-updated","ds5:availability-updated","ds5:view-changed"])
   doc.addEventListener(event,schedule);
  doc.addEventListener("dames:slip-changed",()=>{state.notice="";schedule();});
  for(const event of ["input","change"])doc.addEventListener(event,e=>{
   if(["app-day","app-prop-search","app-stat-filter","app-game-filter"].includes(e.target?.id))schedule();
  });
  doc.addEventListener("click",e=>{if(e.target?.closest?.(".simple-clear-filters"))schedule();});
  root.addEventListener("storage",e=>{if(e.key===STORAGE_KEY){state.enabled=preferred(storage);schedule();}});
  doc.addEventListener("visibilitychange",()=>{if(!doc.hidden){render();refresh();}});
  setInterval(()=>{if(!doc.hidden){render();refresh();}},60000);
 }
 if(doc.readyState==="loading")doc.addEventListener("DOMContentLoaded",start,{once:true});else start();
})(typeof window!=="undefined"?window:globalThis);
