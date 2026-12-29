/* One Today view over the published adapters. This module never fetches data. */
((root)=>{
 "use strict";
 const zone="America/New_York", leagues=new Set(["NBA","NFL"]);
 const names={PTS:"Points",REB:"Rebounds",AST:"Assists",PRA:"Points + rebounds + assists",
  PASS_CMP:"Completions",PASS_ATT:"Pass attempts",PASS_YDS:"Passing yards",PASS_TD:"Passing touchdowns",PASS_INT:"Interceptions",
  PASS_RUSH_YDS:"Pass + rush yards",RUSH_ATT:"Rush attempts",RUSH_YDS:"Rushing yards",RUSH_TD:"Rushing touchdowns",
  REC:"Receptions",REC_YDS:"Receiving yards",REC_TD:"Receiving touchdowns",RUSH_REC_YDS:"Rush + receiving yards",
  ANY_TD:"Touchdowns",FPTS:"Fantasy points",TGT:"Targets"};
 const statKeys=new Map(["PTS","REB","AST","PRA"].map(key=>[names[key],key]));
 const displayMarket=(stat,fallback=stat)=>names[stat]||fallback;
 const order=["PTS","REB","AST","PRA"];
 const finite=x=>typeof x==="number"&&Number.isFinite(x);
 const stamp=x=>Date.parse(x||"");
 const clean=x=>typeof x==="string"?x.trim():"";
 const norm=x=>clean(x).normalize("NFKD").toLowerCase().replace(/[^a-z0-9]/g,"");
 const slateDayFormatter=new Intl.DateTimeFormat("en-CA",{timeZone:zone,year:"numeric",month:"2-digit",day:"2-digit"});
 const etDay=x=>{
  if(!Number.isFinite(Number(x)))return "";
  const parts=slateDayFormatter.formatToParts(new Date(Number(x)));
  const value=type=>parts.find(p=>p.type===type)?.value;
  return value("year")+"-"+value("month")+"-"+value("day");
 };
 function nextDay(day){
  const date=new Date(day+"T12:00:00Z");
  if(!Number.isFinite(date.getTime()))return "";
  date.setUTCDate(date.getUTCDate()+1);return date.toISOString().slice(0,10);
 }
 const started=(g,now)=>["live","final"].includes(g.state)||stamp(g.start)<=now;
 const nextSlateFormatter=new Intl.DateTimeFormat("en-US",{timeZone:"UTC",weekday:"short",month:"short",day:"numeric"});
 function slateDays(source,now){
  const today=etDay(now),tomorrow=nextDay(today),days=[[today,"Today"],[tomorrow,"Tomorrow"]];
  // NFL plays on non-consecutive days. Expose one more scheduled date
  // without changing Today, Tomorrow, or any forecast/offer validation.
  if(source?.league!=="NFL"||source.status!=="complete"||!Array.isArray(source.games))return days;
  const later=[...new Set(source.games.filter(g=>g&&Number.isFinite(stamp(g.start))&&!started(g,now))
   .map(g=>etDay(stamp(g.start))).filter(d=>d>tomorrow))].sort();
  const next=later.find(d=>selectGames(source.games,d,now).some(g=>!started(g,now)));
  if(next)days.push([next,nextSlateFormatter.format(new Date(next+"T12:00:00Z"))]);
  return days;
 }
 const statKey=x=>statKeys.get(x)||x;
 const statRank=x=>order.includes(x)?order.indexOf(x):order.length;
 const matchup=g=>(g.away_code||g.away||g.away_name||"Away")+" @ "+(g.home_code||g.home||g.home_name||"Home");
 function selectGames(games,day,now){
  const ids=new Map();
  for(const g of games||[]){
   if(!g||!String(g.id||"")||!Number.isFinite(stamp(g.start))||etDay(stamp(g.start))!==day)continue;
   const id=String(g.id);ids.set(id,ids.has(id)?null:g);
  }
  const rank=g=>day===etDay(now)?g.state==="live"?0:started(g,now)?2:1:0;
  return [...ids.values()].filter(Boolean).sort((a,b)=>rank(a)-rank(b)||stamp(a.start)-stamp(b.start)||String(a.id).localeCompare(String(b.id)));
 }
 const identity=r=>r.playerId?"id:"+String(r.playerId):"quote:"+norm(r.player);
 const recordKey=r=>JSON.stringify([String(r.game.id),identity(r),r.stat]);
 const providerKey={PTS:"player_points",REB:"player_rebounds",AST:"player_assists",PRA:"player_points_rebounds_assists"};
 const idText=x=>(typeof x==="string"||(typeof x==="number"&&Number.isSafeInteger(x)&&x>=0))&&String(x).trim()&&!/[\x00-\x1f]/.test(String(x))?String(x).trim():"";
 const receiptKey=r=>JSON.stringify([clean(r.player),statKey(r.stat||r.market),r.line,stamp(r.capturedAt),r.seen]);
 // The game adapter validates the displayed row. Bind its original receipt by
 // exact label, fixture, stat, threshold and both clocks; display names never
 // establish a player identity. A provider ID stays in its own namespace.
 function sourceReceipts(source,game,now,{market={},frozen=null,modelCards={},sourceContext=null}={}){
  const found=new Map(),tip=stamp(game.start),gameId=idText(game.id);
  const pair=name=>{
   const alias=x=>norm(x)==="laclippers"?"losangelesclippers":norm(x),parts=clean(name).split(" @ ").map(alias);
   return parts.length===2&&parts.every(Boolean)&&parts[0]!==parts[1]&&
    [game.away_name,game.away,game.away_code].map(alias).includes(parts[0])&&
    [game.home_name,game.home,game.home_code].map(alias).includes(parts[1]);
  };
  function insert(raw,record,priority){
   if(!clean(record.player)||!clean(record.stat)||!finite(record.line)||
    !(record.seen<=stamp(record.capturedAt)&&stamp(record.capturedAt)<=now&&stamp(record.capturedAt)<stamp(record.providerStart)))return;
   const key=receiptKey(record),signature=JSON.stringify([record.source,record.quoteId,record.providerPlayerId,
    record.sourceIdentity,record.team,record.playerId,record.providerEventId,record.providerStart,record.target]);
   const old=found.get(key);
   if(!old||priority>old.priority)found.set(key,{...record,rawQuote:raw,priority,signature,ambiguous:false});
   else if(priority===old.priority&&old.signature!==signature)found.set(key,{...old,ambiguous:true});
  }
  if(source.league==="NBA")for(const q of market.NBA?.quotes||[]){
   const cutoff=stamp(q?.event_start),partner=q?.source==="prizepicks_partner"&&cutoff===tip&&
    modelCards.partnerQuote?.(q,[game.away_code,game.home_code])===true;
   const stat=Object.keys(providerKey).find(key=>providerKey[key]===q?.market_key);
   if(q?.league!=="NBA"||(!partner&&q.source!=="the_odds_api")||q.bookmaker!=="prizepicks"||q.is_standard!==true||
    !stat||idText(q.canonical_game_id)!==gameId||!idText(q.event_id)||!pair(q.matchup)||cutoff>tip||tip-cutoff>900000)continue;
   const observation=partner?modelCards.lineObservation?.(q,sourceContext,now):null,savedOnly=observation?.status==="saved_only";
   insert(q,{player:q.player,stat,line:q.line,capturedAt:q.captured_at,seen:stamp(q.observed_at),source:q.source,
    quoteId:partner?idText(q.provider_projection_id):null,providerPlayerId:partner?idText(q.provider_player_id):null,
    sourceIdentity:partner?"prizepicks":null,team:partner?q.provider_team:null,playerId:q.model_attachment?.player_id||null,
    providerEventId:q.event_id,providerStart:q.event_start,target:stat,sourceCurrent:savedOnly?false:observation?.status==="current"?true:null,
    sourceAvailability:savedOnly?"saved_only":"observed",availabilityCheckedAt:observation?.checkedAt||null,
    latestLineObservedAt:observation?.status==="current"?observation.observedAt:null},2);
  }
  const picks=source.league==="NFL"?[...(frozen?.rows||[]).map(x=>x?.p),...(source.picks||[])]:source.picks||[];
  for(const p of picks){
   if(p?.sport!==source.league||p.source!=="PrizePicks"||p.marketTier!=="standard"||
    !source.matchEvent?.(p,game)||stamp(p.start)!==tip||
    (source.league==="NFL"&&idText(p.gameId)!==gameId)||
    (p.quoteOnly===true&&(p.quoteVerified!==true||!idText(p.quoteId))))continue;
   const providerPlayerId=p.sourceIdentity==="prizepicks"?idText(p.providerPlayerId):"";
   insert(p,{player:p.player,stat:p.stat,line:p.line,capturedAt:p.captured,seen:stamp(p.quoteObservedAt||p.captured),source:p.source,
    quoteId:idText(p.quoteId)||(source.league==="NFL"?idText(p.modelId):null),providerPlayerId:providerPlayerId||null,
    sourceIdentity:providerPlayerId?"prizepicks":null,team:p.team||null,playerId:p.playerId||null,
    providerEventId:p.providerGameId||null,providerStart:p.start,target:p.target||p.stat},1);
  }
  return found;
 }
 function goblinHold(record,league,now){
  if(record?.marketTier!=="goblin")return "";
  const helper=root.DamesGoblinLines;
  if(!helper)return "Current line unavailable.";
  const report=helper.snapshot(),source=root.DS5DashboardSource?.();
  const latest=typeof helper.recordForId==="function"?helper.recordForId(report,source,record.goblinCandidateId,{now}):
   helper.records(report,source,{now}).find(r=>r.goblinCandidateId===record.goblinCandidateId);
  if(!latest||!helper.sameOffer(latest,record))return "This line changed. Refresh the board.";
  return helper.availabilityHold(latest,league,root.DS5OfficialAvailability,now);
 }
 function slipEligibility(record,league,now=Date.now()){
  const r=record||{},game=r.game||{},tip=stamp(game.start);
  const blocked=reason=>({enabled:false,reason});
  if(!leagues.has(league))return blocked("Choose NBA or NFL.");
  if(r.kind!=="quote"||!finite(r.line))return blocked("A verified line is required.");
  if(!idText(game.id)||!Number.isFinite(tip))return blocked("Game identity is unavailable.");
  if(game.state!=="scheduled"||tip<=now||/^Archived/.test(r.status||""))return blocked("This game has started or its line is archived.");
  if(!idText(r.playerId)&&!(idText(r.providerPlayerId)&&clean(r.sourceIdentity)))return blocked("Player identity is not verified.");
  if(!clean(r.player)||!clean(r.stat)||!clean(r.team))return blocked("Player and matchup details are incomplete.");
  if(r.sourceVerified!==true||!r.rawQuote||!(stamp(r.capturedAt)<=now&&stamp(r.capturedAt)<tip&&
   finite(r.seen)&&r.seen<=stamp(r.capturedAt)))return blocked("An exact source receipt is unavailable.");
  if(Number.isFinite(stamp(r.providerStart))&&stamp(r.providerStart)<=now)return blocked("This source line has closed.");
  if(r.marketTier==="goblin"){
   const hold=goblinHold(r,league,now);
   if(hold)return blocked(hold);
   return {enabled:true,reason:"Only the offered direction is available. Exact entry payout is not verified."};
  }
  return {enabled:true,reason:"Choose More or Less in Slip. Saved lines need rechecking before use."};
 }
 // The card and the draft must name the same forecast, including when the
 // separately loaded learner has a newer estimate for the same price.
 function marketPresentation(r,league,q,learning=root.DS5Learning,now=Date.now()){
  const market={market:displayMarket(r.stat,r.market),line:r.line,projection:r.projection,signal:r.signal,estimate:r.estimate,
   estimateLabel:finite(r.estimate)?"Uncalibrated estimate":r.estimateLabel,estimateNote:r.estimateNote,unknown:r.unknown};
  if(r.marketTier==="goblin")return {...market,market:displayMarket(r.stat,r.market),
   signal:{text:r.goblinSide===1?"More":"Less",side:r.goblinSide,color:"neutral"},
   estimateLabel:finite(r.estimate)?"Unvalidated raw":r.estimateLabel,
   selection:r.slipSelection,selectedLearning:null};
  let source=r.researchOnly===true?"frozen_comparison":"published_display",side=null,conditional=null,methodReceipt=null;
  if(q&&!r.researchOnly){
   if(q.chosen!=="A"&&finite(r.projection)){
    market.projection=q.models?.[q.chosen];market.estimate=null;market.estimateNote="Selected from verified results";
    market.estimateLabel="Hit estimate";market.unknown="Calibration pending";source="learning";
   }
   if(q.line!=null&&finite(market.projection)){
    const verdict=learning?.decision?.(q,now)||"Calibration pending",qualified=learning?.qualified?.(q,now)===true;
    market.signal=qualified?{text:q.side===1?"Over":"Under",color:q.side===1?"over":"under"}:{text:verdict.split(" · ")[0],color:"neutral",side:null};
    if(finite(q.calibrated)&&q.calibrated>=0&&q.calibrated<=1&&[1,-1].includes(q.side)&&
       finite(q.models?.[q.chosen])&&learning?.calibrationVerified?.(q)===true){
     const effective=learning?.effectiveProbability?.(q,now),selected=effective?.kind==="method_selected"&&effective.qualified===true&&
      finite(effective.probability)&&effective.probability>=.56&&effective.probability<=1&&
      finite(effective.push)&&effective.push>=0&&effective.probability+effective.push<=1+1e-9&&effective.method_decision?.promoted===true;
     market.projection=q.models[q.chosen];
     market.estimate=selected?effective.probability:q.calibrated;
     market.estimateLabel=(selected?effective.label:"Calibrated")+" "+(q.side===1?"More":"Less");
     market.estimateNote="Estimated chance of winning, with pushes counted as non-wins";
     source=selected?"method_selection":"learning";side=q.side;conditional=false;
     if(selected)methodReceipt=effective.method_decision;
    }
   }
  }
  if(![1,-1].includes(side)&&finite(market.projection)&&finite(r.line)&&Math.abs(market.projection-r.line)>.25+1e-9)
   side=market.projection>r.line?1:-1;
  if(source==="frozen_comparison"||/conditional on the player playing/i.test(market.estimateNote||""))conditional=true;
  market.selection={schema:"DAMES_SELECTED_FORECAST_V1",source,side,projection:finite(market.projection)?market.projection:null,
   estimate:finite(market.estimate)?market.estimate:null,label:market.estimateLabel||"Model estimate",conditional_on_playing:conditional,
   forecast_captured_at:["learning","method_selection"].includes(source)?q.saved:r.forecastCapturedAt||null,
   model_reference:source==="frozen_comparison"?r.rawQuote?.model_attachment?.model_reference||null:null,
   probability_reference:source==="frozen_comparison"?r.rawQuote?.model_attachment?.error_reference_id||null:null,
   ...(methodReceipt?{method_receipt:methodReceipt}:{})};
  market.selectedLearning=q||null;
  return market;
 }
 function addToSlip(record,league,builder,resolve,now=Date.now(),presentation=null){
  const eligibility=slipEligibility(record,league,now);
  if(!eligibility.enabled)return {ok:false,reason:eligibility.reason,count:builder?.count?.()||0};
  if(typeof builder?.add!=="function"||typeof builder?.contains!=="function")return {ok:false,reason:"Slip builder is loading.",count:0};
  if(builder.contains(record,league))return {ok:false,reason:"Already in your slip. Change More/Less or remove it in Slip.",count:builder.count?.()||0};
  const q=presentation?presentation.selectedLearning:!record.paused&&typeof resolve==="function"?resolve(record,league)||null:null;
  const selected=presentation?.selection||marketPresentation(record,league,q,root.DS5Learning,now).selection;
  // Preserve the presentation and its full source separately. A conditional
  // display percentage is never promoted to an unconditional payout input.
  const result=builder.add(record.marketTier==="goblin"?record:{...record,learning:q,slipSelection:selected},league);
  return {...result,count:builder.count?.()||0};
 }
 function boardScope(source,day,{market={},now=Date.now()}={}){
  const league=source?.league,feed=market[league],games=source?.games;
  const validGames=Array.isArray(games)&&games.every(g=>g&&idText(g.id)&&Number.isFinite(stamp(g.start)));
  const ids=validGames?games.filter(g=>etDay(stamp(g.start))===day).map(g=>idText(g.id)):[];
  const captures=league==="NBA"?[feed?.partnerCoverage?.checked_at,...(Array.isArray(feed?.quotes)?feed.quotes:[]).map(q=>q?.captured_at)]:[source?.nflFrozenCapture];
  const clock=captures.reduce((latest,value)=>{const t=stamp(value);return Number.isFinite(t)&&t<=now?Math.max(latest,t):latest;},-Infinity);
  const available=league==="NBA"?["available","empty"].includes(feed?.status)&&Array.isArray(feed?.quotes):
   league==="NFL"&&source?.nflFrozenStatus==="complete";
  return {scopeId:league+":"+day,day,generatedAt:Number.isFinite(clock)?new Date(clock).toISOString():null,
   authoritative:source?.status==="complete"&&validGames&&new Set(ids).size===ids.length&&available&&Number.isFinite(clock)};
 }
 function missingReason(board,game,stat,now){
  if(board?.status==="unavailable")return "Line feed unavailable";
  if(stamp(game.start)-now>6*3600000)return "Pregame pull pending";
  const attempts=(board?.attempts||[]).filter(a=>String(a?.canonical_id)===String(game.id)&&
   stamp(a.claimed_at)<=now&&stamp(a.cutoff)<=stamp(game.start)&&stamp(game.start)-stamp(a.cutoff)<=900000&&
   ["verified","no_verified_rows"].includes(a.outcome)&&Array.isArray(a.requested_markets));
  if(!attempts.length)return "No verified line";
  const key=providerKey[stat],requested=attempts.filter(a=>a.requested_markets.includes(key));
  if(!requested.length)return "Market not requested";
  if(!requested.some(a=>a.verified_rows_by_market?.[key]>0))return "No verified lines for this market";
  return "No verified line for this player";
 }
 function buildSlate(source,now,{day=etDay(now),market={},frozen=null,archive,collect,
  modelOnlyMatches,modelCards={},officialOut=()=>false,listed=()=>null}={}){
  const games=selectGames(source?.games,day,now), records=new Map(), forecastRows=new Map(), conflicts=new Set(), excluded=new Set();
  const forecastState=source?.league!=="NBA"?"unused":archive===undefined?"loading":archive===null?"unavailable":
   archive?.status==="IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE"&&Array.isArray(archive.predictions)?"ready":"unavailable";
  let rosterWaiting=false;
  if(!leagues.has(source?.league))return {games:[],groups:[],records:[],forecastState,rosterWaiting,excluded:0};
  // One replay of this build's exact snapshot and clock serves every game.
  // The opaque proof is never retained across builds; row checks still apply.
  const sourceContext=source.league==="NBA"?modelCards.lineContext?.(market.NBA,now):null;
  // The game adapter owns quote, fixture, freshness and model validation.
  for(const game of games){
   const data=typeof collect==="function"?collect(source,{league:source.league,gameId:String(game.id)},now,{market,frozen,sourceContext}):null;
   const receipts=sourceReceipts(source,game,now,{market,frozen,modelCards,sourceContext});
   for(const line of data?.lines||[]){
    const comparison=line.comparison, modeled=finite(comparison?.projection);
    // The detail view requires the full roster name as well as team and ID.
    // A validated attachment can identify the player even while estimates are paused.
    const rosterName=source.league==="NBA"&&modeled&&comparison.playerId&&comparison.team&&
     comparison.researchOnly===true&&clean(comparison.forecastPlayer);
    const r={game,player:rosterName||line.rosterName||line.player,playerId:comparison?.playerId||line.playerId||null,team:comparison?.team||line.team||"",
     paused:comparison?.paused||(line.paused?"Availability check":null),
     stat:statKey(line.stat||line.market),market:line.market,line:line.line,
     projection:modeled?comparison.projection:null,researchOnly:comparison?.researchOnly===true,
     signal:modeled&&comparison.signal?comparison.signal:{text:"Quote only",color:"neutral",side:null},
     estimate:modeled&&finite(comparison.estimate)?comparison.estimate:null,
     estimateLabel:comparison?.estimateLabel||"Model estimate",estimateNote:comparison?.estimateNote||"",
     unknown:comparison?.unknown||"Unavailable",forecastCapturedAt:comparison?.forecastCapturedAt||null,
     capturedAt:Number.isFinite(stamp(line.capturedAt))?line.capturedAt:finite(line.seen)?new Date(line.seen).toISOString():null,
     captureLabel:Number.isFinite(stamp(line.capturedAt))?"Captured":"Observed",
     seen:finite(line.seen)?line.seen:0,status:line.status,book:line.book||"",kind:"quote"};
    const receipt=receipts.get(receiptKey({...r,player:line.player}));
    if(receipt&&!receipt.ambiguous&&(!r.team||!receipt.team||r.team===receipt.team)&&
     (!r.playerId||!receipt.playerId||String(r.playerId)===String(receipt.playerId))){
     Object.assign(r,{rawQuote:receipt.rawQuote,sourceVerified:true,source:receipt.source,quoteId:receipt.quoteId||null,
      providerPlayerId:receipt.providerPlayerId,sourceIdentity:receipt.sourceIdentity,providerEventId:receipt.providerEventId,
      providerStart:receipt.providerStart,quoteObservedAt:new Date(receipt.seen).toISOString(),target:receipt.target,
      sourceCurrent:receipt.sourceCurrent??null,sourceAvailability:receipt.sourceAvailability||"observed",
      availabilityCheckedAt:receipt.availabilityCheckedAt||null,latestLineObservedAt:receipt.latestLineObservedAt||null});
     if(!r.team&&receipt.team)r.team=receipt.team;
    }
    if(!clean(r.player)||!clean(r.stat))continue;
    if(source.league==="NBA"&&r.playerId&&listed(r,game,now)==="OUT"){
     excluded.add(recordKey(r));continue;
    }
    const key=recordKey(r)+(source.league==="NFL"?"|"+r.line:""),old=records.get(key);
    // Never carry an older model over to a moved NBA line.
    if(source.league==="NBA"&&!started(game,now)){
     const clock=x=>stamp(x.latestLineObservedAt)||x.seen||stamp(x.capturedAt)||0;
     if(!old||clock(r)>clock(old))records.set(key,r);
     else if(clock(r)===clock(old)){
      if(old.ambiguous||r.line!==old.line)records.set(key,{...old,ambiguous:true});
      else if(r.seen>old.seen||(r.seen===old.seen&&(stamp(r.capturedAt)>stamp(old.capturedAt)||
       (stamp(r.capturedAt)===stamp(old.capturedAt)&&modeled&&!finite(old.projection)))))records.set(key,r);
     }
    }else if(!old||(modeled&&!finite(old.projection))||(modeled===finite(old.projection)&&r.seen>old.seen))records.set(key,r);
   }
  }
  if(source.league==="NBA"&&forecastState==="ready"&&typeof modelOnlyMatches==="function"){
   const forecasts=[...archive.predictions,...(Array.isArray(archive.prediction_versions)?archive.prediction_versions:[])];
   for(const p of forecasts){
    if(p?.is_pregame_prediction!==true||p.line!==null||p.direction!==null||!finite(p.projection)||!p.player_id||
     !clean(p.player)||typeof p.stat!=="string"||!/^[A-Z][A-Z0-9_ +.-]{1,23}$/i.test(p.stat)||
     !(stamp(p.captured_at)<=now&&stamp(p.captured_at)<stamp(p.start)))continue;
    const matches=games.filter(g=>modelOnlyMatches(p,g));if(matches.length!==1)continue;
    const game=matches[0],upcoming=!started(game,now);
    if(upcoming&&modelCards.rosterStatus?.()!=="ready"){rosterWaiting=true;continue;}
    if(upcoming&&modelCards.departedBefore?.(p.player_id,p.team,p.start,modelCards.rosterReports?.()||[],now))continue;
    const r={game,player:p.player,playerId:p.player_id,team:p.team||"",stat:statKey(p.stat),market:names[p.stat]||p.stat,
     line:null,projection:p.projection,signal:{text:"No line",color:"neutral",side:null},estimate:null,
     reason:missingReason(market?.NBA,game,statKey(p.stat),now),
     estimateLabel:"Model estimate",estimateNote:"",unknown:"Needs a line",forecastCapturedAt:p.captured_at,
     capturedAt:p.captured_at,captureLabel:"Captured",seen:stamp(p.captured_at),status:upcoming?"Projection only":"Archived projection only",book:"",kind:"forecast"};
    const key=recordKey(r);
    if(officialOut(p,game,now)||listed(p,game,now)==="OUT"){excluded.add(key);continue;}
    const previous=forecastRows.get(key);
    if(!previous||r.seen>previous.seen){forecastRows.set(key,r);conflicts.delete(key);}
    else if(r.seen===previous.seen&&(r.projection!==previous.projection||r.player!==previous.player||r.team!==previous.team))conflicts.add(key);
   }
   for(const [key,r] of forecastRows){
    // Stable player identity and the exact game are required. Never attach a
    // forecast to an identity-less quote by the player's display name.
    if(!excluded.has(key)&&!conflicts.has(key)&&!records.has(key))records.set(key,r);
   }
  }
  const gameOrder=new Map(games.map((g,i)=>[String(g.id),i]));
  const rows=[...records.values()].filter(r=>!r.ambiguous).sort((a,b)=>gameOrder.get(String(a.game.id))-gameOrder.get(String(b.game.id))||
   a.player.localeCompare(b.player)||identity(a).localeCompare(identity(b))||statRank(a.stat)-statRank(b.stat)||a.stat.localeCompare(b.stat));
  const grouped=new Map();
  for(const r of rows){
   const key=JSON.stringify([String(r.game.id),identity(r)]);
   if(!grouped.has(key))grouped.set(key,{key,game:r.game,player:r.player,playerId:r.playerId,team:r.team,records:[]});
   grouped.get(key).records.push(r);
  }
  return {games,groups:[...grouped.values()],records:rows,forecastState,rosterWaiting,excluded:excluded.size};
 }
 // One card per verified player/fixture. Keep both exact offer contracts and
 // their original model/settlement receipts; only the visual ordering changes.
 function unifySlate(slate,alternateRows=[],predictions=[]){
  const tier=r=>r.marketTier==="goblin"?"goblin":"standard";
  const groupKey=r=>JSON.stringify([String(r.game.id),identity(r),r.team||""]);
  const contract=r=>JSON.stringify([groupKey(r),r.stat,tier(r),r.line,
   tier(r)==="goblin"?r.goblinCandidateId:null]);
  const games=new Map(slate.games.map(g=>[String(g.id),g]));
  const alternates=alternateRows.filter(r=>r.marketTier==="goblin"&&r.kind==="quote"&&r.sourceVerified===true&&
   r.playerId&&games.has(String(r.game.id))&&stamp(games.get(String(r.game.id)).start)===stamp(r.game.start));
  const alternateFamilies=new Set(alternates.map(r=>JSON.stringify([groupKey(r),r.stat])));
  const seen=new Set(),groups=new Map(),rows=[];
  for(const r of [...slate.records,...alternates]){
   if(r.kind==="forecast"&&alternateFamilies.has(JSON.stringify([groupKey(r),r.stat])))continue;
   const key=contract(r);if(seen.has(key))continue;seen.add(key);
   const matched=predictions.filter(p=>r.kind==="quote"&&r.sourceVerified===true&&!r.paused&&
    p.tier===tier(r)&&String(p.game_id)===String(r.game.id)&&stamp(p.start)===stamp(r.game.start)&&
    String(p.player_id)===String(r.playerId)&&p.team===r.team&&p.stat===r.stat&&p.line===r.line&&
    String(p.provider_projection_id)===String(r.providerProjectionId||r.quoteId)&&
    (tier(r)!=="goblin"||p.id===r.goblinCandidateId&&p.side===(r.goblinSide===1?"More":"Less")));
   const record={...r,combinedPrediction:matched.length===1?matched[0]:null};
   rows.push(record);
   const id=groupKey(record);
   if(!groups.has(id))groups.set(id,{key:id,game:record.game,player:record.player,playerId:record.playerId,team:record.team,records:[]});
   groups.get(id).records.push(record);
  }
  const score=r=>finite(r.combinedPrediction?.rank_score)?r.combinedPrediction.rank_score:-1;
  const ordered=[...groups.values()];
  for(const group of ordered)group.records.sort((a,b)=>score(b)-score(a)||statRank(a.stat)-statRank(b.stat)||
   Number(tier(a)==="goblin")-Number(tier(b)==="goblin")||((a.line??0)-(b.line??0)));
  ordered.sort((a,b)=>Math.max(...b.records.map(score))-Math.max(...a.records.map(score)));
  return {...slate,records:rows,groups:ordered};
 }
 // Preserve the publisher's order; the main board's per-player order is
 // presentation only. A row is usable here only after the exact board join.
 function compactTopPicks(records,ranked,now=Date.now()){
  const byPick=new Map(),ambiguous=new Set(),players=new Set(),out=[];
  for(const r of records){
   const p=r.combinedPrediction;
   if(!p?.id||!r.playerId||r.kind!=="quote"||r.sourceVerified!==true||r.paused||
    r.game?.state!=="scheduled"||!(now<stamp(r.game.start))||
    !finite(r.line)||!finite(p.projection)||!["More","Less"].includes(p.side))continue;
   if(byPick.has(p.id))ambiguous.add(p.id);
   else byPick.set(p.id,r);
  }
  for(const prediction of ranked){
   const r=byPick.get(prediction.id);
   if(!r||r.combinedPrediction!==prediction||ambiguous.has(prediction.id)||players.has(String(r.playerId)))continue;
   players.add(String(r.playerId));
   out.push(r);
   if(out.length===5)break;
  }
  return out;
 }
 function filterGroups(groups,{search="",stat="",game="",linesOnly=false}={}){
  const query=norm(search);
  return groups.filter(g=>(!game||String(g.game.id)===game)&&(!query||norm(g.player).includes(query)))
   .map(g=>({...g,records:g.records.filter(r=>(!stat||r.stat===stat)&&(!linesOnly||r.kind==="quote"))})).filter(g=>g.records.length);
 }
 function sharedMetadata(records){
  const first=records[0];
  return first&&records.every(r=>r.status===first.status&&r.capturedAt===first.capturedAt&&r.captureLabel===first.captureLabel)?
   {status:first.status,capturedAt:first.capturedAt,captureLabel:first.captureLabel}:null;
 }
 function gameStripCard(g,now,market=null,saved=0){
  const startedGame=started(g,now),score= ["live","final"].includes(g.state);
  const available=startedGame?null:market;
  const codes=[g.away_code||g.away||"Away",g.home_code||g.home||"Home"];
  const sides=codes.map((code,i)=>{
   const value=i?g.homeScore:g.awayScore;
   return {code,value:score&&Number.isInteger(value)&&value>=0?String(value):available?.[i?"home":"away"]||""};
  });
  const pieces=[];
  if(available?.spread){
   const favorite=available.spread.away<0?0:1;
   pieces.push(codes[favorite]+" "+(favorite?available.spread.home:available.spread.away));
  }
  if(Number.isFinite(available?.total))pieces.push("O/U "+available.total);
  const footer=pieces.join(" · ")||(!startedGame&&saved>0?saved+" player "+(saved===1?"line":"lines")
   :!startedGame&&!available?"No saved lines":"");
  return {sides,footer,prices:!!(available?.away&&available?.home),book:available?.book||"",
   state:g.state==="live"?"LIVE":g.state==="final"?"Final":startedGame?"Awaiting score":""};
 }
 // The rendered market and learner verdict are sampled once at the same time.
 // Compare the full immutable display/selection state, including any time-based expiry.
 function cardMarketState(group,league,learning=root.DS5Learning,now=Date.now()){
  return group.records.map(r=>{
   const model=r.marketTier!=="goblin"&&!r.paused?learning?.resolve(r,league):null;
   const market=marketPresentation(r,league,model,learning,now);
   const showVerdict=model&&r.kind==="quote"&&finite(r.projection)&&!r.researchOnly;
   return {market,verdict:showVerdict?learning?.decision(model,now):null,
    qualified:showVerdict?learning?.qualified?.(model,now)===true:null};
  });
 }
 // Repeated renders and pagination must not mutate hundreds of unchanged buttons.
 function applySlipButton(button,disabled,selected,title){
  const pressed=String(selected),label=selected?"Added":"+";
  if(button.disabled!==disabled)button.disabled=disabled;
  if(button.getAttribute("aria-pressed")!==pressed)button.setAttribute("aria-pressed",pressed);
  if(button.textContent!==label)button.textContent=label;
  if(button.dataset.selected!==pressed)button.dataset.selected=pressed;
  if(button.title!==title)button.title=title;
  if(button.getAttribute("aria-description")!==title)button.setAttribute("aria-description",title);
 }
 // An explicit expansion may keep existing cards only when the whole old prefix is unchanged.
 function appendableCardPrefix(previous,next){
  return !!previous&&previous.scope===next.scope&&previous.groups.length>0&&
   previous.groups.length<next.groups.length&&previous.groups.every((group,i)=>
    group===next.groups[i]&&previous.reusable?.[i]===true&&next.reusable?.[i]===true);
 }
 // Reconcile a complete slate refresh without rebuilding every unchanged card.
 // Match the entire exact persisted record AND sampled presentation; duplicate
 // matches fail closed, changed rows are rebuilt, and no stale nodes are kept.
 function exactCardReuse(previous,next,childCount){
  if(!previous||previous.scope!==next.scope||previous.groups.length!==childCount)return next.groups.map(()=>-1);
  const old=new Map(),fresh=new Map();
  previous.groups.forEach((key,i)=>old.set(key,old.has(key)?-1:i));
  next.groups.forEach(key=>fresh.set(key,(fresh.get(key)||0)+1));
  return next.groups.map((key,i)=>{
   const prior=old.get(key);
   return Number.isInteger(prior)&&prior>=0&&fresh.get(key)===1&&previous.reusable?.[prior]===true&&next.reusable?.[i]===true?prior:-1;
  });
 }
 // A pager click can extend the existing verified slate without rescanning
 // all offers, archive forecasts, or the collector. Data events invalidate it,
 // and a short time limit or crossing tipoff forces the complete refresh.
 function canAppendCachedPage(cache,scope,now,visibleCount,nextLimit,queued=false){
  return !!cache&&!queued&&cache.scope===scope&&Number.isFinite(cache.at)&&now>=cache.at&&
   now-cache.at<15000&&now<cache.nextTip&&visibleCount===cache.visible&&
   nextLimit>visibleCount&&visibleCount<cache.total;
 }
 // Do not auto-scroll a touch user to an offscreen heading on an expanded phone board.
 const keepPagerPosition=(detail,longBoard,smallScreen)=>detail>0&&longBoard&&smallScreen;
 const api={exactCardReuse,keepPagerPosition,canAppendCachedPage,cardMarketState,applySlipButton,appendableCardPrefix,gameStripCard,etDay,nextDay,slateDays,selectGames,buildSlate,unifySlate,compactTopPicks,filterGroups,displayMarket,sharedMetadata,slipEligibility,marketPresentation,addToSlip,boardScope};
 if(typeof module==="object"&&module.exports)module.exports=api;
 if(!root.document)return;
 const doc=root.document,installed=new WeakMap();let active=null;
 const node=(tag,className,text)=>{const el=doc.createElement(tag);if(className)el.className=className;if(text!==undefined)el.textContent=text;return el;};
 // One formatter per fixed display style, not one per line on every tap.
 const timeOptions={timeZone:zone,hour:"numeric",minute:"2-digit"};
 const gameTimeFormatter=new Intl.DateTimeFormat("en-US",timeOptions);
 const captureTimeFormatter=new Intl.DateTimeFormat("en-US",{...timeOptions,month:"short",day:"numeric"});
 const time=(value,full=false)=>{
  const t=stamp(value);if(!Number.isFinite(t))return "Time unavailable";
  return (full?captureTimeFormatter:gameTimeFormatter).format(t)+" ET";
 };
 const shortStatus=r=>r.status==="Current standard lines"?"Current line":r.status==="Saved pregame lines"?"Saved before game":
  r.status==="Archived pregame lines"?"Archived pregame line":r.status;
 function install(host){
  if(!host||!doc.contains(host))return null;
  if(installed.has(host))return installed.get(host);
  const heading=node("div","simple-today-heading"),title=node("h1","","Today"),dayLabel=node("label","simple-day-picker");
  dayLabel.append(node("span","simple-visually-hidden","Day"));
  title.id="app-today-title";title.tabIndex=-1;
  const daySelect=node("select");daySelect.id="app-day";daySelect.setAttribute("aria-label","Choose slate day");dayLabel.append(daySelect);heading.append(title,dayLabel);
  const games=node("div","simple-games");games.setAttribute("aria-label","Games for selected day");
  const topPicks=node("details","simple-top-picks"),topSummary=node("summary",""),topBody=node("div","simple-top-picks-body");
  const rankTitle=node("strong","board-rank-title","Top Picks"),rankPreview=node("span","board-rank-preview");
  rankPreview.hidden=true;topSummary.append(rankTitle,rankPreview);
  topPicks.id="app-top-picks";topPicks.hidden=true;topPicks.append(topSummary,topBody);
  const toolbar=node("div","simple-browse-toolbar"),filterPanel=node("details","simple-filter-panel"),filterSummary=node("summary","","Filters");
  const filters=node("div","simple-filters");filterPanel.append(filterSummary,filters);
  const search=node("input");search.id="app-prop-search";search.type="search";search.placeholder="Find a player";search.autocomplete="off";
  const stat=node("select");stat.id="app-stat-filter";
  const game=node("select");game.id="app-game-filter";
  for(const [el,label] of [[search,"Player"],[stat,"Stat"],[game,"Game"]]){
   const wrap=node("label",label==="Player"?"simple-search-field":"");
   wrap.append(node("span",label==="Player"?"simple-visually-hidden":"",label));
   el.setAttribute("aria-label",label==="Player"?"Search player props":label==="Stat"?"Filter props by stat":"Filter props by game");wrap.append(el);(label==="Player"?toolbar:filters).append(wrap);
  }
  toolbar.append(filterPanel);
  const reset=node("button","simple-clear-filters","Clear filters");reset.type="button";reset.hidden=true;
  const mode=node("div","simple-line-mode");
  const lines=node("button","","Saved lines"),all=node("button","","All projections");
  lines.type=all.type="button";mode.append(lines,all);mode.hidden=true;
  mode.setAttribute("role","group");mode.setAttribute("aria-label","NBA line availability");
  filters.append(mode);
  const done=node("button","simple-filters-done","Done");done.type="button";filters.append(done);
  done.addEventListener("click",()=>{filterPanel.open=false;filterSummary.focus();});
  filterPanel.addEventListener("keydown",event=>{if(event.key==="Escape"){filterPanel.open=false;filterSummary.focus();}});
  doc.addEventListener("click",event=>{if(filterPanel.open&&!toolbar.contains(event.target))filterPanel.open=false;});
  const status=node("p","simple-card-meta");status.id="app-props-status";status.setAttribute("role","status");status.setAttribute("aria-live","polite");
  const list=node("div","simple-prop-grid compact-prop-board");list.id="app-props-list";
  const boardTitle=node("div","board-section-heading");
  boardTitle.append(node("h2","","Player props"),node("small","","Saved lines & forecasts"));
  const gamesTitle=node("div","board-section-heading board-games-heading");
  gamesTitle.append(node("h2","","Games"),node("small","","Tap a matchup"));
  const more=node("button","simple-more","Show more cards");more.type="button";more.hidden=true;
  const legend=node("p","simple-card-meta","Saved and archived lines were captured before the game. Model estimates are uncalibrated unless labeled otherwise.");
  const slipNotice=node("p","simple-slip-notice");slipNotice.hidden=true;slipNotice.setAttribute("role","status");slipNotice.setAttribute("aria-live","polite");
  const coverage=node("details","simple-coverage-details"),coverageSummary=node("summary","","Slate details"),coverageText=node("p");
  coverage.append(coverageSummary,coverageText);coverage.hidden=true;
  const statusRow=node("div","simple-browse-status");statusRow.append(status,reset);
  coverage.append(legend);
  host.append(heading,topPicks,gamesTitle,games,boardTitle,toolbar,statusRow,slipNotice,list,more,coverage);
  let limit=12,lastLeague="",lastCards="",lastCardList=null,lastGames="",lastGamesScope="",queued=false,includeForecasts=false,cachedPage=null;
  let slipControls=[],lastPlayerLines="",lastTopPicks="";
  function renderTopPicks(enabled,rows,emptyReason){
   topPicks.hidden=!enabled;
   if(!enabled){topPicks.open=false;topBody.replaceChildren();rankPreview.hidden=true;lastTopPicks="";return;}
   const signature=JSON.stringify([emptyReason,rows.map(r=>[r.combinedPrediction.id,r.player,r.game.id,r.stat,r.line,
    r.combinedPrediction.side,r.combinedPrediction.projection,r.marketTier,r.team])]);
   if(signature===lastTopPicks)return;
   lastTopPicks=signature;
   rankTitle.textContent=rows.length?"Top Picks · "+rows.length:"Top Picks";
   rankPreview.hidden=!rows.length;
   if(rows.length){
    const first=rows[0],p=first.combinedPrediction;
    rankPreview.replaceChildren(node("b","",first.player),node("span","",displayMarket(first.stat,first.market)+" · "+p.side+" "+first.line),
     node("small","","Combined research · unvalidated"));
   }else rankPreview.replaceChildren();
   const focused=topBody.contains(doc.activeElement)?doc.activeElement.dataset.topPick:null;
   if(!rows.length){topBody.replaceChildren(node("p","simple-top-picks-note",emptyReason||"No eligible combined-model picks right now."));if(focused)topSummary.focus();return;}
   const picks=node("ol","simple-top-picks-list");
   rows.forEach((r,index)=>{
    const p=r.combinedPrediction,item=node("li"),button=node("button","simple-top-pick"),label=node("span","simple-top-pick-copy");
    button.type="button";button.dataset.topPick=p.id;
    label.append(node("strong","",r.player),node("span","",displayMarket(r.stat,r.market)+" · "+p.side+" "+r.line+
     (p.tier==="goblin"?" · Goblin":"")));
    button.append(node("span","simple-top-pick-rank",String(index+1)),label,node("span","simple-top-pick-proj","Proj. "+p.projection.toFixed(1)));
    button.addEventListener("click",()=>{
     if(!(Date.now()<stamp(r.game.start)))return;
     root.DamesSimpleApp?.selectPlayer(r.player,r.stat,r.playerId,r.team,String(r.game.id));
    });
    item.append(button);picks.append(item);
   });
   topBody.replaceChildren(node("p","simple-top-picks-note","Combined NBA model · not yet validated"),picks);
   if(focused)([...topBody.querySelectorAll("button")].find(button=>button.dataset.topPick===focused)||topSummary).focus({preventScroll:true});
  }
  function updateSlipControls(){
   const builder=root.DamesSlipBuilder,now=Date.now();
   for(const {button,record,league} of slipControls){
    const eligibility=slipEligibility(record,league,now),ready=typeof builder?.add==="function"&&typeof builder?.contains==="function";
    const selected=ready&&builder.contains(record,league)===true;
    const title=!eligibility.enabled?eligibility.reason:!ready?"Slip builder is loading.":selected?
     "Added to your slip. Change More/Less or remove it in Slip.":displayMarket(record.stat,record.market)+" "+record.line+". "+eligibility.reason;
    applySlipButton(button,!ready||!eligibility.enabled,selected,title);
   }
  }
  function slipControl(record,league,presentation){
   const button=node("button","simple-slip-add","+");button.type="button";button.dataset.action="add-to-slip";
   button.dataset.stat=record.stat;button.dataset.line=finite(record.line)?String(record.line):"";
   button.setAttribute("aria-label","Add "+record.player+" "+record.stat+(record.marketTier==="goblin"?" Goblin "+(record.goblinSide===1?"More":"Less")+" "+record.line:"")+" to slip");button.setAttribute("aria-pressed","false");
   button.addEventListener("click",()=>{
    const result=addToSlip(record,league,root.DamesSlipBuilder,(r,sport)=>root.DS5Learning?.resolve(r,sport),Date.now(),presentation);
    slipNotice.hidden=false;slipNotice.textContent=result.ok?"Added "+record.player+" · "+displayMarket(record.stat,record.market)+" "+record.line+
     " to Slip ("+result.count+" pick"+(result.count===1?"":"s")+"). Choose More or Less there.":result.reason||"This prop could not be added.";
    updateSlipControls();
   });
   slipControls.push({button,record,league});return button;
  }
  for(const control of [lines,all])control.addEventListener("click",()=>{
   includeForecasts=control===all;limit=12;render();
  });
  function options(select,items){
   const signature=JSON.stringify(items);if(select.dataset.options===signature)return;
   const value=select.value;
   select.replaceChildren(...items.map(([value,label])=>{const option=node("option","",label);option.value=value;return option;}));
   if(items.some(([key])=>key===value))select.value=value;select.dataset.options=signature;
  }
  function card(group,league,state=cardMarketState(group,league)){
   const markets=state.map(row=>row.market);
   const el=root.DS5PlayerMarketCard({player:group.player,context:matchup(group.game)+" · "+time(group.game.start),markets,className:"simple-player-card"});
   el.dataset.player=group.player;el.dataset.gameId=String(group.game.id);if(group.playerId)el.dataset.playerId=String(group.playerId);
   const head=el.querySelector(".ds5-projection-player-head"),name=head?.querySelector("h4"),context=head?.querySelector("span");
   if(head&&name&&context){
    const initials=group.player.trim().split(/\s+/).slice(0,2).map(part=>part[0]).join("").toUpperCase();
    const teams=new Set(group.records.map(r=>clean(r.team).toUpperCase()).filter(Boolean));
    const code=teams.size===1?[...teams][0]:"";
    const avatar=root.DS5TeamEmblem?.(league,code,initials)||node("span","",initials);
    avatar.className="simple-player-avatar";
    avatar.setAttribute("aria-hidden","true");
    const identity=node("div","simple-player-identity");identity.append(name,context);head.replaceChildren(avatar,identity);
    if(group.team)head.append(node("span","simple-player-team",group.team));
   }
   const shared=sharedMetadata(group.records);
   const metadataText=r=>shortStatus(r)+(r.capturedAt?" · "+r.captureLabel+" "+time(r.capturedAt,true):"");
   if(shared&&/Archived/.test(shared.status)){const state=node("span","simple-card-state","Past game");state.title=metadataText(shared);head?.querySelector(".simple-player-identity")?.append(state);}
   // The actual market DOM stays intact for exact-contract selection and
   // screen readers. One column header per player replaces repeated labels.
   const guide=node("div","board-market-guide");
   guide.setAttribute("aria-hidden","true");
   for(const text of ["Market","Line","Forecast","Add"])guide.append(node("span","",text));
   el.querySelector(".ds5-nfl-market-grid")?.before(guide);
   const tiles=el.querySelectorAll(".ds5-nfl-market-tile");
   group.records.forEach((r,i)=>{
    const tile=tiles[i];if(!tile)return;
    tile.dataset.stat=r.stat;tile.dataset.recordKind=r.kind;tile.dataset.recordStatus=shortStatus(r);
    // A shared header can use a different verified spelling of this same
    // player. Keep each exact source identity independently inspectable.
    tile.dataset.sourcePlayer=r.player;
    tile.dataset.sourcePlayerId=String(r.playerId||"");
    tile.dataset.sourceTeam=r.team||"";
    if(league==="NBA"&&r.kind==="quote"){
     const alternate=r.marketTier==="goblin";
     tile.dataset.marketTier=alternate?"goblin":"standard";
     if(alternate)tile.dataset.offerId=r.goblinCandidateId;
     const tierLabel=node("span","unified-tier-label"+(alternate?" unified-goblin-label":""),alternate?"Goblin":"Standard");
     const marketHeading=tile.querySelector(".ds5-nfl-market-heading");
     // Keep the market title's text/accessible name intact for filters and
     // existing integrations. Tier is its own compact adjacent label.
     marketHeading?.insertBefore(tierLabel,marketHeading.querySelector(".ds5-nfl-lean"));
     const prediction=r.combinedPrediction;
     if(prediction){
      tile.dataset.combinedPrediction="true";
      // The current displayed/raw forecast and the ensemble are not the
      // same number. Do not replace the exact offer projection or its
      // probability; show the ensemble as an explicitly separate comparison.
      tile.querySelector(".ds5-nfl-market-values > div:last-child")?.append(node("small","board-projection-source","Offer model"));
      tile.append(node("p","simple-card-meta unified-model-note","Combined "+prediction.projection.toFixed(1)+" · "+prediction.side+" · "+prediction.models_agree+"/5 models"));
     }
    }
    if(r.paused)tile.append(node("p","simple-card-meta","Estimate paused"));
    if(r.kind==="forecast"){
     tile.classList.add("simple-forecast-tile");
     // Retain Projection as the only actual value for forecast-only rows.
     const badge=tile.querySelector(".ds5-nfl-lean");
     if(badge){badge.textContent="Projection only";badge.setAttribute("aria-label","Projection without a verified line");}
     for(const value of tile.querySelectorAll(".ds5-nfl-market-values > div"))if(value.querySelector("dt")?.textContent==="Line")value.remove();
     tile.querySelector(".ds5-nfl-hit-estimate")?.remove();
     tile.title=r.reason;
    }
    if(state[i].verdict&&state[i].qualified===false){
     const badge=tile.querySelector(".ds5-nfl-lean"),verdict=state[i].verdict;
     if(badge){badge.className="ds5-nfl-lean learn-pass";badge.textContent=verdict.split(" · ")[0];badge.setAttribute("aria-label",verdict);}
    }
    if(!shared&&/Archived/.test(r.status)){
     const label=r.kind==="forecast"?(r.status.startsWith("Archived")?"Archived":""):shortStatus(r);
     if(label)tile.append(node("p","simple-card-meta",label));
    }
    const badgeText=tile.querySelector(".ds5-nfl-lean")?.textContent||"";
    if(!finite(markets[i].estimate)&&/^(Quote only|Projection only|Calibration pending|Pass|Model stale|No line)$/i.test(badgeText))
     tile.querySelector(".ds5-nfl-hit-estimate")?.remove();
    const badge=tile.querySelector(".ds5-nfl-lean");
    if(badge){
     badge.title=badgeText;
     if(badgeText==="Stale line")badge.textContent="Line outdated";
     else if(badgeText==="Research only")badge.textContent="Unvalidated";
     else if(badgeText==="Quote only")badge.textContent="No forecast";
    }
    const estimate=tile.querySelector(".ds5-nfl-hit-estimate");
    if(estimate&&finite(markets[i].estimate)){
     // Keep the model's qualification visible without duplicating its full
     // proof note on every row. The original presentation still enters Slip.
     estimate.querySelector("span").textContent=["Model estimate","Uncalibrated estimate"].includes(markets[i].estimateLabel)?"Model estimate":markets[i].estimateLabel;
    }
    tile.append(slipControl(r,league,markets[i]));
   });
   const actions=node("div","simple-card-actions"),research=node("button","","View player");research.type="button";
   research.setAttribute("aria-label","View "+group.player+" player details");
   research.addEventListener("click",()=>root.DamesSimpleApp?.selectPlayer(group.player,group.records[0]?.stat,group.playerId,group.team,String(group.game.id)));
   actions.append(research);
   const details=node("details","simple-card-details"),summary=node("summary","","Details"),evidence=node("ul");details.append(summary);
   if(group.records.some(r=>r.researchOnly))details.append(node("p","","Model estimates have not passed validation. They are not qualified picks."));
   if(shared)details.append(node("p","",metadataText(shared)));
   const allForecasts=group.records.every(r=>r.kind==="forecast");
   for(const r of group.records){
    if(allForecasts&&shared)continue;
    const parts=[displayMarket(r.stat,r.market)+": "+shortStatus(r)];
    if(r.book)parts.push(r.book);
    if(r.capturedAt&&!shared)parts.push(r.captureLabel+" "+time(r.capturedAt,true));
    if(r.latestLineObservedAt&&stamp(r.latestLineObservedAt)>r.seen)parts.push("Line rechecked "+time(r.latestLineObservedAt,true));
    if(r.forecastCapturedAt&&r.forecastCapturedAt!==r.capturedAt)parts.push("Model saved "+time(r.forecastCapturedAt,true));
    const model=r.marketTier!=="goblin"&&!r.paused&&root.DS5Learning?.resolve(r,league);
    if(!r.researchOnly&&model&&model.chosen!=="A"&&finite(r.projection))parts.push("Selected model · original projection "+r.projection.toFixed(2));
    if(model&&r.kind==="quote"&&!r.researchOnly&&root.DS5Learning.qualified?.(model,Date.now())!==true)
     parts.push(root.DS5Learning.decision(model,Date.now()));
    if(r.estimateNote)parts.push(r.estimateNote);
    else if(r.kind!=="forecast"&&!finite(r.projection))parts.push("Quote only. No verified model comparison is attached.");
    if(r.paused)parts.push(r.paused+" · Estimates paused");
    if(r.reason)parts.push(r.reason);
    evidence.append(node("li","",parts.join(" · ")));
   }
   if(evidence.children.length)details.append(evidence);
   if(group.records.some(r=>r.kind==="forecast"))details.append(node("p","","Published pregame projections. Projection-only forecasts have no verified line or hit estimate attached."));
   actions.append(details);el.append(actions);
   root.DS5Learning?.attach(el,{...group,records:group.records.filter(r=>!r.paused&&r.marketTier!=="goblin")},league);return el;
  }
  const pagerScope=(league,day)=>JSON.stringify([league,day,search.value,stat.value,game.value,includeForecasts]);
  function appendCachedPage(){
   const now=Date.now(),source=root.DS5DashboardSource?.(),day=daySelect.value||etDay(now);
   if(source?.league!=="NBA"||!cachedPage||cachedPage.today!==etDay(now)||cachedPage.sourceStatus!==source.status||cachedPage.learningVersion!==root.DS5Learning?.version()||!lastCardList||!canAppendCachedPage(cachedPage,pagerScope(source.league,day),now,list.childElementCount,limit,queued))return false;
   const prior=cachedPage.visible,next=cachedPage.filtered.slice(0,limit);
   const moreGroups=next.slice(prior),states=moreGroups.map(g=>cardMarketState(g,source.league,root.DS5Learning,now));
   if(typeof root.DS5PlayerMarketCard!=="function"||!moreGroups.length||lastCardList.groups.length!==prior)return false;
   list.append(...moreGroups.map((group,i)=>card(group,source.league,states[i])));
   lastCardList={...lastCardList,groups:[...lastCardList.groups,...moreGroups.map((g,i)=>JSON.stringify([g,states[i]]))],
    reusable:[...lastCardList.reusable,...moreGroups.map(()=>true)]};
   lastCards=JSON.stringify({scope:lastCardList.scope,groups:lastCardList.groups});
   cachedPage.visible=next.length;list.classList.toggle("simple-long-board",next.length>24);
   slipControls=slipControls.filter(({button})=>button.isConnected);updateSlipControls();
   status.textContent=status.textContent.replace(/^Showing \d+ of /,"Showing "+next.length+" of ");
   more.hidden=next.length>=cachedPage.total;more.textContent="Show more cards ("+Math.min(12,cachedPage.total-next.length)+")";
   return true;
  }
  function render(appendPage=false){
   queued=false;cachedPage=null;
   const now=Date.now(),today=etDay(now),source=root.DS5DashboardSource?.();
   const dayOptions=slateDays(source,now);
   options(daySelect,dayOptions);
   if(!leagues.has(source?.league)){status.textContent="Loading the published slate…";return;}
   if(lastLeague!==source.league){lastLeague=source.league;limit=12;search.value="";stat.value="";game.value="";lastCards="";lastCardList=null;includeForecasts=false;}
   const day=daySelect.value||today;
   title.textContent=dayOptions.find(([value])=>value===day)?.[1]||"Today";
   const frozen=source.league==="NFL"?root.DS5CurrentSlate?.frozenNFLBoard(source,now,{includeStarted:true,day}):null;
   const market=root.DS5MarketCacheSnapshot?.()||{};
   const standardSlate=buildSlate(source,now,{day,frozen,market,archive:root.DS5ModelOnlySnapshot?.(),
    collect:root.DS5GameLines?.collect,modelOnlyMatches:root.DS5CurrentSlate?.modelOnlyMatches,modelCards:root.DS5ModelCards,
    officialOut:(p,g,t)=>root.DS5OfficialAvailability?.out(p,g,t)===true,
    listed:(p,g,t)=>root.DS5OfficialAvailability?.listed?.(p,g,t)});
   // Reconcile the full loaded day before any search, stat, game or pagination
   // filter. A failed refresh cannot claim that an unseen contract was removed.
   root.DamesSlipBuilder?.updateBoard?.(standardSlate.records.map(r=>({...r,learning:root.DS5Learning?.resolve(r,source.league)||null})),
    source.league,boardScope(source,day,{market,now}));
   const alternates=root.DamesGoblinLines,report=alternates?.snapshot?.();
   const alternateRows=source.league==="NBA"?alternates?.records(report,source,{day,now})||[]:[];
   const ranked=source.league==="NBA"?alternates?.combinedRows(report,source,{day,now,availability:root.DS5OfficialAvailability})||[]:[];
   const slate=source.league==="NBA"?unifySlate(standardSlate,alternateRows,ranked):standardSlate;
   const showTop=source.league==="NBA"&&day===today;
   const topGap=!report?"Waiting for the combined-model report.":
    report.coverage?.NBA?.status==="stale"?"Waiting for fresh pregame lines. Stale lines aren’t ranked.":
    "No eligible combined-model picks right now.";
   renderTopPicks(showTop,showTop?compactTopPicks(slate.records,ranked,now):[],topGap);
   options(game,[["","All games"],...slate.games.map(g=>[String(g.id),matchup(g)])]);
   options(stat,[["","All stats"],...[...new Set(slate.records.map(r=>r.stat))].sort((a,b)=>statRank(a)-statRank(b)||a.localeCompare(b)).map(s=>[s,displayMarket(s)])]);
   const counts=new Map();
   for(const r of slate.records)if(r.kind==="quote"){const id=String(r.game.id);counts.set(id,(counts.get(id)||0)+1);}
   const cardScope=source.league+"|"+day;
   const cards=slate.games.map(g=>[g,{...gameStripCard(g,now,root.DS5GameLines?.pregameMarkets?.(g,now),counts.get(String(g.id))||0),
    prediction:root.DS5GamePredictions?.compact(g,source.league,now)||null}]);
   const gamesSignature=JSON.stringify([cardScope,source.status,cards.map(([g,card])=>[g.id,g.start,g.state,card])]);
   if(lastGames!==gamesSignature){
    const sameScope=lastGamesScope===cardScope,scroll=games.scrollLeft;
    const focused=sameScope&&games.contains(doc.activeElement)?doc.activeElement.dataset.ds5GameId:null;
    lastGames=gamesSignature;lastGamesScope=cardScope;
    games.replaceChildren(...cards.map(([g,card])=>{
     const button=node("button","simple-game");button.type="button";button.dataset.ds5GameId=String(g.id);button.dataset.ds5League=source.league;button.dataset.state=g.state;
     button.setAttribute("aria-haspopup","dialog");
     const state=card.state||time(g.start),label=node("span","simple-game-time",state);
     button.append(label);
     for(const side of card.sides){
      const row=node("span","simple-game-team"),name=node("strong","",side.code);
      const emblem=root.DS5TeamEmblem?.(source.league,side.code);
      if(emblem)row.append(emblem);
      row.append(name);
      if(side.value)row.append(node("span","simple-game-value",side.value));
      button.append(row);
     }
     if(card.footer)button.append(node("small","simple-game-market",card.footer));
     if(card.prediction)button.append(node("small","game-prediction-compact",card.prediction.text));
     const values=card.sides.filter(side=>side.value).map(side=>side.code+" "+side.value).join(", ");
     const summary=[matchup(g),state,values?((card.prices?"Moneyline: ":"Score: ")+values):"",card.footer,card.prediction?.accessible].filter(Boolean).join(". ");
     button.setAttribute("aria-label",summary+". View game lines");
     if(card.book)button.title=card.book+" via ESPN";
     button.addEventListener("click",()=>doc.dispatchEvent(new CustomEvent("ds5:open-game-lines",{detail:{league:source.league,gameId:String(g.id)}})));return button;
    }));
    if(!cards.length)games.append(node("p","simple-empty",source.status==="loading"?"Loading games…":"No "+source.league+" games are published for "+(day===today?"today":"tomorrow")+"."));
    games.scrollLeft=sameScope?scroll:0;
    if(focused)[...games.children].find(el=>el.dataset.ds5GameId===focused)?.focus({preventScroll:true});
   }
   const nba=source.league==="NBA", hasQuotes=slate.records.some(r=>r.kind==="quote");
   const loading=nba&&market.NBA?.status==="loading";
   const linesOnly=nba&&(hasQuotes||loading)&&!includeForecasts;
   mode.hidden=!nba||!hasQuotes||!slate.records.some(r=>r.kind==="forecast");
   lines.setAttribute("aria-pressed",String(linesOnly));all.setAttribute("aria-pressed",String(!linesOnly));
   const matches=filterGroups(slate.groups,{search:search.value,stat:stat.value,game:game.value});
   const filtered=linesOnly?filterGroups(matches,{linesOnly}):matches,visible=filtered.slice(0,limit);
   reset.hidden=!search.value&&!stat.value&&!game.value;
   const activeFilters=Number(!!stat.value)+Number(!!game.value)+Number(includeForecasts);
   filterSummary.textContent="Filters"+(activeFilters?" · "+activeFilters:"");
   const count=filtered.reduce((total,g)=>total+g.records.length,0),notes=[];
   const quoted=slate.records.filter(r=>r.kind==="quote");
   const paired=quoted.filter(r=>finite(r.projection)),estimates=paired.filter(r=>finite(r.estimate));
   // Preserve the independently audited standard counts. Alternate offers
   // have their own receipt and cannot inflate the standard readiness totals.
   const standardQuotes=standardSlate.records.filter(r=>r.kind==="quote"),standardPaired=standardQuotes.filter(r=>finite(r.projection));
   Object.assign(status.dataset,{sport:source.league,day,quotes:standardQuotes.length,comparisons:standardPaired.length,
    estimates:standardPaired.filter(r=>finite(r.estimate)).length,forecasts:standardSlate.records.length-standardQuotes.length,
    goblinQuotes:alternateRows.length,combinedPredictions:slate.records.filter(r=>r.combinedPrediction).length});
   const waitingGames=nba&&!loading&&market.NBA?.status!=="unavailable"?slate.games.filter(g=>
    !started(g,now)&&(!game.value||game.value===String(g.id))&&!quoted.some(r=>r.game.id===g.id)):[];
   const waitingForGame=linesOnly&&game.value&&waitingGames.length&&!search.value&&!stat.value;
   if(source.league==="NBA"&&slate.games.length){
    if(slate.games.some(g=>!started(g,now))&&!root.DS5OfficialAvailability?.fresh?.(now))
     notes.push("Waiting for a current NBA injury report. Upcoming leans are paused.");
    const missing=matches.reduce((sum,g)=>sum+g.records.filter(r=>r.kind==="forecast").length,0);
    const saved=matches.reduce((sum,g)=>sum+g.records.filter(r=>r.kind==="quote").length,0);
    if(loading)notes.push("Checking saved lines…");
    else if(market.NBA?.status==="unavailable")notes.push(hasQuotes?"Line refresh unavailable. Showing saved lines.":"Line feed unavailable. Showing projections only.");
    else if(!hasQuotes&&missing)notes.push("No verified lines saved yet. Showing projections only.");
    else if(missing)notes.push(saved+" saved lines · "+missing+" projections without a line.");
    else if(saved)notes.push(saved+" saved lines.");
    if(saved&&!loading){
     const lines=matches.flatMap(g=>g.records).filter(r=>r.kind==="quote");
     const recent=lines.filter(r=>!started(r.game,now)&&r.captureLabel==="Captured"&&stamp(r.capturedAt)<=now&&now-stamp(r.capturedAt)<=21600000).length;
     const modeled=lines.filter(r=>finite(r.projection)).length;
     notes.push(recent+" captured in the last 6h for upcoming games · "+modeled+" with projections. Saved lines can change.");
    }
    if(waitingGames.length&&!game.value&&!search.value&&!stat.value&&hasQuotes)
     notes.push("Awaiting lines for "+waitingGames.map(g=>g.away_code+" @ "+g.home_code).join(", ")+".");
    if(slate.excluded)notes.push("Players listed out are excluded.");
    if(quoted.length&&quoted.every(r=>r.stat==="PTS"))notes.push("Only points lines were captured.");
   }
   if(slate.forecastState==="loading")notes.push("Checking saved projections…");
   if(slate.rosterWaiting)notes.push("Checking roster evidence for upcoming projections…");
   const essential=notes.filter(text=>/unavailable|paused|Checking|No verified lines saved yet/i.test(text));
   status.textContent=(filtered.length?"Showing "+visible.length+" of "+filtered.length+" players · "+count+" prop"+(count===1?"":"s"):
    source.status==="loading"?"Loading published props…":waitingForGame?"Awaiting verified lines for this game":reset.hidden?"No published props for this slate yet.":"No players match these filters.")+(essential.length?" · "+essential.join(" "):"");
   coverage.hidden=!notes.some(text=>!essential.includes(text));coverageText.textContent=notes.join(" ");
   const reason=waitingForGame?root.DS5GameLines?.pendingReason?.(waitingGames[0],market.NBA,now):"";
   const cardStates=visible.map(group=>cardMarketState(group,source.league,root.DS5Learning,now));
   const cardList={scope:JSON.stringify([source.league,day,waitingForGame,reason,source.status,
    reset.hidden,loading,linesOnly,typeof root.DS5PlayerMarketCard]),groups:visible.map((group,i)=>JSON.stringify([group,cardStates[i]]))};
   const signature=JSON.stringify(cardList);
   if(signature!==lastCards){
    const alreadyRendered=lastCardList?.groups.length||0;
    // The exact sampled presentation includes the learner receipt AND its
    // current verdict. Expiry changes the signature even with unchanged version.
    const reusable=source.league==="NBA"?visible.map(()=>true):[];
    const nextCardList={...cardList,reusable};
    const stablePrefix=appendPage&&appendableCardPrefix(lastCardList,nextCardList)&&
     list.childElementCount===alreadyRendered&&typeof root.DS5PlayerMarketCard==="function";
    const reuse=source.league==="NBA"?exactCardReuse(lastCardList,nextCardList,list.childElementCount):[];
    lastCards=signature;
    lastCardList=nextCardList;
    if(stablePrefix)list.append(...visible.slice(alreadyRendered).map((group,i)=>card(group,source.league,cardStates[alreadyRendered+i])));
    else if(visible.length&&typeof root.DS5PlayerMarketCard==="function"&&reuse.some(index=>index>=0)){
     const old=[...list.children];
     const nextNodes=visible.map((group,i)=>reuse[i]>=0?old[reuse[i]]:card(group,source.league,cardStates[i]));
     // Exact unchanged nodes remain attached, preserving focus and avoiding a
     // full style/layout invalidation for a single changed player.
     const retained=new Set(nextNodes);
     old.forEach(el=>{if(!retained.has(el))el.remove();});
     nextNodes.forEach((el,i)=>{if(list.children[i]!==el)list.insertBefore(el,list.children[i]||null);});
     while(list.children.length>nextNodes.length)list.lastElementChild.remove();
    }
    else {
     slipControls=slipControls.filter(({button})=>!list.contains(button)&&button.isConnected);
     if(typeof root.DS5PlayerMarketCard!=="function")list.replaceChildren(node("p","simple-empty","Preparing player cards…"));
     else if(!visible.length)list.replaceChildren(node("p","simple-empty",loading?"Checking saved lines…":waitingForGame?(reason?reason+" ":"")+"The bot will check again before tipoff. Select All projections to view forecasts.":linesOnly&&matches.length?
      "No saved line matches. Select All projections to see forecasts for this selection.":reset.hidden?
      "Choose another day or sport to browse the published slate.":"Try another player, stat or game, or clear your filters."));
     else list.replaceChildren(...visible.map((group,i)=>card(group,source.league,cardStates[i])));
    }
   }
   // The player detail uses the same mixed-market card, not a second
   // Goblin browser. Only a unique verified selected player is attached.
   const detail=doc.getElementById("app-player-detail");
   if(detail){
    let playerLines=doc.getElementById("unified-player-lines");
    if(!playerLines){
     playerLines=node("div","simple-prop-grid");playerLines.id="unified-player-lines";
     playerLines.setAttribute("aria-label","Saved player markets");
     const overview=detail.querySelector(":scope > #intelligence");if(overview)overview.after(playerLines);else detail.prepend(playerLines);
    }
    const selected=norm(source.selectedPlayer);
    const matches=source.league==="NBA"&&selected?slate.groups.filter(g=>norm(g.player)===selected&&g.playerId):[];
    const ids=new Set(matches.map(g=>String(g.playerId)));
    const playerGroups=ids.size===1?matches.filter(g=>g.records.some(r=>r.kind==="quote")):[];
    const selectedId=source.selectedPick?.playerId;
    const compact=!!selectedId&&ids.size===1&&ids.has(String(selectedId))&&!!detail.querySelector(":scope > #intelligence");
    const playerSignature=JSON.stringify([source.league,playerGroups,compact,root.DS5Learning?.version(),typeof root.DS5PlayerMarketCard]);
    playerLines.hidden=!playerGroups.length;
    if(playerSignature!==lastPlayerLines){
     lastPlayerLines=playerSignature;
     slipControls=slipControls.filter(({button})=>!playerLines.contains(button)&&button.isConnected);
     playerLines.replaceChildren(...(typeof root.DS5PlayerMarketCard==="function"?playerGroups.map(g=>{const item=card(g,source.league);if(compact)item.classList.add("selected-player-markets");return item;}):[]));
    }
   }
   slipControls=slipControls.filter(({button})=>button.isConnected);
   updateSlipControls();
   more.hidden=visible.length>=filtered.length;more.textContent="Show more cards ("+Math.min(12,filtered.length-visible.length)+")";
   list.classList.toggle("simple-long-board",visible.length>24);
   legend.hidden=!slate.records.length;
   if(source.league==="NBA"&&visible.length&&list.childElementCount===visible.length){
    const tips=slate.games.map(g=>stamp(g.start)).filter(t=>Number.isFinite(t)&&t>now);
    cachedPage={scope:pagerScope(source.league,day),today,sourceStatus:source.status,learningVersion:root.DS5Learning?.version(),at:now,nextTip:tips.length?Math.min(...tips):Infinity,
     filtered,visible:visible.length,total:filtered.length};
   }
  }
  function schedule(){cachedPage=null;if(!queued){queued=true;queueMicrotask(render);}}
  for(const [control,event] of [[daySelect,"change"],[search,"input"],[stat,"change"],[game,"change"]])control.addEventListener(event,()=>{
   limit=12;if(control===daySelect){game.value="";stat.value="";includeForecasts=false;}render();
  });
  reset.addEventListener("click",()=>{search.value="";stat.value="";game.value="";limit=12;render();search.focus();});
  more.addEventListener("click",event=>{
   const previous=limit;limit+=12;if(!appendCachedPage())render(true);
   const keepPosition=keepPagerPosition(event.detail,list.classList.contains("simple-long-board"),root.matchMedia?.("(max-width:720px)").matches===true);
   // The fixed pager remains usable without forcing layout/scroll to a newly
   // appended card tens of thousands of pixels below. Keyboard activation
   // still moves focus to the first new card; the final hidden pager does not
   // leave focus on an invisible button.
   if(keepPosition&&!more.hidden)return;
   const next=list.children[previous]?.querySelector("h4");
   if(next){next.tabIndex=-1;next.focus({preventScroll:keepPosition});}
  });
  for(const event of ["ds5:data-updated","ds5:market-cache-updated","ds5:roster-context-updated","ds5:availability-updated","ds5:model-archive-updated","ds5:game-predictions-updated","ds5:alternate-lines-updated","ds5:view-changed"])doc.addEventListener(event,schedule);
  doc.addEventListener("dames:slip-changed",()=>{
   // Add emits this before announcing its result; later draft edits invalidate that notice.
   slipNotice.hidden=true;slipNotice.textContent="";
   updateSlipControls();
  });
  setInterval(()=>{if(!doc.hidden)schedule();},30000);
  doc.addEventListener("visibilitychange",()=>{if(!doc.hidden)schedule();});
  const result={render};installed.set(host,result);active=result;render();return result;
 }
 root.DamesToday={...api,install,refresh:()=>active?.render()};
})(typeof window!=="undefined"?window:globalThis);
