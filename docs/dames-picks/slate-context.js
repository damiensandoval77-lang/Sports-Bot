/* Read-only slate context. Reuses published/cache-only data; never requests a provider. */
((root)=>{
 "use strict";
 const ttl=90*60000;
 const backupTtl=30*60000; // Original provider observation; publication never extends this.
 const dateTime=x=>Date.parse(x||"");
 const etDay=x=>new Intl.DateTimeFormat("en-CA",{timeZone:"America/New_York",year:"numeric",month:"2-digit",day:"2-digit"}).format(x);
 const clock=x=>new Intl.DateTimeFormat("en-US",{timeZone:"America/New_York",hour:"numeric",minute:"2-digit",timeZoneName:"short"}).format(x);
 const normalize=x=>String(x||"").normalize("NFKD").toLowerCase().replace(/[^a-z0-9]/g,"");
 const book={prizepicks:"PrizePicks",underdog:"Underdog",fanduel:"FanDuel",draftkings:"DraftKings"};
 function slate(games,now){
  return (games||[]).filter(g=>g.state==="scheduled"&&dateTime(g.start)>now&&etDay(dateTime(g.start))===etDay(now));
 }
 function frozenNFLBoard(source,now,{includeStarted=false,day=null}={}){
  const empty={rows:[],captured:0,covered:0,total:0};
  if(source?.league!=="NFL")return empty;
  const started=g=>g.state==="live"||g.state==="final"||dateTime(g.start)<=now;
  const selectedDay=/^\d{4}-\d{2}-\d{2}$/.test(day||"")?day:etDay(now);
  const games=(source.games||[]).filter(g=>Number.isFinite(dateTime(g.start))&&etDay(dateTime(g.start))===selectedDay&&
   (includeStarted?["scheduled","live","final"].includes(g.state):g.state==="scheduled"&&dateTime(g.start)>now));
  const captured=dateTime(source.nflFrozenCapture);
  // The original pregame receipt remains saved across Eastern midnight.
  // Its fixture and pre-kickoff time are checked separately below.
  const validCapture=t=>Number.isFinite(t)&&t<=now;
  if(!includeStarted&&!validCapture(captured))return {...empty,total:games.length};
  const ids=new Map();
  for(const g of games){const id=String(g.id||"");if(id)ids.set(id,ids.has(id)?null:g);}
  const rows=new Map(),ambiguous=new Set(),eligible=[],latestByGame=new Map();
  for(const p of source.picks||[]){
   if(p.sport!=="NFL"||p.source!=="PrizePicks"||p.marketTier!=="standard"||
      p.quoteOnly||p.chanceMethod!=="NFL_FROZEN_MODEL"||!p.playerId||!p.player||!p.stat||
      typeof p.line!=="number"||!Number.isFinite(p.line))continue;
   const game=ids.get(String(p.gameId||"")), received=dateTime(p.captured);
   if(!game||!validCapture(received)||received>=dateTime(game.start)||!source.matchEvent?.(p,game))continue;
   const archived=includeStarted&&started(game);
   if(!archived&&received!==captured)continue;
   eligible.push({p,game,received,archived});
   latestByGame.set(game.id,Math.max(latestByGame.get(game.id)??0,received));
  }
  for(const row of eligible){
   const {p,game,received}=row;
   if(received!==latestByGame.get(game.id))continue;
   const key=JSON.stringify([game.id,p.playerId,p.team,p.stat,p.line]);
   const old=rows.get(key);
   if(old&&(old.p.player!==p.player||old.p.projection!==p.projection||old.p.direction!==p.direction)){
    ambiguous.add(key);continue;
   }
   rows.set(key,row);
  }
  const sorted=[...rows].filter(([key])=>!ambiguous.has(key)).map(([,x])=>x)
    .sort((a,b)=>Number(a.archived)-Number(b.archived)||dateTime(a.game.start)-dateTime(b.game.start)||String(a.game.id).localeCompare(String(b.game.id))||
       a.p.player.localeCompare(b.p.player)||a.p.stat.localeCompare(b.p.stat)||a.p.line-b.p.line);
  return {rows:sorted,captured,covered:new Set(sorted.map(x=>String(x.game.id))).size,total:games.length,
   archivedCount:sorted.filter(x=>x.archived).length};
 }
 function lineCoverage(source, market, backup, now) {
  const games=slate(source?.games,now), ids=new Set(), books=new Set();
  let fresh=0, expired=0, observed=0, lastExpired=0, unassigned=0;
  const snapshot=market?.[source?.league];
  const match=(row)=>{
   const start=dateTime(row.event_start);
   const pair=String(row.matchup||"").split(" @ ").map(normalize);
   const match=games.filter(g=>dateTime(g.start)===start&&(String(g.id)===String(row.event_id)||
    (pair.length===2&&[g.away_name,g.away,g.away_code].map(normalize).includes(pair[0])&&
     [g.home_name,g.home,g.home_code].map(normalize).includes(pair[1]))));
   return match.length===1?match[0]:null;
  };
  for(const q of snapshot?.quotes||[]){
   const t=dateTime(q.observed_at),start=dateTime(q.event_start);
   if(q.is_standard!==true||typeof q.line!=="number"||!Number.isFinite(q.line)||!book[q.bookmaker]||
      (q.league&&q.league!==source.league)||!(start>now&&t<=now&&t<start&&etDay(start)===etDay(now)))continue;
   const g=match(q);
   if(now-t>ttl){if(g){expired++;lastExpired=Math.max(lastExpired,t);}continue;}
   if(!g){unassigned++;continue;}
   fresh++;ids.add(String(g.id));books.add(book[q.bookmaker]+" (market cache)");observed=Math.max(observed,t);
  }
  let backupCount=0;
  if(source?.league==="NBA"&&backup?.status==="VERIFIED_BACKUP_COMPARISONS"&&backup.date===etDay(now)&&
     backup?.calibrated===false&&Array.isArray(backup.rows)&&backup.rows.length<=32){
   for(const q of backup.rows){
    const t=dateTime(q.observed),start=dateTime(q.start);
    if(typeof q.line!=="number"||!Number.isFinite(q.line)||!(start>now&&t<=now&&t<start))continue;
    const matches=games.filter(g=>String(g.id)===String(q.gameId)&&dateTime(g.start)===start&&g.away_code===q.away&&g.home_code===q.home);
    if(matches.length!==1)continue;
    if(now-t>backupTtl){expired++;lastExpired=Math.max(lastExpired,t);continue;}
    backupCount++;ids.add(String(matches[0].id));books.add("PrizePicks API (backup sample)");observed=Math.max(observed,t);
   }
  }
  const status=!games.length?"No remaining pregame games today"
   :ids.size?"Fresh quotes in "+ids.size+" of "+games.length+" remaining games"
   :unassigned?"Quotes found, game coverage not verified"
   :expired?"Stale quotes only"
   :snapshot?.status==="empty"?"No fresh standard quotes for today's games"
   :snapshot?.status==="unavailable"?"Market cache unavailable"
   :snapshot?.status==="available"?"No fresh standard quotes matched today's games"
   :"Checking line sources";
  return {status, fresh, expired, backupCount, unassigned, covered:ids.size,total:games.length,observed,lastExpired,books:[...books],
   cacheError:snapshot?.status==="unavailable",sourceState:snapshot?.status??"loading"};
 }
 function verifiedAt(report,now){
  const at=dateTime(report?.report_issued_at);
  return report?.status==="OFFICIAL_NBA_REPORT_VERIFIED"&&report.injury_data_verified===true&&
   Array.isArray(report.players)&&report.players.length>0&&at<=now&&
   /^https:\/\/ak-static\.cms\.nba\.com\/referee\/injury\/Injury-Report_[A-Za-z0-9_.-]+\.pdf$/.test(report.source_pdf)?at:-Infinity;
 }
 function currentReport(report,now){return now-verifiedAt(report,now)<=ttl;}
 function listedStatus(injuries,p,g,now){
  const issued=dateTime(injuries?.report_issued_at), tip=dateTime(g?.start);
  const id=String(p?.playerId??p?.player_id??"");
  if(injuries?.status!=="OFFICIAL_NBA_REPORT_VERIFIED"||injuries.injury_data_verified!==true||
     !(issued<=now&&now-issued<=8*3600000&&Number.isFinite(tip))||
     !/^\d+$/.test(id)||!p.team||![g.away_code,g.home_code].includes(p.team))return null;
  const statuses=new Set((injuries.players||[]).filter(x=>String(x.player_id)===id&&x.team===p.team&&x.game_date===etDay(tip))
    .map(x=>String(x.status||"").trim().toUpperCase()));
  return statuses.size===1?[...statuses][0]:null;
 }
 function officialOut(injuries,p,g,now){
  return now<dateTime(g?.start)&&listedStatus(injuries,p,g,now)==="OUT";
 }
 function modelOnlyMatches(p,g){
  if(!p||!g||!g.away_name||!g.home_name||!g.away_code||!g.home_code)return false;
  const tip=dateTime(g.start);
  return Number.isFinite(tip)&&tip===dateTime(p.start)&&
    p.game===g.away_name+" @ "+g.home_name&&[g.away_code,g.home_code].includes(p.team);
 }
 function stories(s,injuries,changes,now) {
  const games=slate(s.games,now), issued=dateTime(injuries?.report_issued_at), day=etDay(now);
  if(s.league!=="NBA"||injuries?.status!=="OFFICIAL_NBA_REPORT_VERIFIED"||injuries?.injury_data_verified!==true||
     !(issued<=now&&now-issued<=12*3600000)||!/^https:\/\/ak-static\.cms\.nba\.com\/referee\/injury\/Injury-Report_[A-Za-z0-9_.-]+\.pdf$/.test(injuries?.source_pdf||""))return [];
  const priorities={OUT:3,DOUBTFUL:2,QUESTIONABLE:1};
  const byTeam=new Map(), seen=new Set();
  for(const p of injuries.players||[]){
   const name=String(p.player||"").trim(), id=String(p.player_id||"");
   const status=String(p.status||"").toUpperCase();
   if(p.game_date!==day||!priorities[status]||!name||!/^\d+$/.test(id))continue;
   const g=games.filter(g=>g.away_code===p.team||g.home_code===p.team);
   if(g.length!==1)continue;
   const stat=(s.formPlayers||[]).find(x=>String(x.player_id)===id&&x.team===p.team);
   const minutes=stat?.metrics?.MIN?.l5;
   const role=typeof minutes==="number"&&Number.isFinite(minutes)&&minutes>=12&&minutes<=60?minutes:null;
   if(role===null)continue;
   const transition=[...(changes?.events||[]),...(changes?.new_changes||[])].some(e=>
    e.official===true&&e.source==="OFFICIAL_NBA_REPORT"&&e.game_date===day&&String(e.player_id)===id&&e.team===p.team&&
    String(e.status||"").toUpperCase()===status&&String(e.previous_status||"").toUpperCase()!==status&&
    dateTime(e.reported_at)<=issued&&issued-dateTime(e.reported_at)<=6*3600000);
   const key=id+"|"+p.team;if(seen.has(key))continue;seen.add(key);
   const item={title:name+" "+status.toLowerCase(),meta:p.team+" · "+g[0].away_code+" @ "+g[0].home_code+" · NBA report "+clock(issued),
    why:role.toFixed(1)+" minutes per game over the last five. "+(status==="OUT"?
     "Minutes and opportunities can shift to teammates.":"The rotation is not confirmed; recheck before tip."),
    href:injuries.source_pdf,score:role+priorities[status]*5+(transition?15:0)};
   if(!byTeam.has(p.team)||byTeam.get(p.team).score<item.score)byTeam.set(p.team,item);
  }
  return [...byTeam.values()].sort((a,b)=>b.score-a.score||a.title.localeCompare(b.title)).slice(0,3);
 }
 function publishedBackup(previous, incoming, now){
  const t=dateTime(incoming?.publishedAt);
  if(incoming?.status!=="VERIFIED_BACKUP_COMPARISONS"||incoming.calibrated!==false||
     !Array.isArray(incoming.rows)||incoming.rows.length>32||!Number.isFinite(t)||t>now||
     incoming.date!==etDay(t))return previous;
  const old=dateTime(previous?.publishedAt);
  return !Number.isFinite(old)||t>old?incoming:previous;
 }
 if(typeof module!=="undefined"&&module.exports)module.exports={currentReport,lineCoverage,stories,slate,officialOut,listedStatus,modelOnlyMatches,publishedBackup,frozenNFLBoard};
 if(typeof document==="undefined")return;
 const box=root.document?.querySelector(".ds5-main"),side=document.querySelector(".ds5-sidebar"),top=document.querySelector("#ds5-top-five");
 if(!box||!side||!top)return;
 const node=(tag,text)=>{const e=document.createElement(tag);if(text)e.textContent=text;return e;};
 const primary=node("section"),news=node("section");
 primary.id="ds5-line-freshness";primary.className="ds5-slate-context";primary.setAttribute("aria-label","Line freshness and coverage");
 if(new URLSearchParams(location.search).get("diagnostics")!=="1"){primary.hidden=true;primary.style.display="none";}
 news.id="ds5-around-slate";news.className="ds5-slate-context ds5-around-slate";news.setAttribute("aria-label","Around the Slate");
 const scrollPos=()=>{if(document.body.dataset.appShell==="simple")return;if(matchMedia("(max-width: 720px)").matches)top.after(news);else side.querySelector(".ds5-side-footer")?.before(news);};
 const mq=matchMedia("(max-width: 720px)");mq.addEventListener("change",scrollPos);scrollPos();top.before(primary);
 if(document.body.dataset.appShell==="simple")top.after(news);
 const state={market:null,backup:null,injuries:null,changes:null,native:null};
 root.DS5CurrentSlate={modelOnlyMatches,frozenNFLBoard};
 root.DS5OfficialAvailability={fresh:(now=Date.now())=>currentReport(state.injuries,now),
  // For the Today list only. Never change original forecasts or infer a DNP.
  listed:(p,g,now)=>listedStatus(state.injuries,p,g,now),
  permits:(player,team,start,now)=>{
   if(!currentReport(state.injuries,now))return false;
   const day=etDay(dateTime(start)),rows=state.injuries.players.filter(x=>x.game_date===day);
   return rows.some(x=>x.team===team)&&rows.filter(x=>String(x.player_id)===String(player)&&x.team===team)
    .every(x=>["AVAILABLE","PROBABLE"].includes(String(x.status).trim().toUpperCase()));
  },out:(p,g,now)=>officialOut(state.injuries,p,g,now)};
 let cacheStamp=0,lastPrimary="",lastNews="", pullBusy=false,recheckQueued=false;
 async function read(path){
  try{const out=await fetch(new URL(path,location.href),{cache:"no-store",signal:AbortSignal.timeout(7000)});return out.ok?await out.json():null;}catch{return null;}
 }
 function applyVerifiedInjuries(injuries,now=Date.now()){
  if(verifiedAt(injuries,now)<=verifiedAt(state.injuries,now))return;
  state.injuries=injuries;
  render();
  document.dispatchEvent(new Event("ds5:data-updated"));
 }
 async function refreshContext(){
  if(pullBusy)return;
  pullBusy=true;
  // A slow optional slate feed must not hold an already-verified injury report.
  const [backup,,changes,native]=await Promise.all([read("nba-free-backup.json"),
   read("../injury_context.json").then(injuries=>applyVerifiedInjuries(injuries)),
   read("../free_nba_injury_watch.json"),read("../prizepicks_refresh_health.json")]);
  const next=publishedBackup(state.backup,backup,Date.now());
  if(next!==state.backup){state.backup=next;document.dispatchEvent(new CustomEvent("ds5:backup-snapshot-updated",{detail:next}));}
  state.changes=changes??state.changes;state.native=native??state.native;
  cacheStamp=Date.now();pullBusy=false;render();
  document.dispatchEvent(new Event("ds5:data-updated"));
  if(recheckQueued){recheckQueued=false;refreshContext();}
 }
 function render(){
  const source=root.DS5DashboardSource?.();if(!source)return;
  const now=Date.now(), q=lineCoverage(source,state.market,state.backup,now), frozen=frozenNFLBoard(source,now);
  const lastAttempt=dateTime(state.native?.checked_at);
  const nativeFailure=source.league==="NBA"&&state.native?.source==="native_prizepicks_public"&&
   state.native?.status==="NATIVE_REFRESH_FAILED_PRIOR_SNAPSHOT_PRESERVED"&&state.native?.fresh_quotes_published===false&&
   lastAttempt<=now&&etDay(lastAttempt)===etDay(now)?state.native:null;
  const content=[q.status,q.fresh,q.backupCount,q.observed,q.expired,q.lastExpired,q.unassigned,q.books,q.cacheError,nativeFailure,frozen.rows.length,frozen.captured,frozen.covered,frozen.total];
  const primaryKey=JSON.stringify(content);
  if(lastPrimary!==primaryKey){
   lastPrimary=primaryKey;
   const title=node("h2","Line freshness");
   const signal=node("strong",source.status==="loading"&&q.total===0?"Loading today's schedule…":q.status);
   const notes=[
    q.observed?"Newest observation: "+clock(q.observed)+". "+q.books.join(" · ")+".":null,
    q.fresh?q.fresh+" verified market quote"+(q.fresh===1?"":"s")+" matched to today's games.":null,
    q.backupCount?q.backupCount+" sample backup comparisons (not the full board).":null,
    q.expired?q.expired+" older quote"+(q.expired===1?"":"s")+" hidden. Last expired observation: "+clock(q.lastExpired)+".":null,
    nativeFailure?"Latest native PrizePicks refresh ("+clock(lastAttempt)+"): "+
     (Number.isInteger(nativeFailure.http_status)?"HTTP "+nativeFailure.http_status:"request failed")+"; no fresh quotes published.":null,
    q.cacheError&&q.covered?"Market cache unavailable; only verified backup coverage is shown.":null,
    frozen.rows.length?frozen.rows.length+" saved NFL standard lines in "+frozen.covered+" of "+frozen.total+
      " remaining games. Captured "+clock(frozen.captured)+". See Today’s Player Props; these are not current market quotes.":null,
    "Fresh lines are not picks. Top 5 still requires a qualifying calibrated estimate."
   ].filter(Boolean);
   const movement=node("a","Line history");movement.href="line-history.html";
   primary.replaceChildren(title,signal,...notes.map(x=>node("p",x)),movement);
  }
  const items=stories(source,state.injuries,state.changes,now), key=JSON.stringify([source.league,items,source.status]);
  if(lastNews===key)return;lastNews=key;
  const provider=source.league==="NFL"?"Official NFL injury report":"Official NBA injury report";
  const info=node("a",provider);info.href=source.league==="NFL"?"https://www.nfl.com/injuries/":"https://www.nba.com/players/injury-report";
  const title=node("h2","Around the Slate");
  if(!items.length)news.replaceChildren(title,node("p",source.status==="loading"?"Checking today's official updates…":"No verified slate-relevant updates to highlight."),info);
  else{
   const cards=items.map(s=>{
    const a=node("a","NBA injury report");a.href=s.href;
    const card=node("article");card.append(node("h3",s.title),node("small",s.meta),node("p",s.why),a);
    return card;
   });
   news.replaceChildren(title,node("p","Rotation news that could affect today's projections."),...cards);
  }
 }
 document.addEventListener("ds5:market-cache-updated",e=>{state.market=e.detail;render();});
 const snapshot=root.DS5MarketCacheSnapshot?.();if(snapshot)state.market=snapshot;
 document.addEventListener("ds5:data-updated",render);
 document.addEventListener("ds5:recheck-published-lines",()=>{if(pullBusy)recheckQueued=true;else refreshContext();});
 document.addEventListener("visibilitychange",()=>{if(!document.hidden){render();if(Date.now()-cacheStamp>=60000)refreshContext();}});
 setInterval(()=>{if(!document.hidden){render();if(Date.now()-cacheStamp>=60000)refreshContext();}},15000);
 render();refreshContext();
})(typeof window!=="undefined"?window:globalThis);
