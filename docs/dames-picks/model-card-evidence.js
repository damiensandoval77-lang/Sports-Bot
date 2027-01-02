/* Exact frozen comparisons for display only. This module never promotes picks or grades. */
((root)=>{
 "use strict";
 const method="CHRONOLOGICAL_VALIDATION_EMPIRICAL_RESIDUALS_UNCALIBRATED";
 const conditionalMethod="CHRONOLOGICAL_PROJECTION_BIN_EMPIRICAL_RESIDUALS_UNCALIBRATED";
 const stats={player_points:"PTS",player_rebounds:"REB",player_assists:"AST",player_points_rebounds_assists:"PRA"};
 const t=x=>Date.parse(x||""),finite=x=>typeof x==="number"&&Number.isFinite(x);
 const norm=x=>String(x||"").normalize("NFKD").toLowerCase().replace(/[^a-z0-9]/g,"");
 const team=x=>norm(x)==="laclippers"?"losangelesclippers":norm(x);
 const pair=x=>typeof x==="string"?x.split(" @ ").map(team):[];
 const samePair=(a,b)=>{const aa=pair(a),bb=pair(b);return aa.length===2&&aa[0]&&aa[1]&&aa[0]!==aa[1]&&aa[0]===bb[0]&&aa[1]===bb[1];};
 const sha=x=>typeof x==="string"&&/^[a-f0-9]{64}$/.test(x);
 function validConditioning(c,n,projection){
  if(!c||typeof c!=="object"||Array.isArray(c)||c.schema!=="MODEL_PROJECTION_QUARTILES_V1"||
   c.feature!=="model_projection"||c.boundary_rule!=="lower_inclusive_upper_exclusive"||
   !Number.isInteger(c.bin_index)||c.bin_index<0||c.bin_index>3||
   !Array.isArray(c.cuts)||c.cuts.length!==3||!c.cuts.every(finite)||
   !(0<c.cuts[0]&&c.cuts[0]<c.cuts[1]&&c.cuts[1]<c.cuts[2])||
   !Array.isArray(c.bin_sample_sizes)||c.bin_sample_sizes.length!==4||
   !c.bin_sample_sizes.every(v=>Number.isInteger(v)&&v>=1000)||
   !Number.isInteger(c.population_sample_size)||
   c.bin_sample_sizes.reduce((total,v)=>total+v,0)!==c.population_sample_size||
   !sha(c.parent_reference_id)||!sha(c.selection_evidence_sha256))return false;
  const lower=c.bin_index===0?0:c.cuts[c.bin_index-1],upper=c.bin_index<3?c.cuts[c.bin_index]:null;
  return finite(c.lower)&&c.lower===lower&&c.upper===upper&&Number.isInteger(n)&&
   c.bin_sample_sizes[c.bin_index]===n&&finite(projection)&&projection>=lower&&
   (upper===null||projection<upper);
 }
 let rosterDepartures=[],rosterState=root.document?"loading":"ready",rosterPromise=null,rosterChecked=0;
 const aware=x=>typeof x==="string"&&/T.*(?:Z|[+-]\d{2}:\d{2})$/.test(x)&&Number.isFinite(t(x));
 function validDeparture(r,now){
  if(!r||r.status!=="OFFICIAL_TRADE_VERIFIED"||typeof r.player_id!=="string"||!/^\d+$/.test(r.player_id)||
   typeof r.player!=="string"||!r.player.trim()||![r.departed_team,r.destination_team].every(x=>typeof x==="string"&&/^[A-Z]{3}$/.test(x))||
   r.departed_team===r.destination_team||!aware(r.effective_at)||!aware(r.observed_at)||!(t(r.effective_at)<=t(r.observed_at)&&t(r.observed_at)<=now)||
   !Array.isArray(r.sources)||!r.sources.every(x=>typeof x==="string"))return false;
  const releases=new Set(r.sources.map(x=>/^https:\/\/www\.nba\.com\/([a-z0-9-]+)\/news\/[^?#\s]+$/.exec(x)?.[1]).filter(Boolean));
  return releases.size>=2&&r.sources.some(x=>new RegExp("^https://www\\.nba\\.com/player/"+r.player_id+"/[a-z0-9-]+$").test(x));
 }
 function departedBefore(playerId,teamCode,start,reports,now=Date.now()){
  if(!Number.isFinite(t(start)))return false;
  const moves=(reports||[]).flatMap(report=>Array.isArray(report?.roster_departures)?report.roster_departures:[]).filter(r=>
   validDeparture(r,now)&&String(playerId)===r.player_id&&t(r.effective_at)<=t(start));
  if(!moves.length)return false;
  const latest=Math.max(...moves.map(r=>t(r.effective_at))),destinations=new Set(moves.filter(r=>t(r.effective_at)===latest).map(r=>r.destination_team));
  if(destinations.size===1&&destinations.has(teamCode))return false;
  return moves.some(r=>r.departed_team===teamCode)||(destinations.size>1&&destinations.has(teamCode));
 }
 function setRosterDepartures(report,now=Date.now()){
  if(!Array.isArray(report?.roster_departures))return;
  const key=r=>JSON.stringify([r.player_id,r.departed_team,r.destination_team,r.effective_at]);
  const rows=new Map(rosterDepartures.map(r=>[key(r),r]));
  for(const r of report.roster_departures)if(validDeparture(r,now))rows.set(key(r),r);
  rosterDepartures=[...rows.values()];
 }
 async function loadRoster(force=false){
  if(!root.document)return;
  if(rosterPromise)return rosterPromise;
  if(!force&&rosterState==="ready"&&Date.now()-rosterChecked<60000)return;
  rosterPromise=(async()=>{
   try{
    const response=await fetch(new URL("../verified_nba_roster_departures.json",root.location.href),
      {cache:"no-store",signal:AbortSignal.timeout(12000)});
    if(!response.ok)throw Error("Roster evidence unavailable");
    const report=await response.json();
    if(report?.status!=="OFFICIAL_NBA_ROSTER_DEPARTURES_VERIFIED"||!Array.isArray(report.roster_departures))throw Error("Invalid roster evidence");
    setRosterDepartures(report);rosterState="ready";rosterChecked=Date.now();
   }catch(_){if(rosterState!=="ready")rosterState="unavailable";}
   finally{rosterPromise=null;root.document.dispatchEvent(new Event("ds5:roster-context-updated"));}
  })();
  return rosterPromise;
 }
 const verifiedAliases=new Map(Object.entries({
  "paulreedjr": {"player_id":"1630194","player":"Paul Reed","team":"DET","observed_at":"2026-12-23T21:52:36+00:00","sources":["https://www.nba.com/player/1630194/paul-reed","https://www.nba.com/pistons/player/1630194/paul_reed"]},
  "christianandersonjr": {"player_id": "1643515", "player": "Christian Anderson", "team": "CHA", "observed_at": "2026-12-16T19:07:02.865000+00:00", "sources": ["https://www.nba.com/player/1643515", "https://www.nba.com/hornets/news/hornets-select-christian-anderson-jr-18th-overall-in-2026-nba-draft"]},
  "robertwilliams": {
    "player_id":"1629057", "player":"Robert Williams III", "team":"POR",
    "observed_at":"2026-12-15T23:21:38+00:00",
    "sources":["https://www.nba.com/player/1629057",
      "https://www.nba.com/blazers/news/portland-trail-blazers-sign-robert-williams-iii-to-multi-year-contract-extension"]
  },
  "derrickjones": {
    "player_id": "1627884",
    "player": "Derrick Jones Jr.",
    "team": "LAC",
    "observed_at": "2026-12-14T00:16:31+00:00",
    "sources": [
      "https://www.nba.com/player/1627884/derrick-jones-jr",
      "https://www.nba.com/clippers/player/1627884/derrick-jones-jr"
    ]
  },
  "herbjones": {
    "player_id": "1630529",
    "player": "Herbert Jones",
    "team": "NOP",
    "observed_at": "2026-12-15T02:29:00+00:00",
    "sources": [
      "https://www.nba.com/player/1630529",
      "https://www.nba.com/player/1630529/herbert_jones"
    ]
  },
  "bobbyportis": {
    "player_id": "1626171",
    "player": "Bobby Portis Jr.",
    "team": "MIA",
    "observed_at": "2026-12-15T02:29:00+00:00",
    "sources": [
      "https://www.nba.com/player/1626171",
      "https://www.nba.com/player/1626171/bobby-portis"
    ]
  }
}));
 function identity(q,x){
  if(x.identity_method==="UNIQUE_EXACT_FULL_NAME_TEAM_FIXTURE_STAT")return norm(q.player)===norm(x.forecast_player);
  const a=x.identity_alias,label=norm(q.player),ref=verifiedAliases.get(label);
  if(label==="paulreedjr"&&q.source!=="the_odds_api")return false;
  if(label==="christianandersonjr"&&(q.provider_player_id!=="363581"||q.provider_team!=="CHA"))return false;
  return x.identity_method==="EXPLICIT_OFFICIAL_PLAYER_ALIAS"&&!!ref&&
   norm(x.forecast_player)===norm(ref.player)&&x.player_id===ref.player_id&&x.team===ref.team&&
   a?.player_id===ref.player_id&&a.team===ref.team&&a.player===ref.player&&
   t(a.observed_at)===t(ref.observed_at)&&t(a.observed_at)<=t(x.attached_at)&&
   (t(a.observed_at)<=t(q.captured_at)||(x.probability===null&&
     (label==="derrickjones"||reviewedBeforeTip(q,x))))&&
   Array.isArray(a.sources)&&a.sources.length===ref.sources.length&&ref.sources.every((url,i)=>a.sources[i]===url);
 }
 let reviews=null;
 async function loadReviews(){
  if(reviews)return;
  try{
   const response=await fetch(new URL("../nba/reviewed_prequote_forecasts.json",root.location.href),
    {cache:"no-store",signal:AbortSignal.timeout(6000)});
   if(response.ok)reviews=await response.json();
  }catch(_){/* A missing review withholds only that comparison. */}
 }
 function reviewedBeforeTip(q,x){
  const r=x.prequote_review;
  if(!r||!sha(r.source_sha256)||!Array.isArray(reviews?.forecasts)||
   
   !(t(x.attached_at)<t(q.event_start)&&t(x.availability?.observed_at)<=t(q.captured_at)))return false;
  const matches=reviews.forecasts.filter(row=>row.source_sha256===r.source_sha256);
  const row=matches[0],p=row?.prediction;
  return matches.length===1&&!!p&&!!row.quote&&
   r.source_commit===(row.source_commit??reviews.source_commit)&&r.quote_commit===(row.quote_commit??reviews.quote_commit)&&Object.keys(q).length===Object.keys(row.quote).length+1&&
   Object.entries(row.quote).every(([k,v])=>q[k]===v)&&p.captured_at===x.forecast_captured_at&&
   p.player===x.forecast_player&&p.start===x.forecast_start&&p.game===x.forecast_game&&
   ["player_id","team","stat","projection","model_reference","error_reference_id"].every(k=>p[k]===x[k])&&
   ["status","observed_at","source"].every(k=>(row.availability??reviews.availability)?.[k]===x.availability[k]);
 }
 function lean(line,projection){
  if(!finite(line)||!finite(projection))return {text:"No projection",color:"neutral",side:null};
  if(Math.abs(projection-line)<=.25+1e-9)return {text:"Pass",color:"neutral",side:null};
  return projection>line?{text:"Over",color:"over",side:"MORE"}:{text:"Under",color:"under",side:"LESS"};
 }
 const note=(asOf,push)=>"Uncalibrated model estimate for the displayed side, conditional on the player playing. Frozen "+asOf+
  (push>0?"; "+(push*100).toFixed(1)+"% push chance is separate.":".");
 // Identity survives a pause in model display. Validate the whole attachment
 // before exposing even a player ID. Never group a bare quote by name.
 function partnerQuote(q,teams=null){
  const tip=t(q?.event_start),seen=t(q?.observed_at),lock=t(q?.provider_start_time);
  return q?.source==="prizepicks_partner"&&q.league==="NBA"&&q.bookmaker==="prizepicks"&&
   /^pp:[0-9]{1,16}$/.test(q.event_id)&&/^[0-9]{1,20}$/.test(q.provider_projection_id)&&
   /^[0-9]{1,20}$/.test(q.provider_player_id)&&q.odds_type==="standard"&&q.is_standard===true&&
   q.allowed_wager_types==="under_or_over"&&q.duration==="Full"&&q.is_promo===false&&
   /^[A-Z]{3}$/.test(q.provider_team)&&/^[A-Z]{3}$/.test(q.provider_opponent)&&q.provider_team!==q.provider_opponent&&
   (!teams||(teams.includes(q.provider_team)&&teams.includes(q.provider_opponent)))&&
   finite(q.line)&&q.line>=0&&q.line<200&&t(q.provider_updated_at)<=seen&&seen===t(q.captured_at)&&
   seen<tip&&tip<=lock&&lock-tip<=15*60000;
 }
 // A repeat source observation can confirm a price without replacing the
 // original quote, forecast or probability receipt. Replay the returned scope
 // independently; a checked-at label or saved-only list is not that proof.
 const lineContexts=new WeakMap(),scopeName="NBA league 7, single_stat=true, standard full-game single-player two-sided offers";
 const scopeMarkets={Points:"player_points",Rebounds:"player_rebounds",Assists:"player_assists","Pts+Rebs+Asts":"player_points_rebounds_assists"};
 const rowObject=x=>x!==null&&typeof x==="object"&&!Array.isArray(x);
 const sourceId=x=>typeof x==="string"&&/^[0-9]{1,20}$/.test(x);
 const count=x=>Number.isSafeInteger(x)&&x>=0;
 const contractKey=q=>JSON.stringify([q.canonical_game_id,t(q.event_start),q.event_id,q.provider_player_id,q.player,
  q.provider_team,q.provider_opponent,q.market_key,q.line]);
 const stableContract=q=>JSON.stringify([q.canonical_game_id,t(q.event_start),q.event_id,q.provider_player_id,q.market_key]);
 function scopeQuote(q,checked){
  if(!rowObject(q)||q.source!=="prizepicks_partner"||q.league!=="NBA"||q.bookmaker!=="prizepicks"||q.is_standard!==true||
   typeof q.canonical_game_id!=="string"||!/^(?:401\d{6}|002\d{7})$/.test(q.canonical_game_id)||
   typeof q.player!=="string"||!q.player.trim()||typeof q.raw_stat_type!=="string"||!q.raw_stat_type.length||
   q.raw_stat_type.length>100||q.raw_stat_type!==q.raw_stat_type.trim()||/[\x00-\x1f\x7f]/.test(q.raw_stat_type)||
   typeof q.matchup!=="string"||q.matchup.split(" @ ").length!==2||!samePair(q.matchup,q.matchup)||
   !finite(q.line)||q.line<0||q.player_identity_verified!==false||
   !["model_projection","hit_estimate","grade"].every(k=>Object.hasOwn(q,k)&&q[k]===null)||
   !sourceId(q.provider_projection_id)||!sourceId(q.provider_player_id)||
   !["provider_updated_at","observed_at","captured_at","event_start","provider_start_time"].every(k=>aware(q[k]))||
   !(t(q.observed_at)===t(q.captured_at)&&t(q.captured_at)<=checked&&checked<t(q.event_start))||
   q.market_key!==(scopeMarkets[q.raw_stat_type]||null))return false;
  // Unsupported single-stat rows are still part of the response accounting.
  const supported=q.market_key!==null;
  return partnerQuote({...q,line:supported?q.line:0})&&q.quote_only===!supported;
 }
 function lineContext(feed,now=Date.now()){
  try{
   const partner=feed?.partnerCoverage,receipt=partner?.raw_scope_receipt,checked=t(receipt?.checked_at);
   if(!rowObject(feed)||feed.status==="unavailable"||partner?.status!=="observed"||!rowObject(receipt)||
    receipt.schema!=="NBA_PARTNER_RETURNED_SCOPE_V1"||receipt.source_scope!==scopeName||
    ![receipt.checked_at,partner.checked_at,partner.last_success].every(aware)||
    !(checked<=now&&now-checked<=90*60000)||t(partner.checked_at)!==checked||t(partner.last_success)!==checked||
    !Number.isInteger(receipt.declared_pages)||receipt.declared_pages<1||receipt.declared_pages>6||
    partner.pages!==receipt.declared_pages||!count(partner.raw)||partner.raw!==receipt.returned_rows||
    !Array.isArray(receipt.page_counts)||receipt.page_counts.length!==receipt.declared_pages||
    !receipt.page_counts.every(count)||!count(receipt.returned_rows)||receipt.returned_rows>100000||
    receipt.page_counts.reduce((a,b)=>a+b,0)!==receipt.returned_rows||
    !Array.isArray(receipt.standard_rows)||!count(receipt.nonstandard_rows)||receipt.unclassified_rows!==0||
    receipt.standard_rows.length+receipt.nonstandard_rows!==receipt.returned_rows)return null;
   const declared=count(receipt.declared_total_count)&&receipt.declared_total_count===receipt.returned_rows;
   const observations=new Map();
   if(!declared){
    const pages=receipt.page_observations;
    if(receipt.declared_total_count!==null||!Array.isArray(pages)||pages.length!==receipt.declared_pages)return null;
    let previous=-Infinity;
    for(let i=0;i<pages.length;i++){
     const page=pages[i],seen=t(page?.observed_at),ids=page?.returned_projection_ids;
     if(!rowObject(page)||page.current_page!==i+1||page.total_pages!==receipt.declared_pages||
      page.declared_total_count!==null||!aware(page.observed_at)||!(seen<=checked&&checked-seen<=5*60000&&seen>=previous)||
      !Array.isArray(ids)||ids.length!==receipt.page_counts[i]||(pages.length>1&&!ids.length))return null;
     for(const id of ids){if(!sourceId(id)||observations.has(id))return null;observations.set(id,seen);}
     previous=seen;
    }
    if(previous!==checked||observations.size!==receipt.returned_rows)return null;
   }
   const ids=new Set(),stable=new Set(),contracts=new Map();
   for(const row of receipt.standard_rows){
    if(!rowObject(row)||!sourceId(row.provider_projection_id)||ids.has(row.provider_projection_id))return null;
    ids.add(row.provider_projection_id);
    if(!declared&&!observations.has(row.provider_projection_id))return null;
    const q=row.quote;
    if(q==null){
     if(!["ineligible_offer","other_market_or_tier","not_full_game_single_player"].includes(row.reason))return null;
     continue;
    }
    if(row.reason!=null||q.provider_projection_id!==row.provider_projection_id||!scopeQuote(q,checked)||
     (!declared&&(t(q.observed_at)!==observations.get(row.provider_projection_id)||t(q.captured_at)!==observations.get(row.provider_projection_id))))return null;
    if(q.market_key===null)continue;
    const key=stableContract(q);if(stable.has(key))return null;stable.add(key);
    contracts.set(contractKey(q),Object.freeze({observedAt:q.observed_at,capturedAt:q.captured_at,
     providerProjectionId:q.provider_projection_id}));
   }
   if(!count(partner.accepted)||partner.accepted!==contracts.size)return null;
   const context=Object.freeze({});
   lineContexts.set(context,{checked,checkedAt:receipt.checked_at,contracts});return context;
  }catch(_){return null;}
 }
 function lineObservation(q,context,now=Date.now()){
  const proof=context&&lineContexts.get(context);
  if(!proof||!(proof.checked<=now&&now-proof.checked<=90*60000)||!partnerQuote(q)||
   !["provider_updated_at","observed_at","captured_at","event_start","provider_start_time"].every(k=>aware(q[k]))||
   typeof q.canonical_game_id!=="string"||!/^(?:401\d{6}|002\d{7})$/.test(q.canonical_game_id)||
   !sourceId(q.provider_projection_id)||!sourceId(q.provider_player_id)||!Object.hasOwn(stats,q.market_key)||
   typeof q.player!=="string"||!q.player.trim()||!samePair(q.matchup,q.matchup)||q.player_identity_verified!==false||
   !["model_projection","hit_estimate","grade"].every(k=>Object.hasOwn(q,k)&&q[k]===null)||
   !(t(q.captured_at)<=proof.checked&&now<t(q.event_start)))return null;
  const current=proof.contracts.get(contractKey(q));
  return current?{status:"current",...current,checkedAt:proof.checkedAt}:
   {status:"saved_only",observedAt:null,capturedAt:null,checkedAt:proof.checkedAt};
 }
 function learningLineContext(receipt,now=Date.now()){
  let feed=null;try{feed=root.DS5MarketCacheSnapshot?.()?.NBA;}catch(_){}
  const saved=receipt?.schema==="DAMES_QUOTE_CURRENTNESS_V1"?{status:"available",partnerCoverage:receipt.partner_coverage}:null;
  // A later live omission must outrank an older report's observation.
  for(const source of [feed,saved].filter(Boolean).sort((a,b)=>t(b.partnerCoverage?.checked_at)-t(a.partnerCoverage?.checked_at))){
   const context=lineContext(source,now);if(context)return context;
  }
  return null;
 }
 function learningLineObservation(row,context,now=Date.now()){
  const fields=["source","bookmaker","is_standard","period","provider_start","provider_event_id","provider_player_id","provider_player","provider_opponent"];
  const proof=context&&lineContexts.get(context),q=rowObject(row?.quote_identity)?{...row,...Object.fromEntries(fields.map(k=>[k,row.quote_identity[k]]))}:row;
  if(!proof||!rowObject(q)||q.sport!=="NBA"||q.source!=="prizepicks_partner"||q.bookmaker!=="prizepicks"||q.is_standard!==true||
   q.period!=="full_game"||!finite(q.line)||q.line<0||!Object.values(stats).includes(q.stat)||
   !["game","team","player","provider_event_id","provider_player_id","provider_player","provider_opponent"].every(k=>typeof q[k]==="string"&&q[k].length>0)||
   !["start","provider_start","observed","capture"].every(k=>aware(q[k]))||t(q.start)!==t(q.provider_start)||
   !(t(q.observed)<=t(q.capture)&&t(q.capture)<=proof.checked&&proof.checked<=now&&now-proof.checked<=90*60000&&now<t(q.start)))return null;
  const raw={canonical_game_id:q.game,event_start:q.start,event_id:q.provider_event_id,provider_player_id:q.provider_player_id,
   player:q.provider_player,provider_team:q.team,provider_opponent:q.provider_opponent,market_key:Object.keys(stats).find(k=>stats[k]===q.stat),line:q.line};
  const current=proof.contracts.get(contractKey(raw));
  if(!current)return {status:"saved_only",observedAt:null,checkedAt:proof.checkedAt};
  return t(q.capture)<=t(current.observedAt)&&t(current.observedAt)<=proof.checked?
   {status:"current",...current,checkedAt:proof.checkedAt}:null;
 }
 function nbaIdentity(q,now=Date.now()){
  const x=q?.model_attachment,tip=t(q?.event_start),seen=t(q?.observed_at),received=t(q?.captured_at);
  if(!x||x.schema!=="NBA_EXACT_LINE_MODEL_COMPARISON_V1"||x.calibrated!==false||x.research_only!==true||
   x.eligible_for_top_picks!==false||q.league!=="NBA"||q.bookmaker!=="prizepicks"||
   q.is_standard!==true||!stats[q.market_key]||!finite(q.line)||q.line<0||q.line>=200||
   !(q.source==="the_odds_api"&&/^[a-f0-9]{32}$/.test(q.event_id)||
     partnerQuote(q,[x.away_team,x.home_team])&&q.provider_team===x.team&&tip===t(x.forecast_start))||!/^\d+$/.test(x.player_id||"")||
   !["FROZEN_PRETIP_COMPARISON","ARCHIVED_PRETIP_COMPARISON"].includes(x.kind)||
   !identity(q,x)||
   !Number.isFinite(seen)||!Number.isFinite(received)||!Number.isFinite(tip)||!(seen<=received&&received<=now&&received<tip)||
   received-seen>30*60000||!Number.isFinite(t(x.attached_at))||!(received<=t(x.attached_at)&&t(x.attached_at)<=now)||
   !Number.isFinite(t(x.forecast_captured_at))||!(t(x.forecast_captured_at)<=received&&received-t(x.forecast_captured_at)<=12*3600000)||
   !(tip<=t(x.forecast_start)&&t(x.forecast_start)-tip<=15*60000)||!samePair(x.forecast_game,q.matchup)||
   ![x.away_team,x.home_team].every(v=>typeof v==="string"&&/^[A-Z]{2,3}$/.test(v))||
   x.away_team===x.home_team||![x.away_team,x.home_team].includes(x.team)||
   !finite(x.projection)||x.projection<0||x.projection>=200||x.availability?.status==="OUT")return null;
  for(const key of ["event_id","canonical_game_id","event_start","matchup","player","market_key","line"])
   if(x[key]!==q[key])return null;
  if(x.stat!==stats[q.market_key]||t(x.quote_observed_at)!==seen||t(x.quote_captured_at)!==received)return null;
  // Current roster evidence can withdraw an upcoming comparison without
  // altering its immutable historical source or assigning a new team.
  if(now<tip&&(rosterState!=="ready"||departedBefore(x.player_id,x.team,x.forecast_start,[{roster_departures:rosterDepartures}],now)))return null;
  return {playerId:x.player_id,team:x.team,forecastPlayer:x.forecast_player};
 }
 function nba(q,now=Date.now(),sourceContext=null){
  const player=nbaIdentity(q,now);
  if(!player)return null;
  const x=q.model_attachment,tip=t(q.event_start),seen=t(q.observed_at),received=t(q.captured_at);
  if(now<tip&&root.DS5OfficialAvailability?.out({player_id:x.player_id,team:x.team},
    {start:x.forecast_start,away_code:x.away_team,home_code:x.home_team},now))return null;
  if(now<tip&&root.DS5OfficialAvailability?.fresh?.(now)){
   const report=root.DS5OfficialAvailability.listed?.(player,
     {start:x.forecast_start,away_code:x.away_team,home_code:x.home_team},now);
   // Suspend direction and probability independently of the original price and projection.
   if(["QUESTIONABLE","DOUBTFUL"].includes(report)&&x.kind==="FROZEN_PRETIP_COMPARISON"&&
      ["AVAILABLE","PROBABLE","not_listed","QUESTIONABLE","DOUBTFUL"].includes(x.availability?.status)){
    const reason=report==="QUESTIONABLE"?"Questionable":"Doubtful";
    return {...player,projection:x.projection,signal:{text:"Availability hold",color:"neutral",side:null},estimate:null,
     researchOnly:true,paused:reason,estimateLabel:"Model estimate",unknown:"Paused",
     estimateNote:reason+". The saved line and projection are shown without a lean or hit estimate.",
     forecastCapturedAt:x.forecast_captured_at,attachedAt:x.attached_at,archived:false};
   }
  }
  if(now<tip&&typeof document!=="undefined"&&
    (!root.DS5OfficialAvailability?.permits?.(x.player_id,x.team,x.forecast_start,now)||
     !["AVAILABLE","PROBABLE","not_listed"].includes(x.availability?.status)))return null;
  const signal=lean(q.line,x.projection),p=x.probability,counts=p?.counts;
  const countOK=counts&&["more","less","push"].every(k=>Number.isInteger(counts[k])&&counts[k]>=0&&counts[k]<=p.sample_size&&
    finite(p[k])&&Math.abs(p[k]-counts[k]/p.sample_size)<1e-10)&&counts.more+counts.less+counts.push===p.sample_size;
  const methodOK=p&&((p.method===method&&!Object.hasOwn(p,"conditioning"))||
   (p.method===conditionalMethod&&validConditioning(p.conditioning,p.sample_size,x.projection)));
  const probabilityOK=p&&methodOK&&x.kind==="FROZEN_PRETIP_COMPARISON"&&t(x.attached_at)<tip&&p.calibrated===false&&
   p.reference_id===x.error_reference_id&&typeof p.reference_id==="string"&&p.reference_id.length>0&&
   sha(p.model_reference)&&p.model_reference===x.model_reference&&sha(p.reference_sha256)&&
   p.support==="nonnegative_integer"&&p.rounding==="nearest_integer_half_up"&&Number.isInteger(p.sample_size)&&p.sample_size>=1000&&countOK&&
   Number.isFinite(t(p.reference_generated_at))&&t(p.reference_generated_at)<=t(x.forecast_captured_at)&&
   (x.identity_method!=="EXPLICIT_OFFICIAL_PLAYER_ALIAS"||t(x.identity_alias.observed_at)<=received)&&
   Number.isFinite(t(p.calibration_train_before))&&t(p.calibration_train_before)<=t(p.calibration_from)&&
   t(p.calibration_from)<=t(p.calibration_through)&&t(p.calibration_through)<t(p.training_cutoff)&&t(p.training_cutoff)<=t(x.forecast_captured_at)&&
   ["not_listed","PROBABLE","AVAILABLE"].includes(x.availability?.status)&&
   t(x.availability.observed_at)<=received&&received-t(x.availability.observed_at)<=8*3600000;
  const estimate=probabilityOK&&signal.side?(signal.side==="MORE"?p.more:p.less):null;
  // Preserve the probability on the projection's side, without promoting
  // a research comparison to an actionable direction on any card surface.
  const observation=lineObservation(q,sourceContext,now),lineSeen=observation?.status==="current"?t(observation.observedAt):seen;
  const oldLine=observation?.status==="saved_only"||now-lineSeen>=30*60000;
  const reason=now>=tip?"Archived":oldLine?"Old line":"Research only";
  const detail=probabilityOK?note(x.forecast_captured_at,p.push).replace("the displayed side","the projected side"):
   "Projection captured "+x.forecast_captured_at+". No compatible pregame probability reference.";
  return {projection:x.projection,signal:{text:now>=tip?"Archived":oldLine?"Stale line":!signal.side?"PASS · thin edge":"Research only",color:"neutral",side:null},estimate,
   probabilityEvidence:probabilityOK?{more:p.more,less:p.less,push:p.push,conditional_on_playing:true}:null,
   researchOnly:true,estimateLabel:"Model estimate",
   unknown:signal.side?"Unavailable":"No lean",estimateNote:reason+". "+detail,
   forecastCapturedAt:x.forecast_captured_at,attachedAt:x.attached_at,archived:now>=tip,
   playerId:x.player_id,team:x.team,forecastPlayer:x.forecast_player};
 }
 function nfl(p,model=root.DamesPicksModel){
  const signal=lean(p?.line,p?.projection),base={...signal,estimate:null,estimateLabel:"Hit estimate",estimateNote:""};
  if(!signal.side)return base;
  const h=model?.hitEstimate?.(p);
  if(p.direction===signal.side&&h?.calibrated===true&&finite(h.rate)&&h.rate>=0&&h.rate<=1)
   return {...base,estimate:h.rate,estimateNote:"Calibrated estimate for the displayed side."};
  const x=p.matchupPreview;
  const methodOK=x&&(/^NFL_MATCHUP_(RESIDUAL|POISSON)_V2$/.test(x.method||"")||
   (x.method==="NFL_MATCHUP_DISTRIBUTION_V3"&&
    model?.nflPredictiveDistributionVerified?.(x.distributionProof,p.target,x.forecastSeason,x.forecastWeek)===true));
  if(x?.sport!=="NFL"||x.calibrated!==false||x.opponentAwareVerified!==true||
     !methodOK||
     ![x.moreRate,x.lessRate,x.pushRate].every(v=>finite(v)&&v>=0&&v<=1)||
     Math.abs(x.moreRate+x.lessRate+x.pushRate-1)>1e-8||t(x.asOf)!==t(p.captured))return base;
  return {...base,estimate:signal.side==="MORE"?x.moreRate:x.lessRate,estimateLabel:"Model estimate",
   estimateNote:note(x.asOf,x.pushRate)};
 }
 const api={nba,nbaIdentity,partnerQuote,lineContext,lineObservation,learningLineContext,learningLineObservation,nfl,lean,validDeparture,departedBefore,setRosterDepartures,loadRoster,loadReviews,
  rosterStatus:()=>rosterState,rosterReports:()=>[{roster_departures:[...rosterDepartures]}]};
 root.DS5ModelCards=api;
 if(root.document){loadRoster();root.document.addEventListener("ds5:recheck-published-lines",()=>loadRoster(true));}
 if(typeof module==="object"&&module.exports)module.exports=api;
})(typeof window!=="undefined"?window:globalThis);
