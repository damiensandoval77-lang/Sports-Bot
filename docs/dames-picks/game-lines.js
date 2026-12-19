/* Game detail. Read published snapshots already loaded by the app; never fetch. */
((root)=>{
 "use strict";
 const leagues=new Set(["NBA","NFL"]);
 const labels={PTS:"Points",REB:"Rebounds",AST:"Assists",PRA:"Points + rebounds + assists",
  player_points:"Points",player_rebounds:"Rebounds",player_assists:"Assists",
  player_points_rebounds_assists:"Points + rebounds + assists"};
 const marketKeys=new Set(["player_points","player_rebounds","player_assists","player_points_rebounds_assists"]);
 const stamp=x=>Date.parse(x||"");
 const clean=x=>typeof x==="string"?x.trim():"";
 const norm=x=>clean(x).normalize("NFKD").toLowerCase().replace(/[^a-z0-9]/g,"");
 const validLine=x=>typeof x==="number"&&Number.isFinite(x)&&x>=0;
 const hasTime=x=>Number.isFinite(x);
 const gameId=x=>typeof x==="string"||typeof x==="number"?String(x).trim():"";
 const started=(g,now)=>["live","final"].includes(g.state)||stamp(g.start)<=now;
 const cutoffValid=(seen,received,tip,now)=>hasTime(seen)&&hasTime(received)&&hasTime(tip)&&
  seen<=received&&received<=now&&received<tip;
 const nearTip=15*60000, freshFor=30*60000;
 const alias=x=>norm(x)==="laclippers"?"losangelesclippers":norm(x);
 const orderedPair=(name,g)=>{
  const pair=clean(name).split(" @ ").map(alias);
  return pair.length===2&&pair[0]&&pair[1]&&pair[0]!==pair[1]&&
   [g.away_name,g.away,g.away_code].map(alias).includes(pair[0])&&
   [g.home_name,g.home,g.home_code].map(alias).includes(pair[1]);
 };
 function resolve(source,request){
  if(!source||!request||!leagues.has(request.league)||source.league!==request.league||!gameId(request.gameId))return null;
  const results=(source.games||[]).filter(g=>gameId(g.id)===gameId(request.gameId)&&hasTime(stamp(g.start)));
  return results.length===1?results[0]:null;
 }
 function coverageFor(id,start,feed,now){
  const receipt=feed?.partnerCoverage,seen=stamp(receipt?.checked_at),game=receipt?.games?.[String(id)];
  if(feed?.status==="unavailable"||receipt?.status!=="observed"||!game||!(seen<=now&&now-seen<=90*60000)||
     stamp(game.start)!==stamp(start)||!(now<stamp(start)))return null;
  return game;
 }
 function savedOnly(q,feed,now,context=undefined){
  const proof=context===undefined?root.DS5ModelCards?.lineContext?.(feed,now):context;
  return root.DS5ModelCards?.lineObservation?.(q,proof,now)?.status==="saved_only";
 }
 function pendingReason(game,feed,now){
  const info=coverageFor(game?.id,game?.start,feed,now);
  if(!info||!Array.isArray(info.teams)||info.teams.length)return "";
  if(info.reason==="fixture_not_listed"&&info.listed===false&&info.raw===0)
   return "The latest PrizePicks feed did not list this matchup.";
  if(info.reason==="no_eligible_standard_lines"&&info.listed===true&&info.raw>0)
   return "PrizePicks listed this game, but no two-sided standard lines qualified for points, rebounds, assists or PRA.";
  if(info.reason==="no_offers_returned"&&info.listed===true&&info.raw===0)
   return "PrizePicks listed this matchup without player lines.";
  return "";
 }
 function pregameMarkets(game,now){
  if(!game)return null;
  const isPast=started(game,now),tip=stamp(game.start);
  const ml=game.moneyline, money=(s)=>typeof s==="string"&&/^[+-][1-9][0-9]{2,4}$/.test(s);
  const mlSeen=stamp(ml?.observed_at);
  const hasMoney=money(ml?.away)&&money(ml?.home);
  const spread=ml?.spread, validSpread=Number.isFinite(spread?.away)&&spread.away!==0&&Math.abs(spread.away)<100&&spread.away===-spread.home;
  const validTotal=Number.isFinite(ml?.total)&&ml.total>0&&ml.total<=400;
  return !isPast&&ml?.book==="DraftKings"&&(hasMoney||validSpread||validTotal)&&
   gameId(ml.id)===gameId(game.id)&&orderedPair(ml.game,game)&&Math.abs(stamp(ml.start)-tip)<=60000&&
   stamp(ml.start)>now&&hasTime(mlSeen)&&mlSeen<=now&&now-mlSeen<120000?
   {id:ml.id,game:ml.game,start:ml.start,book:ml.book,observed_at:ml.observed_at,
    away:hasMoney?ml.away:null,home:hasMoney?ml.home:null,
    ...(validSpread?{spread}:{}),...(validTotal?{total:ml.total}:{})}:null;
 }
 function collect(source,request,now,{market={},frozen=null,sourceContext}={}){
  const game=resolve(source,request);
  if(!game)return {game:null,lines:[],moneyline:null};
  const isPast=started(game,now), tip=stamp(game.start), rows=new Map();
  if(sourceContext===undefined)sourceContext=request.league==="NBA"?root.DS5ModelCards?.lineContext?.(market.NBA,now):null;
  const lineClock=row=>stamp(row.latestLineObservedAt)||row.seen;
  // Keep the most recent exact standard quote per player, stat and source. A
  // same-time contradiction is withheld; never show two conflicting values.
  function insert(row){
   if(!clean(row.player)||!clean(row.market)||!validLine(row.line))return;
   // NFL can explicitly publish several standard thresholds for one market.
   // Keep those verified offers; NBA same-time contradictions stay withheld.
   const key=JSON.stringify([norm(row.player),row.market,row.book,...(request.league==="NFL"?[row.line]:[])]);
   const old=rows.get(key);
   if(!old||lineClock(row)>lineClock(old))rows.set(key,{...row,ambiguous:false});
   else if(lineClock(row)===lineClock(old)){
    if(old.ambiguous||old.line!==row.line)rows.set(key,{...old,ambiguous:true});
    else if(row.seen>old.seen||(row.seen===old.seen&&stamp(row.capturedAt)>stamp(old.capturedAt)))
     rows.set(key,{...row,ambiguous:false});
   }
  }
  const book="PrizePicks";
  if(request.league==="NFL"){
   for(const x of frozen?.rows||[]){
    const p=x.p,seen=stamp(p?.captured);
    if(gameId(x.game?.id)!==gameId(game.id)||p?.sport!=="NFL"||p.source!==book||p.marketTier!=="standard"||
     !p.playerId||!source.matchEvent?.(p,game)||!cutoffValid(seen,seen,tip,now))continue;
    const signal=root.DS5ModelCards?.nfl(p);
    insert({player:p.player,playerId:p.playerId,team:p.team,stat:p.stat,market:labels[p.stat]||p.stat,line:p.line,book,seen,capturedAt:p.captured,
     comparison:signal?{projection:p.projection,signal,estimate:signal.estimate,
      estimateLabel:signal.estimateLabel,estimateNote:signal.estimateNote,forecastCapturedAt:p.captured}:null,
     status:isPast?"Archived pregame lines":"Saved pregame lines"});
   }
   for(const p of source.picks||[]){
    const seen=stamp(p?.captured);
    if(p?.sport!=="NFL"||p.source!==book||p.marketTier!=="standard"||p.quoteOnly!==true||
     p.quoteVerified!==true||!p.quoteId||gameId(p.gameId)!==gameId(game.id)||
     !source.matchEvent?.(p,game)||!cutoffValid(seen,seen,tip,now))continue;
    insert({player:p.player,playerId:null,team:p.team,stat:p.stat,market:labels[p.stat]||p.stat,
     line:p.line,book,seen,capturedAt:p.captured,comparison:null,
     status:isPast?"Archived pregame lines":"Saved pregame lines"});
   }
  }else{
   for(const p of source.picks||[]){
    const modeled=p?.source===book&&p.marketTier==="standard";
    const archivedOnly=isPast&&p?.source==="PrizePicks archived standard"&&p.quoteOnly===true&&!!p.quoteId;
    if(p?.sport!=="NBA"||(!modeled&&!archivedOnly)||!Object.hasOwn(labels,p.stat)||stamp(p.start)!==tip)continue;
    if(modeled&&!source.matchEvent?.(p,game))continue;
    if(archivedOnly){
     const sides=[game.away_code,game.home_code].map(norm);
     if(!orderedPair(p.game,game)||!sides.every(Boolean)||sides[0]===sides[1]||
      norm(p.team)===norm(p.opponent)||!sides.includes(norm(p.team))||!sides.includes(norm(p.opponent)))continue;
    }
    const received=stamp(p.captured),seen=archivedOnly?received:stamp(p.quoteObservedAt);
    if(!cutoffValid(seen,received,tip,now))continue;
    insert({player:p.player,stat:p.stat,market:labels[p.stat],line:p.line,book,seen,capturedAt:p.captured,
     status:isPast?"Archived pregame lines":now-seen>=freshFor?"Saved pregame lines":"Current standard lines"});
   }
   for(const q of market?.NBA?.quotes||[]){
    const cutoff=stamp(q?.event_start),seen=stamp(q?.observed_at),received=stamp(q?.captured_at);
    if(q?.league!=="NBA"||(q.source!=="the_odds_api"&&!(cutoff===tip&&root.DS5ModelCards?.partnerQuote?.(q,[game.away_code,game.home_code])))||q.bookmaker!=="prizepicks"||q.is_standard!==true||
     !marketKeys.has(q.market_key)||gameId(q.canonical_game_id)!==gameId(game.id)||
     !orderedPair(q.matchup,game)||cutoff>tip||tip-cutoff>nearTip||
     !cutoffValid(seen,received,cutoff,now))continue;
    const observation=root.DS5ModelCards?.lineObservation?.(q,sourceContext,now)||null;
    const latestLineObservedAt=observation?.status==="current"?observation.observedAt:null;
    const lineSeen=latestLineObservedAt?stamp(latestLineObservedAt):seen;
    const comparison=root.DS5ModelCards?.nba(q,now,sourceContext)||null;
    const verified=comparison||root.DS5ModelCards?.nbaIdentity?.(q,now);
    const held=verified&&!comparison&&verified.team&&
      [game.away_code,game.home_code].includes(verified.team)&&
      q.model_attachment.away_team===game.away_code&&q.model_attachment.home_team===game.home_code;
    insert({player:q.player,stat:({player_points:"PTS",player_rebounds:"REB",player_assists:"AST",player_points_rebounds_assists:"PRA"})[q.market_key],market:labels[q.market_key],line:q.line,book,seen,capturedAt:q.captured_at,latestLineObservedAt,
      comparison,...(held?{playerId:verified.playerId,team:verified.team,rosterName:verified.forecastPlayer,
        paused:true,availability:q.model_attachment.availability?.status}:{}),
      status:isPast||now>=cutoff?"Archived pregame lines":market.NBA.status==="unavailable"||observation?.status==="saved_only"||now-lineSeen>=freshFor?"Saved pregame lines":"Current standard lines"});
   }
  }
  const lines=[...rows.values()].filter(row=>!row.ambiguous).sort((a,b)=>
   a.status.localeCompare(b.status)||a.player.localeCompare(b.player)||a.market.localeCompare(b.market)||a.line-b.line);
  const moneyline=pregameMarkets(game,now);
  return {game,lines,moneyline};
 }
 if(typeof module==="object"&&module.exports)module.exports={collect,resolve,pendingReason,savedOnly,pregameMarkets};
 if(!root.document)return;
 root.DS5GameLines={collect,resolve,pendingReason,savedOnly,pregameMarkets};
 const doc=root.document,c=(tag,cls,t)=>{const node=doc.createElement(tag);
  if(cls)node.className=cls;if(t!==undefined)node.textContent=t;return node};
 const dialog=c("dialog","ds5-game-lines");
 dialog.id="ds5-game-lines";dialog.setAttribute("aria-labelledby","ds5-game-lines-title");
 const close=c("button","ds5-game-lines-close","Close");close.type="button";
 close.setAttribute("autofocus","");
 const title=c("h2","","Game lines");title.id="ds5-game-lines-title";
 const head=c("header","ds5-game-lines-head"),content=c("div","ds5-game-lines-content");
 head.append(title,close);dialog.append(head,content);doc.body.append(dialog);
 let selected=null,opener=null;
 function line(title,subcategory,value){
  const item=c("li","ds5-game-lines-row"), info=c("div","");
  info.append(c("strong","",title),c("small","",subcategory));
  item.append(info,c("b","ds5-game-lines-value",String(value)));return item;
 }
 function render(){
  if(!selected)return;
  const source=root.DS5DashboardSource?.(), now=Date.now();
  const frozen=selected.league==="NFL"?root.DS5CurrentSlate?.frozenNFLBoard(source,now,{includeStarted:true}):null;
  const market=root.DS5MarketCacheSnapshot?.();
  const {game,lines,moneyline}=collect(source,selected,now,{market,frozen});
  const parts=[];
  if(!game){
   title.textContent="Game lines";
   parts.push(c("p","ds5-game-lines-empty","This matchup is not available in the current schedule."));
  }else{
   const away=game.away_name||game.away_code||game.away,home=game.home_name||game.home_code||game.home;
   title.textContent=away+" at "+home;
   const prediction=root.DS5GamePredictions?.detail(game,selected.league,now);
   if(prediction)parts.push(prediction);
   if(moneyline){
    const group=c("section","ds5-game-lines-section"), list=c("ul","ds5-game-lines-list");
    group.append(c("h3","",moneyline.spread||moneyline.total!=null?"Pregame team markets":"Team moneyline"),list);
    if(moneyline.away&&moneyline.home)list.append(line(away,moneyline.book+" · Moneyline",moneyline.away),
     line(home,moneyline.book+" · Moneyline",moneyline.home));
    if(moneyline.spread){
     const signed=x=>x>0?"+"+x:String(x);
     list.append(line(away,moneyline.book+" · Spread",signed(moneyline.spread.away)),
      line(home,moneyline.book+" · Spread",signed(moneyline.spread.home)));
    }
    if(moneyline.total!=null)list.append(line("Game total",moneyline.book+" · Over/Under",moneyline.total));
    parts.push(group);
   }else if(!started(game,now)){
    parts.push(c("p","ds5-game-lines-empty","No current verified team odds for this matchup."));
   }
   for(const heading of ["Current standard lines","Saved pregame lines","Archived pregame lines"]){
    const groupLines=lines.filter(x=>x.status===heading);
    if(!groupLines.length)continue;
    const section=c("section","ds5-game-lines-section"),list=c("ul","ds5-game-lines-list");
    section.append(c("h3","",heading+" ("+groupLines.length+")"));
    if(heading==="Archived pregame lines")section.append(c("p","ds5-game-lines-note","Pregame captures, not current prices."));
    if(heading==="Saved pregame lines")section.append(c("p","ds5-game-lines-note","Saved snapshot, not live prices."));
    if(typeof root.DS5PlayerMarketCard==="function"){
     const players=new Map(),deck=c("div","ds5-projection-deck");
     for(const r of groupLines){
      if(!players.has(r.player))players.set(r.player,[]);
      players.get(r.player).push({market:r.market,line:r.line,...(r.comparison||{
       projection:null,signal:{text:"Quote only",color:"neutral"},estimate:null,unknown:"Unavailable"})});
     }
     for(const [player,markets] of players){
      const captures=[...new Set(markets.map(m=>m.forecastCapturedAt).filter(Boolean))];
      const saved=captures.length?" · Model saved "+new Intl.DateTimeFormat("en-US",{timeZone:"America/New_York",month:"short",day:"numeric",hour:"numeric",minute:"2-digit"}).format(new Date(Math.max(...captures.map(stamp))))+" ET":"";
      deck.append(root.DS5PlayerMarketCard({player,context:"PrizePicks"+saved,markets}));
     }
     section.append(deck);
    }else{
     for(const r of groupLines)list.append(line(r.player,r.market+" · "+r.book,r.line));
     section.append(list);
    }
    parts.push(section);
   }
   const reason=selected.league==="NBA"?pendingReason(game,market?.NBA,now):"";
   if(!lines.length&&reason)parts.push(c("p","ds5-game-lines-empty",reason+" The bot will check again automatically."));
   else if(!lines.length)parts.push(c("p","ds5-game-lines-empty",source?.status==="loading"?
    "Loading published player lines…":"No verified standard player lines are available for this matchup."));
  }
  const scroll=content.scrollTop;
  content.replaceChildren(...parts);content.scrollTop=scroll;
 }
 function shut(){
  if(typeof dialog.close==="function")dialog.close();else{dialog.removeAttribute("open");restore();}
 }
 function restore(){
  const previous=selected;
  selected=null;
  const target=opener?.isConnected?opener:[...doc.querySelectorAll("[data-ds5-game-id]")].find(x=>
   x.dataset.ds5GameId===previous?.gameId&&x.dataset.ds5League===previous?.league);
  opener=null;target?.focus();
 }
 close.addEventListener("click",shut);
 dialog.addEventListener("close",restore);
 doc.addEventListener("ds5:open-game-lines",event=>{
  const detail=event.detail;
  if(!leagues.has(detail?.league)||!gameId(detail.gameId))return;
  opener=doc.activeElement;selected={gameId:gameId(detail.gameId),league:detail.league};
  render();content.scrollTop=0;
  if(!dialog.open){
   if(typeof dialog.showModal==="function")dialog.showModal();else dialog.setAttribute("open","");
  }
  close.focus();
 });
 for(const event of ["ds5:data-updated","ds5:market-cache-updated","ds5:roster-context-updated","ds5:game-predictions-updated"])doc.addEventListener(event,()=>{if(dialog.open)render();});
})(typeof window!=="undefined"?window:globalThis);
