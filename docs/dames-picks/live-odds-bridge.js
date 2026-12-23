/* DS5 verified market board: read-only published GitHub NBA and Cloudflare NFL quotes, never a provider request.
   Model evidence is a separate exact pregame attachment; never inferred from a quote. */
(()=>{
 "use strict";
 const root=document.querySelector(".ds5-main");
 if(!root)return;
 const NBA_MARKETS={player_points:"Points",player_rebounds:"Rebounds",player_assists:"Assists",
  player_points_rebounds_assists:"Points + rebounds + assists"};
 const NBA_STANDARD_MARKETS=new Set(Object.keys(NBA_MARKETS));
 const API="https://dames-picks-staging.damiensandoval77.workers.dev";
 const el=(tag,className,text)=>{const node=document.createElement(tag);
   if(className)node.className=className;if(text!==undefined)node.textContent=text;return node};
 const section=el("section","ds5-odds-market");section.id="ds5-odds-market";
 section.setAttribute("aria-label","Verified live provider market quotes");
 const head=el("header","ds5-odds-head");
 const title=el("div");title.append(el("h2","","LIVE MARKET LINES"),
   el("p","","Verified standard lines · matching pregame projections · uncalibrated model estimates"));
 const actions=el("div","ds5-odds-actions");
 const league=el("select","");league.setAttribute("aria-label","Select sport for verified provider lines");
 for(const name of ["NBA","NFL"]){const opt=el("option","",name);opt.value=name;league.append(opt)}
 const refresh=el("button","","Recheck published lines");refresh.type="button";
 const link=el("a","","Full Market Explorer");
 link.href=API+"/dames-picks/market-explorer.html";
 link.rel="noopener noreferrer";link.target="_blank";
 const history=el("a","","Line History");history.href="line-history.html";
 actions.append(league,refresh,history,link);head.append(title,actions);
 const status=el("p","ds5-odds-status","Checking published snapshots for verified standard lines…");
 status.setAttribute("role","status");
 const grid=el("div","ds5-odds-rows");
 section.append(head,status,grid);
 const mainTitle=root.querySelector(".ds5-titlebar");
 if(mainTitle)mainTitle.after(section);else root.prepend(section);
 const state={NBA:[],NFL:[],lastFetch:null,loading:false,error:null};
 const health={NBA:{status:"loading",quotes:[]},NFL:{status:"loading",quotes:[]}};
 const publicSnapshot=()=>Object.fromEntries(Object.entries(health).map(([k,v])=>[k,{...v,quotes:[...v.quotes]}]));
 window.DS5MarketCacheSnapshot=publicSnapshot;
 const readableTime=iso=>{const d=Date.parse(iso||"");
  return Number.isFinite(d)?new Intl.DateTimeFormat("en-US",{
    timeZone:"America/New_York",month:"short",day:"numeric",hour:"numeric",minute:"2-digit"
  }).format(new Date(d))+" ET":"time unavailable"};
 function valid(p,now,sourceContext){
  const observation=p?.league==="NBA"?window.DS5ModelCards?.lineObservation?.(p,sourceContext,now):null;
  if(observation?.status==="saved_only")return false;
  const seen=Date.parse(observation?.status==="current"?observation.observedAt:p?.observed_at);
  return p&&p.is_standard===true&&["prizepicks","underdog","fanduel","draftkings"].includes(p.bookmaker)&&
    Number.isFinite(Number(p.line))&&p.line!==null&&typeof p.player==="string"&&
    typeof p.market_key==="string"&&Number.isFinite(Date.parse(p.event_start))&&
    Date.parse(p.event_start)>now&&Number.isFinite(seen)&&
    seen>now-(p.league==="NBA"&&p.bookmaker==="prizepicks"?30:90)*60000&&seen<=now&&seen<Date.parse(p.event_start);
 }
 function renderNBACards(quotes,now,sourceContext){
  const card=window.DS5PlayerMarketCard;
  if(typeof card!=="function")return false;
  const groups=new Map();
  for(const q of quotes){
   // These source quotes intentionally do not establish player/team identity.
   // Group only identical vendor display labels within the same event and source.
   const key=JSON.stringify([q.canonical_game_id,q.event_id,q.event_start,q.matchup,q.source,q.bookmaker]);
   if(!groups.has(key))groups.set(key,{game:q,players:new Map()});
   const {players}=groups.get(key), player=q.player.trim();
   if(!players.has(player))players.set(player,[]);
   const comparison=window.DS5ModelCards?.nba(q,now,sourceContext);
   players.get(player).push({market:NBA_MARKETS[q.market_key],line:q.line,
    ...(comparison||{projection:null,signal:{text:"Quote only",color:"neutral"},estimate:null,unknown:"Unavailable"})});
  }
  for(const {game,players} of groups.values()){
   const group=el("section","ds5-projection-game ds5-nba-live-game");
   group.style.gridColumn="1 / -1";
   const heading=el("div","ds5-projection-game-head");
   heading.append(el("h3","",game.matchup),el("span","ds5-projection-game-status","Standard pregame"));
   const deck=el("div","ds5-projection-deck");
   for(const [player,markets] of players)deck.append(card({player,context:"PrizePicks",markets,className:"ds5-nba-live-player"}));
   group.append(heading,deck);grid.append(group);
  }
  return true;
 }
 function render(){
  // The modern shell consumes only the read-only cache API and update event.
  // Its legacy market section is permanently hidden. Building a second full
  // copy of several hundred cards before every publish blocks the real board
  // and can delay feed parsing/timers. Keep the hidden refresh control and
  // snapshot unchanged, but skip the unused renderer from initial load onward.
  if(document.body?.dataset?.appShell==="simple"){
   if(grid.childElementCount)grid.replaceChildren();
   return;
  }
  const sport=league.value,quotes=state[sport],now=Date.now();
  const sourceContext=sport==="NBA"?window.DS5ModelCards?.lineContext?.(health.NBA,now):null;
  const fresh=quotes.filter(q=>valid(q,now,sourceContext));
  link.hidden=sport==="NBA";history.href=sport==="NFL"?"nfl-line-history.html":"line-history.html";
  grid.replaceChildren();
  if(state.loading&&!state.lastFetch){status.textContent="Reading published market data…";return}
  if(health[sport].status==="unavailable"){status.textContent="Market cache unavailable for "+sport+". No unverified lines shown.";return}
  status.textContent=fresh.length
   ?fresh.length+" source-verified standard "+sport+" market rows · last cache check "+readableTime(state.lastFetch)
   :"No recent source-verified standard "+sport+" lines are available. Unverified lines are not displayed.";
  if(sport==="NBA"&&renderNBACards(fresh,now,sourceContext))return;
  for(const q of (sport==="NBA"?fresh:fresh.slice(0,4))){
    const row=el("article","ds5-odds-row");
    const player=el("div","ds5-odds-player");
    player.append(el("strong","",q.player),el("small","",q.matchup||"Upcoming game"));
    const market=el("div","ds5-odds-market-info");
    market.append(el("strong","",q.market_key.replaceAll("_"," ").replace(/^player /i,"")),
      el("small","",q.bookmaker+" · "+readableTime(q.observed_at)));
    const number=el("strong","ds5-odds-line",String(q.line));
    row.append(player,market,number);grid.append(row);
  }
  if(sport!=="NBA"&&fresh.length>4)grid.append(el("p","ds5-odds-more",
    "Showing 4 of "+fresh.length+" verified lines · open Market Explorer for all"));
 }
 async function get(sport){
   if(sport==="NBA")await window.DS5ModelCards?.loadRoster();
   const ctl=new AbortController();const timer=setTimeout(()=>ctl.abort(),10000);
   try{
    const url=sport==="NBA"?"../nba_odds_github_board.json":API+"/api/v1/odds/board?league="+sport+"&limit=100";
    const response=await fetch(url,{
      cache:"no-store",signal:ctl.signal});
    if(!response.ok)throw Error("Market cache unavailable");
    const json=await response.json();
    if(sport==="NBA"){
     if(json?.schema!==1||!["the_odds_api","nba_standard_board"].includes(json.source)||!Array.isArray(json.quotes))throw Error("Invalid NBA published board");
     health.NBA.partnerCoverage=json.partner_coverage||null;
     health.NBA.attempts=Array.isArray(json.attempts)?json.attempts:[];
     if(json.quotes.some(q=>q?.model_attachment?.prequote_review))await window.DS5ModelCards?.loadReviews?.();
     return json.quotes.filter(q=>q.league==="NBA"&&(q.source==="the_odds_api"||window.DS5ModelCards?.partnerQuote?.(q))&&q.bookmaker==="prizepicks"&&NBA_STANDARD_MARKETS.has(q.market_key)&&typeof q.canonical_game_id==="string"&&q.canonical_game_id.length>0&&typeof q.event_id==="string"&&q.event_id.length>0&&typeof q.matchup==="string"&&q.matchup.trim()&&typeof q.player==="string"&&q.player.trim()&&q.model_projection===null&&q.hit_estimate===null&&q.grade===null&&q.player_identity_verified===false&&Number.isFinite(Date.parse(q.captured_at))&&Date.parse(q.observed_at)<=Date.parse(q.captured_at)&&Date.parse(q.captured_at)<=Date.now()&&Date.parse(q.captured_at)<Date.parse(q.event_start));
    }
    if(!json||!Array.isArray(json.quotes)||!["available","no_recent_standard_lines"].includes(json.status))throw Error("Invalid or unavailable market board");
    return json.quotes;
   }finally{clearTimeout(timer)}
 }
 async function update(){
  if(state.loading)return;
  state.loading=true;refresh.disabled=true;render();
  const all=await Promise.allSettled([get("NBA"),get("NFL")]);
  let succeeded=false;
  for(const [i,sport] of ["NBA","NFL"].entries()){
   if(all[i].status==="fulfilled"){
    state[sport]=all[i].value;succeeded=true;
    const rows=state[sport];
    const older=(health[sport].quotes||[]).filter(q=>Date.parse(q.observed_at)<=Date.now()-90*60000);
    health[sport]={...health[sport],status:rows.length?"available":"empty",quotes:rows.length?rows:older};
   }else{
    state[sport]=[];
    // A cache failure cannot renew, revoke or replace an earlier NBA observation.
    health[sport]=sport==="NBA"?{...health.NBA,status:"unavailable"}:{status:"unavailable",quotes:[]};
   }
  }
  state.lastFetch=succeeded?new Date().toISOString():state.lastFetch;
  state.error=!succeeded;
  state.loading=false;refresh.disabled=false;render();
  document.dispatchEvent(new CustomEvent("ds5:market-cache-updated",{detail:publicSnapshot()}));
 }
 league.addEventListener("change",render);
 document.addEventListener("ds5:roster-context-updated",render);
 refresh.addEventListener("click",()=>{update();document.dispatchEvent(new Event("ds5:recheck-published-lines"));});
 document.addEventListener("visibilitychange",()=>{if(!document.hidden&&
  (!state.lastFetch||Date.now()-Date.parse(state.lastFetch)>60000))update()});
 setInterval(()=>{if(!document.hidden)update()},60000);
 update();
})();
