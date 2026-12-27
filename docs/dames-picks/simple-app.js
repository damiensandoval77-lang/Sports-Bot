/* Five destinations, one sport, one history owner. Data adapters remain read-only. */
(() => {
 "use strict";
 const scoreValue=value=>Number.isInteger(value)&&value>=0;
 function liveScoreCards(source,now=Date.now()){
  const games=Array.isArray(source?.games)?source.games:[];
  const ids=new Map();
  for(const game of games){
   const id=String(game?.id??"");if(id)ids.set(id,(ids.get(id)||0)+1);
  }
  return games.filter(g=>{
   const start=Date.parse(g?.start),id=String(g?.id??"");
   return ids.get(id)===1&&Number.isFinite(start)&&
    (g.state==="live"||(start>=now-86400000&&start<=now+7*86400000));
  }).map(g=>{
   const start=Date.parse(g.start), state=g.state==="live"?"live":g.state==="final"?"final":start>now?"upcoming":"waiting";
   const showScore=["live","final"].includes(state)&&scoreValue(g.awayScore)&&scoreValue(g.homeScore);
   return {id:String(g.id),start,state,away:g.away_code||g.away||g.away_name||"Away",
    home:g.home_code||g.home||g.home_name||"Home",awayScore:showScore?g.awayScore:null,
    homeScore:showScore?g.homeScore:null,observedAt:g.observedAt??null,
    verifiedScheduleFinal:g.verifiedScheduleFinal===true};
  }).sort((a,b)=>{
   const rank={live:0,waiting:1,upcoming:2,final:3},order=rank[a.state]-rank[b.state];
   return order||(a.state==="final"?b.start-a.start:a.start-b.start)||a.id.localeCompare(b.id);
  });
 }
 // A teamless quote-only receipt may share a display group with exactly one
 // observed name. Never assign its underlying player or team identity.
 function nativeSavedLineKey(p,players,sides,normalizeTeam,normalizeName){
  const name=normalizeName(p?.player),team=normalizeTeam(p?.team);
  if(!name)return null;
  if(sides.has(team))return team+"|"+name;
  if(p?.sport!=="NBA"||p.quoteOnly!==true||p.quoteVerified!==true||p.playerId!==null||p.team)return null;
  const hits=players.filter(q=>normalizeName(q.player)===name&&sides.has(normalizeTeam(q.team)));
  return hits.length===1?normalizeTeam(hits[0].team)+"|"+name:"quote|"+name;
 }
 if(typeof module==="object"&&module.exports){module.exports={liveScoreCards,nativeSavedLineKey};return;}
 if(document.body.dataset.appShell!=="simple")return;
 const $=s=>document.querySelector(s);
 const make=(tag,cls,text)=>{const node=document.createElement(tag);if(cls)node.className=cls;if(text!==undefined)node.textContent=text;return node;};
 const names={today:"Today",players:"Players",slip:"Slip",live:"Live",results:"Results"};
 const aliases={home:"today",board:"today",player:"players",tracker:"live",saved:"results"};
 const normalize=v=>Object.hasOwn(names,v)?v:aliases[v]||"today";
 const sport=()=>$(".sport-nav .selected")?.textContent.trim()==="NFL"?"NFL":"NBA";
 function install(){
  const wrap=$("main.wrap"),bar=$(".topbar");if(!wrap||!bar)return;
  const legacy=make("div");legacy.id="app-legacy";legacy.hidden=true;
  // Keep data renderers connected; their original presentation has no route.
  legacy.append(...wrap.children);wrap.append(legacy);
  const app=make("div","simple-app");app.id="simple-app";wrap.append(app);
  const panels={};
  for(const [id,name] of Object.entries(names)){
   const panel=make("section","simple-view");panel.id="app-"+id;panel.hidden=true;
   panel.setAttribute("aria-labelledby","app-"+id+"-title");panels[id]=panel;app.append(panel);
  }
  const headerRow=make("div","simple-header-row"),brand=make("a","simple-brand","Dame’s Picks");
  brand.href="?view=today";brand.setAttribute("aria-label","Dame's Picks home");
  const leagueNav=$(".sport-nav");
  // Retain the hidden search input used by the connected player adapter.
  const originalSearch=$(".topbar .searchbox");if(originalSearch)legacy.append(originalSearch);
  headerRow.append(brand);if(leagueNav)headerRow.append(leagueNav);
  const nav=make("nav","simple-nav simple-bottom-nav");nav.id="app-navigation";nav.setAttribute("aria-label","Main navigation");
  const iconPaths={today:"M4 5h16v15H4z M8 3v4 M16 3v4 M4 10h16 M8 14h2 M14 14h2",
   players:"M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2 M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8 M17 4a4 4 0 0 1 0 7 M22 21v-2a4 4 0 0 0-3-3.9",
   slip:"M6 3h12v18l-3-2-3 2-3-2-3 2z M9 7h6 M9 11h6",
   live:"M9 6l9 6-9 6z M4 6v12",results:"M4 3v18h17 M8 16v-4 M13 16V8 M18 16V5"};
  const navButtons={};
  for(const [id,label] of Object.entries(names)){
   const button=make("button");button.type="button";button.dataset.appView=id;button.setAttribute("aria-label",label);
   const icon=document.createElementNS("http://www.w3.org/2000/svg","svg"),path=document.createElementNS("http://www.w3.org/2000/svg","path");
   icon.classList.add("simple-nav-icon");icon.setAttribute("viewBox","0 0 24 24");icon.setAttribute("aria-hidden","true");icon.setAttribute("focusable","false");
   path.setAttribute("d",iconPaths[id]);icon.append(path);button.append(icon,make("span","simple-nav-label",label));
   button.setAttribute("aria-controls","app-"+id);button.addEventListener("click",()=>open(id));
   navButtons[id]=button;nav.append(button);
  }
  const slipCount=make("span","simple-slip-count","0");slipCount.id="app-slip-count";slipCount.hidden=true;slipCount.setAttribute("aria-hidden","true");navButtons.slip.append(slipCount);
  const slipCountStatus=make("span","simple-visually-hidden");slipCountStatus.id="app-slip-count-status";slipCountStatus.setAttribute("role","status");slipCountStatus.setAttribute("aria-live","polite");slipCountStatus.setAttribute("aria-atomic","true");
  let previousSlipCount=-1;
  function updateSlipCount(value){
   const reported=Number.isSafeInteger(value)&&value>=0?value:window.DamesSlipBuilder?.count?.();
   const total=Number.isSafeInteger(reported)&&reported>=0?reported:0;
   slipCount.textContent=total>99?"99+":String(total);slipCount.hidden=total===0;
   if(previousSlipCount!==total&&previousSlipCount!==-1)slipCountStatus.textContent="Slip contains "+total+" "+(total===1?"pick":"picks")+".";
   previousSlipCount=total;
  }
  document.addEventListener("dames:slip-changed",event=>updateSlipCount(event.detail?.count));
  bar.replaceChildren(headerRow);bar.classList.add("simple-header");document.body.append(nav,slipCountStatus);
  const skip=make("a","simple-skip","Skip to content");skip.href="#simple-app";bar.before(skip);app.tabIndex=-1;
  function heading(view,copy){
   const head=make("header","simple-view-heading"),title=make("h1","",names[view]);
   title.id="app-"+view+"-title";title.tabIndex=-1;head.append(title);
   if(copy)head.append(make("p","",copy));panels[view].append(head);return head;
  }
  heading("players");
  const search=$(".mobile-search");if(search){search.classList.add("simple-player-search");panels.players.append(search);}
  const searchInput=$("#mobile-player-search");
  if(searchInput){searchInput.type="search";searchInput.setAttribute("autocomplete","off");searchInput.placeholder="Search a player";}
  function setPlayerQuery(value){
   const setter=window.DS5DashboardSource?.()?.setPlayerSearchQuery;
   if(typeof setter==="function")setter(value);else if(searchInput)searchInput.value=value;
  }
  const searchStatus=make("p","simple-search-status");searchStatus.id="app-player-search-status";searchStatus.setAttribute("role","status");
  panels.players.append(searchStatus);
  const playerDetail=make("div","simple-player-detail");playerDetail.id="app-player-detail";
  const recent=$('[aria-label="Recent game performance"]');
  for(const node of [$("#intelligence"),$("#lab"),recent])if(node)playerDetail.append(node);
  const playerEvidence=playerDetail.querySelector("#player-evidence"),splits=$("#splits");if(splits)(playerEvidence||playerDetail).append(splits);
  const ai=$("#ai");
  if(ai){
   const disclosure=make("details","simple-disclosure simple-player-ai");disclosure.id="app-player-ai";
   disclosure.append(make("summary","","Dame’s AI"),ai);(playerEvidence||playerDetail).append(disclosure);
  }
  panels.players.append(playerDetail);
  const playerEmpty=make("div","simple-empty");playerEmpty.id="app-player-empty";
  playerEmpty.append(make("h2","","Who are you looking at?"),make("p","","Search above or open a player from Today."));panels.players.append(playerEmpty);
  heading("slip");
  const slipBuilder=make("div");slipBuilder.id="slip-builder-mount";
  const slipResearch=make("div","simple-secondary-stack");slipResearch.id="app-slip-research";
  panels.slip.append(slipBuilder,slipResearch);
  let playerMissing=false;
  function updatePlayer(){
   const selected=window.DS5DashboardSource?.()?.selectedPlayer;
   playerDetail.hidden=!selected||playerMissing;playerEmpty.hidden=!!selected&&!playerMissing;
   if(selected&&!playerMissing)searchStatus.textContent="";
  }
  function searchFeedback(){
   const s=window.DS5DashboardSource?.(),query=searchInput?.value.trim();
   if(!query)return;
   const clean=x=>String(x||"").normalize("NFKD").toLowerCase().replace(/[^a-z0-9]/g,"");
   const lookup=s?.playerLookup;
   playerMissing=!(lookup?.matched===true&&lookup.league===s?.league&&
    clean(lookup.query)===clean(query)&&clean(s?.selectedPlayer)===clean(query));
   updatePlayer();
   if(playerMissing)searchStatus.textContent=s?.status==="loading"?"Player data is loading. Try again in a moment.":"No matching "+sport()+" player. Choose a name from the suggestions.";
  }
  searchInput?.addEventListener("dames:player-search-committed",searchFeedback);
  heading("live");
  const liveStatus=make("p","simple-live-status");liveStatus.setAttribute("role","status");
  const liveBoard=make("div","simple-live-board");liveBoard.id="app-live-board";
  const tracker=make("details","simple-disclosure simple-live-tracker");
  tracker.id="app-live-tracker";tracker.append(make("summary","","Advanced tracker"));
  const liveDetail=make("section","simple-native-live");liveDetail.id="app-live-game-detail";liveDetail.hidden=true;
  const detailHead=make("div","simple-native-live-head"),detailTitle=make("h2","","Live game");
  detailTitle.tabIndex=-1;
  const detailBack=make("button","","All games");detailBack.type="button";
  detailHead.append(detailTitle,detailBack);
  const detailScore=make("p","simple-native-live-score"),detailNote=make("p","simple-live-status"),detailPlayers=make("div","simple-native-live-players");
  detailNote.setAttribute("role","status");
  const detailMore=make("button","simple-native-live-more");detailMore.type="button";detailMore.hidden=true;
  liveDetail.append(detailHead,detailScore,detailNote,detailPlayers,detailMore);
  panels.live.append(liveStatus,liveDetail,liveBoard,tracker);
  let nativePick=null,liveBox=null,boxAt=0,boxBusy=null,nativeLimit=10,nativeSignature="",liveTrigger=null,nativeCarry=null,nativeCarryCache=null;
  const partnerContext=(route,player=false)=>{
   const s=window.DS5DashboardSource?.();if(!s)return {league:sport()};
   if(route)return {fixture:route,picks:s.picks,league:s.league};
   const p=s.selectedPick;if(!player||!p||playerMissing)return {picks:s.picks,league:s.league};
   const g=(s.games||[]).find(g=>String(g.id)===String(p.gameId)&&Date.parse(g.start)===Date.parse(p.start));
   if(!g||!p.playerId)return {picks:s.picks,league:s.league};
   return {fixture:{league:s.league,id:String(g.id),start:Date.parse(g.start),away:g.away_code||g.away,home:g.home_code||g.home},playerId:p.playerId,picks:s.picks};
  };
  function partnerSlate(liveOnly=false){
   const s=window.DS5DashboardSource?.();
   return {league:s?.league||sport(),games:s?.games||[],picks:s?.picks||[],day:liveOnly?null:$("#app-day")?.value,liveOnly};
  }
  let updatePartnerToday=null;
  const updatePartnerPlayer=window.DS5PartnerResearch?.mount(panels.players,()=>partnerContext(null,true),playerDetail,{view:"players"});
  const updatePartnerLive=window.DS5PartnerResearch?.mount(panels.live,()=>nativePick?partnerContext(nativePick):partnerSlate(true),liveDetail,{view:"live"});

  const normalizeName=value=>String(value||"").normalize("NFKD").toLowerCase().replace(/[^a-z0-9]/g,"");
  const validActual=value=>typeof value==="number"&&Number.isFinite(value);
  function clearNativeLive(restore=false){
   nativePick=null;liveBox=null;nativeCarry=null;boxAt=0;nativeLimit=10;nativeSignature="";
   liveDetail.hidden=true;liveBoard.hidden=false;tracker.hidden=false;
   if(restore){
    const button=[...liveBoard.querySelectorAll("button")].find(b=>b.dataset.ds5GameId===liveTrigger);
    (button||$("#app-live-title"))?.focus({preventScroll:true});
   }
   liveTrigger=null;updatePartnerLive?.();
  }
  detailBack.addEventListener("click",()=>clearNativeLive(true));
  detailMore.addEventListener("click",()=>{nativeLimit+=12;paintNativeLive()});
  function openNativeLive(league,gameId){
   const source=window.DS5DashboardSource?.(),now=Date.now();
   const row=source?.league===league&&liveScoreCards(source,now).find(g=>g.id===String(gameId)&&g.state==="live");
   if(!row)return;
   if(current!=="live")open("live",{focus:false});
   tracker.open=false;closeTracker();
   nativePick={league,id:row.id,start:row.start,away:row.away,home:row.home};
   liveTrigger=row.id;liveBox=null;nativeCarry=null;boxAt=0;nativeLimit=10;nativeSignature="";
   liveBoard.hidden=true;tracker.hidden=true;liveDetail.hidden=false;
   paintNativeLive();
   detailTitle.focus({preventScroll:true});
   liveDetail.scrollIntoView({block:"nearest"});
   refreshNativeBox();
  }
  document.addEventListener("ds5:open-live-score",e=>openNativeLive(e.detail?.league,e.detail?.gameId));
  async function refreshNativeCarry(route){
  const now=Date.now(),et=window.DamesPicksLive?.etDate,day=et?.(now-24*3600000)?.iso;
  if(route.league!=="NBA"||!day||et(route.start).iso!==day||nativePick!==route)return;
  const source=window.DS5DashboardSource?.(),observed=source?.liveGame?.(route,liveBox,now);
  if(observed?.state!=="in"||observed.fresh!==true)return;
  if(nativeCarryCache?.day!==day){
   const read=async file=>{const ctl=new AbortController(),timer=setTimeout(()=>ctl.abort(),8000);
    try{const r=await fetch(new URL(file,location.href),{cache:"no-store",signal:ctl.signal});if(!r.ok)throw Error("archive unavailable");return r.json();}
    finally{clearTimeout(timer);}};
   const input={day,promise:Promise.all([read("../nba_season_schedule_2026_27.json"),read("../nba/standard-quotes/"+day+".json")])};
   nativeCarryCache=input;input.promise.catch(()=>{if(nativeCarryCache===input)nativeCarryCache=null});
  }
  try{const [season,archive]=await nativeCarryCache.promise;if(nativePick===route){nativeCarry={season,archive};paintNativeLive();}}
  catch(_){/* Saved receipts unavailable; do not synthesize lines. */}
 }
 async function refreshNativeBox(){
   const route=nativePick;
   if(current!=="live"||!route||document.hidden||boxBusy===route||Date.now()-boxAt<25000)return;
   boxBusy=route;boxAt=Date.now();
   const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),5000);
   const file=route.league==="NBA"?"../nba_player_tracking_independent.json":"../nfl/data/live_2026.json";
   try{
    const r=await fetch(new URL(file,location.href),{cache:"no-store",signal:controller.signal});
    if(r.ok){const data=await r.json();if(nativePick===route){liveBox=data;paintNativeLive();refreshNativeCarry(route);}}
   }catch{/* A failed refresh never turns missing stats into zero. */}
   finally{clearTimeout(timeout);if(boxBusy===route)boxBusy=null;}
  }
  setInterval(refreshNativeBox,30000);
  function paintNativeLive(){
   const route=nativePick,source=window.DS5DashboardSource?.(),now=Date.now(),m=window.DamesPicksModel;
   if(!route||source?.league!==route.league||!m)return;
   updatePartnerLive?.();
   const fixture=source.games?.find(g=>String(g.id)===route.id&&Date.parse(g.start)===route.start);
   const row=liveScoreCards(source,now).find(r=>r.id===route.id&&r.start===route.start);
   const observed=source.liveGame?.(route,liveBox,now);
   const fresh=observed?.fresh&&validActual(Date.parse(observed.observedAt))&&now-Date.parse(observed.observedAt)<20*60000&&now-Date.parse(observed.observedAt)>=-120000;
   const players=fresh&&Array.isArray(observed.players)?observed.players:[];
   const baseLines=fixture?m.displayCurrentPicks((source.picks||[]).filter(p=>p.sport===route.league&&
    Date.parse(p.captured)<route.start&&validActual(p.line)&&source.matchEvent?.(p,fixture)===true),now):[];
   const carry=route.league==="NBA"&&nativeCarry&&observed?.fresh===true?m.nbaCarryoverStandardQuotes?.(nativeCarry.season,nativeCarry.archive,[observed],now)||[]:[];
   const lines=[...baseLines,...carry.filter(p=>!baseLines.some(x=>normalizeName(x.player)===normalizeName(p.player)&&x.stat===p.stat))];
   const normalizeTeam=route.league==="NBA"?m.nbaTeam:m.nflTeam;
   const sides=new Set([normalizeTeam(route.away),normalizeTeam(route.home)]);
   const personKey=p=>sides.has(normalizeTeam(p.team))&&normalizeName(p.player)
    ?normalizeTeam(p.team)+"|"+normalizeName(p.player):null;
   const saved=new Map(),observations=new Map();
   for(const p of lines){
    const key=nativeSavedLineKey(p,players,sides,normalizeTeam,normalizeName);if(!key)continue;
    const hits=saved.get(key)||[];hits.push(p);saved.set(key,hits);
   }
   for(const p of players){
    const key=personKey(p);if(!key)continue;
    const hits=observations.get(key)||[];hits.push(p);observations.set(key,hits);
   }
   const list=[...new Set([...saved.keys(),...observations.keys()])].map(key=>{
    const quotes=saved.get(key)||[],observed=observations.get(key)||[];
    // An ambiguous player match cannot supply an actual, but the independently
    // saved line remains valid and stays on screen as pending.
    const player=observed.length===1?observed[0]:null;
    const stats=Object.entries(player?.stats||{}).filter(([,value])=>validActual(value));
    const markets=quotes.map(line=>({text:line.stat,line:line.line,actual:player?.stats?.[route.league==="NFL"?line.target:line.stat]}));
    return {name:player?.player||quotes[0]?.player,team:player?.team||quotes[0]?.team,stats,markets};
   }).filter(p=>p.name&&(p.stats.length||p.markets.length))
    .sort((l,r)=>Number(Boolean(r.markets.length))-Number(Boolean(l.markets.length))||String(l.team).localeCompare(String(r.team))||String(l.name).localeCompare(String(r.name)));
   const display=list.slice(0,nativeLimit);
   const nfl=route.league==="NFL";
   const score=nfl?window.DamesPicksLive?.newestGameScore?.([row,fresh?observed:null],now):
    row?.awayScore!=null&&row?.homeScore!=null?row:
    (observed?.state==="in"||observed?.state==="final")&&validActual(observed.awayScore)&&validActual(observed.homeScore)?observed:null;
   const label=(nfl?score?.state==="final":row?.state==="final"||observed?.state==="final")?"Final":"Live";
   const scoreText=score?route.away+" "+score.awayScore+" · "+route.home+" "+score.homeScore:"Score pending";
   const hasActual=list.some(p=>p.stats.length>0);
   const signature=JSON.stringify([label,scoreText,display,list.length,nativeLimit,hasActual]);
   if(signature===nativeSignature)return;nativeSignature=signature;
   detailTitle.textContent=route.away+" @ "+route.home;detailScore.textContent=label+" · "+scoreText;
   detailNote.textContent=hasActual?(label==="Final"?"Latest verified player totals":"Current player stats"):"Waiting for verified player stats";
   detailPlayers.replaceChildren(...display.map(p=>{
    const item=make("article","simple-native-live-player");
    item.append(make("h3","",p.name),make("p","simple-native-live-team",p.team));
    const bits=make("ul","");
    for(const [name,value] of p.stats.slice(0,4))bits.append(make("li","",name+" "+value));
    item.append(bits);
    for(const line of p.markets){
     const value=validActual(line.actual)?line.actual:"Pending";
     item.append(make("p","simple-native-live-market",line.text+" "+value+" / "+line.line+" saved line"));
    }
    return item;
   }));
   detailMore.hidden=list.length<=nativeLimit;
   detailMore.textContent="Show more players ("+(list.length-display.length)+")";
  }
  const gameClock=new Intl.DateTimeFormat("en-US",{timeZone:"America/New_York",weekday:"short",hour:"numeric",minute:"2-digit"});
  let liveSignature="";
  function drawLive(){
   const source=window.DS5DashboardSource?.(),now=Date.now();
   const league=source?.league;
   const rows=league===sport()?liveScoreCards(source,now):[];
   const signature=JSON.stringify([league,sport(),source?.status,rows]);
   if(liveSignature===signature)return;
   liveSignature=signature;
   const active=rows.filter(r=>r.state==="live").length;
   liveStatus.textContent=rows.length
    ?active?active+" live "+(active===1?"game":"games"):"No games live right now"
    :source?.status==="loading"||league!==sport()?"Loading "+sport()+" games…":"No published "+sport()+" games in this view.";
   liveBoard.replaceChildren(...rows.map(r=>{
    const button=make("button","simple-live-game");button.type="button";
    button.dataset.ds5GameId=r.id;button.dataset.ds5League=league;button.dataset.state=r.state;
    const teams=make("strong","",r.away+" @ "+r.home);
    const score=r.awayScore===null?"":r.awayScore+"–"+r.homeScore;
    const status=r.state==="live"?"Live":r.state==="final"?"Final":r.state==="waiting"?"Score pending":gameClock.format(r.start)+" ET";
    button.append(teams,make("span","simple-live-game-score",score),make("span","simple-live-game-status",status));
    if(r.state==="live")button.setAttribute("aria-label",r.away+" at "+r.home+(score?", "+score:"")+", open live player tracker");
    button.addEventListener("click",()=>{
     if(r.state==="live"){
      openNativeLive(league,r.id);
     }else document.dispatchEvent(new CustomEvent("ds5:open-game-lines",{detail:{league,gameId:r.id}}));
    });
    return button;
   }));
  }
  const stage=make("section","simple-live-stage");stage.id="unified-workspace";
  const liveNotice=make("p","simple-live-status","Loading live games…");liveNotice.setAttribute("role","status");
  const frame=make("iframe");frame.id="unified-frame";frame.title="Live games and player tracking";frame.setAttribute("referrerpolicy","same-origin");
  stage.append(liveNotice,frame);tracker.append(stage);
  let frameLoaded=false,frameReady=false,lastFrameSport="",frameResize;
  function syncFrame(){
   if(!frameLoaded)return;
   if(frameReady&&lastFrameSport!==sport()){
    frame.contentWindow?.postMessage({type:"dames:select-view",view:"live",league:sport()},location.origin);lastFrameSport=sport();
   }
  }
  function sizeFrame(){
   try{const target=frame.contentDocument?.querySelector("main.app");if(!target)return;
    const height=Math.max(300,Math.min(30000,Math.ceil(target.getBoundingClientRect().height)+24));
    if(Math.abs(parseInt(frame.style.height||"0",10)-height)>2)frame.style.height=height+"px";
   }catch{}
  }
  frame.addEventListener("load",()=>{
   if(!frameLoaded||frame.contentDocument?.location.pathname.split("/").pop()!=="classic.html")return;
   frameReady=true;liveNotice.hidden=true;
   try{
    const doc=frame.contentDocument,style=doc.createElement("style");style.id="simple-live-embed";
    style.textContent=`
     html,body{min-height:0!important;height:auto!important;background:transparent!important}
     body .app{padding:4px 0 20px!important;min-height:0!important;max-width:none!important}
     body .selector,body .metrics,body .section .flag{display:none!important}
     body .head{margin-bottom:12px}body .card{box-shadow:none}
     body #query{min-height:46px;font-size:16px}body .smallbtn,body button{min-height:44px}
     body .coverage{font-size:13px;line-height:1.5}
     body #cards .pick{padding:16px;border:1px solid #547d25;border-top-color:#547d25;border-radius:15px;background:linear-gradient(145deg,#102b0a,#111111);box-shadow:0 7px 20px #03020840}
     body #cards .pick:hover{border-color:#39ff14;background:linear-gradient(145deg,#3b2d4b,#0b0b0b)}
     body #cards .pick .name{font-size:20px;font-weight:800;line-height:1.25;white-space:normal;overflow-wrap:anywhere;color:#fff}
     body .classic-player-card{padding:16px;border:1px solid #333333;border-top-color:#547d25;border-radius:16px;background:linear-gradient(145deg,#102b0a,#0b0b0b);box-shadow:0 8px 24px #03020840}
     body .classic-player-title{padding-bottom:12px;border-color:#33333388;align-items:start;gap:10px}
     body .classic-player-title h3{font-size:21px;font-weight:850;line-height:1.2;color:#fff}
     body .classic-player-title>span{padding:4px 7px;border:1px solid #64727f;border-radius:7px;background:#25333e;color:#c7f7f6;font-size:10px;letter-spacing:.65px}
     body .classic-market-grid{gap:10px;margin-top:12px}
     body .classic-market-tile{padding:12px;background:linear-gradient(150deg,#171717,#0b0b0b);border:1px solid #333333;border-radius:12px;container:live-market / inline-size}
     body .classic-market-tile:hover{background:linear-gradient(150deg,#171717,#2b2238);border-color:#39ff14}
     body .classic-market-heading{gap:6px;flex-wrap:wrap;align-items:center}
     body .classic-market-heading>strong{font-size:13px;color:#f5f5f5}
     body .classic-market-badge{font-size:10px;padding:4px 7px;border-radius:6px}
     body .classic-market-badge.over{color:#b9ffda;background:#194737;border-color:#4b9576}
     body .classic-market-badge.under{color:#ffd1dc;background:#54273b;border-color:#b3607e}
     body .classic-market-values{margin:10px 0;gap:8px}
     body .classic-market-values strong{font-size:24px;line-height:1.2;letter-spacing:-.5px;margin-top:3px;white-space:nowrap}
     body .classic-market-values [data-metric=projection] strong{font-size:28px;color:#f5f5f5}
     body .classic-market-values small{color:#a0a0a0;font-size:11px}
     body .classic-market-actual{font-size:12px;color:#a0a0a0;align-items:baseline;gap:6px}
     body .classic-market-actual strong{font-size:18px;color:#f7f2fd}
     body .classic-hit-estimate{border-color:#705980;padding-top:8px;font-size:11px;color:#a0a0a0}
     body .classic-hit-estimate strong{font-size:14px;color:#f1e4ff}
     body .classic-market-state{font-size:11px;color:#a0a0a0;margin-top:6px}
     @container live-market (max-width:170px){
      body .classic-market-values{grid-template-columns:minmax(0,1fr);gap:8px}
      body .classic-market-values [data-metric=line]{flex-direction:row;align-items:baseline;justify-content:space-between;gap:6px;order:1}
      body .classic-market-values [data-metric=line] strong{font-size:18px;margin-top:0}
     }
     @media(max-width:360px){body .classic-market-grid{grid-template-columns:minmax(0,1fr)}}
    `;
    doc.head.append(style);frameResize?.disconnect();frameResize=new ResizeObserver(sizeFrame);const target=doc.querySelector("main.app");if(target)frameResize.observe(target);
   }catch{liveNotice.hidden=false;liveNotice.textContent="Live tracking could not load. Reopen Live to retry.";}
   syncFrame();sizeFrame();
  });
  function loadLive(){
   if(!frameLoaded){const u=new URL("classic.html",location.href);u.searchParams.set("league",sport());u.searchParams.set("view","live");u.searchParams.set("embedded","1");u.searchParams.set("layout","simple-20261214");u.searchParams.set("live_route","20261220a");u.searchParams.set("midnight_quotes","20261223a");frameLoaded=true;frame.src=u.href;}
   syncFrame();requestAnimationFrame(sizeFrame);
  }
  function closeTracker(){
   if(!frameLoaded)return;
   frameLoaded=false;frameReady=false;lastFrameSport="";
   frameResize?.disconnect();
   frame.removeAttribute("src");frame.style.removeProperty("height");
   liveNotice.hidden=false;liveNotice.textContent="Loading live player tracking…";
  }
  tracker.addEventListener("toggle",()=>{if(tracker.open&&current==="live")loadLive();else closeTracker();});
  window.addEventListener("message",event=>{
   if(event.origin!==location.origin||event.source!==frame.contentWindow)return;
   if(event.data?.type==="dames:workspace-detail"&&current==="live")panels.live.querySelector("h1")?.scrollIntoView({block:"start"});
  });
  heading("results");
  const results=$("#ds5-official-results"),watch=$("#ds5-watchlist");
  if(results){results.querySelector("h2").textContent="Prediction results";panels.results.append(results);
   const disclosure=results.querySelector("details");disclosure.classList.add("simple-results-detail");
   const explanation=disclosure.querySelector(".results-definition");if(explanation)explanation.textContent="Standard lines saved before the game. Hit rate = wins ÷ (wins + losses). Pushes, voids and pending grades are excluded from that rate.";
  }
  if(watch){watch.querySelector("h2").textContent="Your watchlist";watch.querySelector("summary").textContent="Saved players and games";panels.results.append(watch);}
  const resultsResearch=make("div","simple-secondary-stack");resultsResearch.id="app-results-research";($("#app-results-details")||panels.results).append(resultsResearch);
  // Optional context stays subordinate to the single Today list.
  const more=make("div","simple-today-details");
  function disclosure(title,node){const d=make("details","simple-disclosure");d.append(make("summary","",title));if(node)d.append(node);more.append(d);return d;}
  const news=$("#ds5-around-slate");if(news)disclosure("Injury updates",news);
  const data=disclosure("Data details"),freshness=$("#ds5-line-freshness");
  const release=make("p","simple-release-status","Checking both sports…");
  release.id="app-release-status";
  const evidence=make("a","","View full release report");
  evidence.href="app_release_gate.json";
  const reportLink=make("p");reportLink.append(evidence);data.append(release,reportLink);
  let checking=false;
  async function releaseStatus(){
   if(!data.open||checking||document.hidden)return;
   checking=true;
   try{
    const result=await fetch(evidence.href,{cache:"no-store",signal:AbortSignal.timeout(8000)});
    if(!result.ok)throw Error();
    const report=await result.json(),age=Date.now()-Date.parse(report.checked_at),info=report.evidence;
    if(report.scope!=="UNIFIED_DAMES_PICKS_NBA_NFL_RELEASE_GATE"||!info||
       !Array.isArray(report.blocking_checks)||!Number.isFinite(report.healthy_streak_hours)||
       !(age>=0&&age<=50*60000)||report.required_consecutive_hours!==72)throw Error();
    const clear=report.checks_passing===true&&!report.blocking_checks.length;
    const certified=clear&&report.release_certified===true&&report.status==="CERTIFIED"&&report.healthy_streak_hours>=72;
    const parts=["NBA + NFL · "+(certified?"Release verified":clear?"Monitoring":"Needs attention"),
     report.healthy_streak_hours+" of 72 clean hours"];
    if(info.nba_missing_due_games>0)parts.push(info.nba_missing_due_games+" NBA games missing due lines");
    if(info.nba_waiting_games>0)parts.push(info.nba_waiting_games+" upcoming NBA games awaiting collection");
    if(info.nba_primary_certified===false)parts.push("NBA estimates are research only");
    if(info.nfl_invalid_fixtures>0)parts.push(info.nfl_invalid_fixtures+" wrong-game NFL entries excluded");
    if(info.nfl_pending_standard>0)parts.push(info.nfl_pending_standard+" unresolved NFL grades");
    if(info.nfl_missing_provenance_reported>0)parts.push(info.nfl_missing_provenance_reported+" older NFL grades withheld");
    release.textContent=parts.join(" · ");
   }catch{release.textContent="Current NBA + NFL release status unavailable.";}
   finally{checking=false;}
  }
  data.addEventListener("toggle",releaseStatus);
  document.addEventListener("visibilitychange",releaseStatus);
  setInterval(releaseStatus,60000);
  data.append(make("p","","Lines marked saved or archived are the original pregame observations. Projections without a verified line do not have a hit estimate."));
  if(freshness){freshness.hidden=false;freshness.style.removeProperty("display");data.append(freshness);}
  const refresh=make("button","simple-secondary","Refresh published data");refresh.type="button";
  refresh.addEventListener("click",()=>{$("#ds5-odds-market button")?.click();releaseStatus();});data.append(refresh);
  const topCards=$("#ds5-top-cards"),topDisclosure=disclosure("Qualified picks",null);topDisclosure.id="app-qualified-picks";topDisclosure.hidden=true;
  if(topCards){topDisclosure.append(topCards);const mode=$(".ds5-top-mode");if(mode)topDisclosure.append(mode);}
  let current="today",restoringHistory=false,viewRevision=0;
  const route=()=>{const q=new URLSearchParams(location.search);return normalize(q.get("view")||q.get("workspace"));};
  function urlFor(view){const u=new URL(location.href);u.searchParams.delete("workspace");u.searchParams.set("view",view);u.searchParams.set("league",sport());u.hash="";return u;}
  function rememberScroll(){history.replaceState({...history.state,appView:current,appScroll:window.scrollY},"",location.href);}
  function open(value,{history:push=true,focus=true,restore=null}={}){
   const view=normalize(value),changed=view!==current;
   const revision=++viewRevision,priorFocus=document.activeElement;
   if(push&&changed){rememberScroll();history.pushState({appView:view,appScroll:0},"",urlFor(view));}
   current=view;
   document.body.classList.remove("unified-tool-mode");document.body.dataset.appView=view;
   for(const key of Object.keys(names)){panels[key].hidden=key!==view;navButtons[key].classList.toggle("selected",key===view);
    if(key===view)navButtons[key].setAttribute("aria-current","page");else navButtons[key].removeAttribute("aria-current");}
   if(view==="live"){drawLive();updatePartnerLive?.();if(tracker.open)loadLive();}
   else{
    if(nativePick)clearNativeLive();
    if(tracker.open){tracker.open=false;closeTracker();}
   }
   if(view==="results")window.DS5ResultsView?.open();
   if(view==="today"){window.DamesToday?.refresh?.();updatePartnerToday?.();}
   if(view==="players"){updatePlayer();updatePartnerPlayer?.();}
   if(view==="slip"){window.DamesSlipBuilder?.refresh?.();updateSlipCount();}
   requestAnimationFrame(()=>{
    // A same-view player selection must never steal focus from a search.
    // A delayed navigation must also respect focus moved by subsequent input.
    if(revision!==viewRevision||current!==view)return;
    const active=document.activeElement;
    if(focus&&changed&&(active===priorFocus||active===document.body||!active))
     $("#app-"+view+"-title")?.focus({preventScroll:true});
    if(restore!==null)window.scrollTo(0,restore);else if(changed)window.scrollTo(0,0);
   });
   document.title=names[view]+" · Dame’s Picks";
   document.dispatchEvent(new CustomEvent("ds5:view-changed",{detail:{view,league:sport()}}));
  }
  function selectPlayer(name,stat,playerId,team,gameId){
   playerMissing=window.DS5DashboardSource?.()?.selectPlayer?.(name,stat,playerId,team,gameId)!==true;
   setPlayerQuery(name);open("players");
   if(playerMissing)searchStatus.textContent="Player details are not available in the loaded "+sport()+" data. The quote remains on Today.";
  }
  window.DamesSimpleApp={open,current:()=>current,selectPlayer,version:"simple-intelligence-20261227"};
  window.DamesUnifiedUI={open:(view)=>open(normalize(view)),current:()=>current==="players"?"player":current==="live"?"live":current==="results"?"saved":current==="slip"?"slip":"board",version:"simple-20261218"};
  brand.addEventListener("click",e=>{e.preventDefault();open("today");});
  function sync(){
   updatePlayer();if(current==="today")updatePartnerToday?.();if(current==="players")updatePartnerPlayer?.();if(current==="live"){if(nativePick&&nativePick.league!==sport())clearNativeLive();drawLive();updatePartnerLive?.();paintNativeLive();syncFrame();}updateSlipCount();
   for(const button of leagueNav?.querySelectorAll("button")||[])button.setAttribute("aria-pressed",String(button.textContent.trim()===sport()));
   topDisclosure.hidden=!topCards?.querySelector(".ds5-top-card");
  }
  leagueNav?.addEventListener("click",()=>{playerMissing=false;searchStatus.textContent="";setPlayerQuery(window.DS5DashboardSource?.()?.selectedPlayer||"");sync();if(!restoringHistory)history.replaceState({...history.state},"",urlFor(current));});
  document.addEventListener("ds5:data-updated",sync);
  window.addEventListener("popstate",()=>{
   const view=route(),restore=history.state?.appScroll??0;
   const requested=new URLSearchParams(location.search).get("league");
   restoringHistory=true;
   if(["NBA","NFL"].includes(requested)&&requested!==sport())[...leagueNav.querySelectorAll("button")].find(b=>b.textContent===requested)?.click();
   restoringHistory=false;open(view,{history:false,restore});
  });
  const initial=route();restoringHistory=true;
  const requested=new URLSearchParams(location.search).get("league");
  if(requested==="NFL"&&sport()!=="NFL")[...leagueNav.querySelectorAll("button")].find(b=>b.textContent==="NFL")?.click();
  restoringHistory=false;
  window.DamesToday?.install(panels.today);
  updatePartnerToday=window.DS5PartnerResearch?.mount(panels.today,()=>partnerSlate(),panels.today.querySelector(".simple-games"),{view:"today"});
  $("#app-day")?.addEventListener("change",()=>updatePartnerToday?.());
  panels.today.append(more);
  document.body.classList.add("simple-ready");sync();
  history.replaceState({...history.state,appView:initial},"",urlFor(initial));open(initial,{history:false,focus:false});
 }
 if(document.readyState==="complete")install();else document.addEventListener("DOMContentLoaded",install,{once:true});
})();
