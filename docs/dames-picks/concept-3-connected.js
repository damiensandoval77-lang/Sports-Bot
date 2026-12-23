(function conceptRuntime(){
"use strict";
const $=id=>document.getElementById(id);
const one=s=>document.querySelector(s);
const all=s=>[...document.querySelectorAll(s)];
const n=v=>(v===null||v===undefined||v===""||!Number.isFinite(Number(v)))?null:Number(v);
const fmt=v=>n(v)===null?"—":Number(v).toFixed(1);
const text=(e,s)=>{if(e)e.textContent=String(s??"—")};
const norm=s=>String(s||"").normalize("NFKD").toLowerCase().replace(/[\u0300-\u036f]/g,"").replace(/[^a-z0-9]/g,"");
const etDay=ms=>new Intl.DateTimeFormat("en-CA",{timeZone:"America/New_York",year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date(ms));
const validDate=v=>Number.isFinite(Date.parse(v))?Date.parse(v):NaN;
const supported={PTS:["points",2],REB:["rebounds",3],AST:["assists",4],PRA:["pra",5]};
const state={league:"NBA",stat:"PTS",form:null,schedule:null,scores:null,picks:[],nflPicks:[],nflSchedule:null,selected:null,nflSelected:null,detailGameId:null,load:"loading",notice:"",playerPhoto:null};
const stats=["PTS","REB","AST","PRA"];
const statNames={PTS:"Points",REB:"Rebounds",AST:"Assists",PRA:"Points + rebounds + assists"};
const statName=()=>statNames[state.stat]||state.stat;
let renderNum=0,photoRequest=0,teamsCache=new Map(),playerSearch=null,playerOptionsKey=null;
const status=document.createElement("div");
status.className="connected-banner";status.setAttribute("role","status");status.setAttribute("aria-live","polite");
one(".topbar").after(status);
const el=document.createElement("div");el.id="player-options";el.style.cssText="display:none";document.body.append(el);
const list=document.createElement("datalist");list.id="concept3-players";el.append(list);
$("search").setAttribute("list","concept3-players");
const clear=(sel,label="Not available in verified feed")=>{const node=one(sel);if(node)node.replaceChildren(Object.assign(document.createElement("p"),{className:"dataempty",textContent:label}))};
function resetPreview(){
 all(".slate .game").forEach(e=>e.remove());text(one(".slate-label .muted"),"Connecting current schedule");
 text(one(".hero h1"),"Connecting player data");
 text(one(".hero .player-name small"),"Awaiting verified team");
 text(one(".hero .subline"),"Live-feed integration · loading");
 all(".player-stats b").forEach(e=>text(e));
 const im=one(".portrait img");im.removeAttribute("src");im.hidden=true;
 const fb=document.createElement("div");fb.className="portrait-fallback";fb.textContent="DP";one(".portrait").append(fb);
 text(one(".next-match"),"Matchup unavailable");text(one(".hero-tile .tilebottom"),"Current schedule only");
 text(one(".focus-line"),"No verified standard line");
 all(".focus-stats b").forEach(e=>text(e));
 text($("games-avg"));text($("games-title"),"Completed game results");
 $("bars").replaceChildren();$("barlabels").replaceChildren();$("trend-svg").replaceChildren();
 text($("trend-title"),"Observed game trend");text(one("#trends .charttitle b"));
 one(".greenring").style.background="#3a3346";text(one(".ringcenter b"));text(one(".bulletnotes"),"No certified matchup estimate selected");
 $("histogram").replaceChildren(Object.assign(document.createElement("p"),{className:"dataempty",textContent:"No model distribution published"}));
 text(one(".binlabels"),"");
 setTable("#teammates tbody",3,"Teammate on/off statistics have not been verified");
 setTable("#splits tbody",4,"Waiting for completed-game statistics");
 setTable("#matchup tbody",4,"Opponent defensive-position statistics unavailable");
 text(one("#matchup .charttitle"),"Opponent defensive context pending");
 text(one(".contextlist"),"Waiting for verified player and game data");
 text($("prop-line"),"No standard line");text($("model-proj"));text($("model-edge"));
 all(".metricboxes .metricbox b").slice(2).forEach(e=>text(e));
 setTable("#grading tbody",6,"No independently verified graded props found");
 text(one(".grading-head small"),"Frozen standard-line results only");
 text(one("#ai .previewtag"),"VERIFIED DATA MODE");
 text(one(".aiquestion"),"What do the verified stats show?");
 text($("aianswer"),"Loading records. Dame's AI will not invent a projection or result.");
 text(one(".footnote"),"The prior mockup contained illustrative numbers. This page clears them before loading actual source records; unsupported modules show unavailable.");
 document.body.classList.add("is-connected");
}
function setTable(selector,span,message){
 const tb=one(selector);if(!tb)return;const tr=document.createElement("tr"),td=document.createElement("td");td.colSpan=span;td.className="unavailable-cell";td.textContent=message;tr.append(td);tb.replaceChildren(tr);
}
function rowTable(selector,rows){const tb=one(selector);if(!tb)return;tb.replaceChildren(...rows.map(cells=>{const tr=document.createElement("tr");for(const v of cells){const td=document.createElement("td");td.textContent=String(v??"—");tr.append(td)}return tr}))}
function playerDetails(id,label){
 const details=document.createElement("details"),summary=document.createElement("summary");
 details.id=id;details.className="player-details";summary.textContent=label;details.append(summary);return details;
}
function setupPlayerDetail(){
 if($("player-evidence"))return;
 document.body.classList.add("player-detail-simple");
 $("search").placeholder="Search players";
 text(one("#lab h2"),"Projection");
 text(one("#lab .labform label"),"Stat");
 const main=one("#lab .labgrid > div"),form=one("#lab .labform");
 const fixture=document.createElement("p");fixture.id="detail-fixture";fixture.className="detail-fixture";
 const meta=document.createElement("div");meta.className="detail-meta";
 const scope=document.createElement("span"),lean=document.createElement("span");
 scope.id="detail-status";lean.id="detail-lean";lean.className="detail-lean";meta.append(scope,lean);
 form.after(fixture,meta);
 const boxes=all("#lab .metricbox");
 boxes[0]?.classList.add("detail-projection");text(boxes[0]?.querySelector("small"),"Projection");
 boxes[1]?.classList.add("detail-legacy");boxes[2]?.classList.add("detail-estimate");boxes[3]?.classList.add("detail-legacy");
 const estimate=boxes[2]?.querySelector("b");if(estimate)estimate.id="model-estimate";
 const line=document.createElement("div");line.className="metricbox detail-line";
 const label=document.createElement("small"),value=document.createElement("b");
 label.textContent="Saved line";value.id="detail-line";value.textContent="—";line.append(label,value);one("#lab .metricboxes").append(line);
 const estimateContext=document.createElement("p");estimateContext.id="detail-estimate-context";estimateContext.className="detail-estimate-context";
 const push=document.createElement("span");push.id="detail-push";push.className="detail-push";
 one("#lab .metricboxes").after(estimateContext,push);
 const evidence=playerDetails("player-evidence","Details");
 const disclosure=one("#lab .labgrid .muted");if(disclosure){disclosure.id="detail-evidence-note";evidence.append(disclosure)}
 main.append(evidence);
 const past=playerDetails("player-past-predictions","Past predictions");
 $("grading").before(past);past.append($("grading"));past.hidden=true;
 if(document.body.dataset.appShell==="simple")evidence.append(past);
 text(one(".grading-head > span"),"Original saved predictions");
 text(all("#grading th")[2],"Original pick");
 text(all("#grading th")[4],"Outcome");
 const recent=one('[aria-label="Recent game performance"]');
 text(recent?.querySelector("h2"),"Recent games");
 const log=playerDetails("player-game-log","View completed games");
 const scroll=document.createElement("div");scroll.className="player-table-scroll";
 const table=document.createElement("table");table.className="table";table.setAttribute("aria-label","Completed game results");
 table.innerHTML='<thead><tr><th>Date</th><th>Opponent</th><th>Result</th><th>Minutes</th></tr></thead><tbody id="detail-game-log"></tbody>';
 scroll.append(table);log.append(scroll);recent?.querySelector(".panelbody")?.append(log);
 const more=playerDetails("player-more-stats","More stats"),splitBody=one("#splits .panelbody");
 if(splitBody){splitBody.before(more);more.append(splitBody)}
 text(one("#splits h2"),"More stats");
 const splitHeads=all("#splits th");["Period","Games","Average","Cleared saved line"].forEach((v,i)=>text(splitHeads[i],v));
 const splitNote=document.createElement("p");splitNote.id="detail-history-note";splitNote.className="detail-history-note";splitBody?.append(splitNote);
 text(one(".footnote"),"Open Details for sources and saved predictions.");
}
function changeNotice(s){
 state.notice=s;status.textContent=s;window.DamesConcept3Status={league:state.league,loaded:state.load,status:s,player:state.selected?.player||state.nflSelected?.player||null,modelCount:state.picks.length,photoSource:state.playerPhoto?.source||null};
 document.dispatchEvent(new Event("ds5:data-updated"));
}
async function get(path,kind="json",timeout=14000){
 const ctl=new AbortController(),timer=setTimeout(()=>ctl.abort(),timeout);
 try{
  const response=await fetch(new URL("../"+path,location.href),{cache:"no-store",signal:ctl.signal});
  if(!response.ok)throw Error(path+" HTTP "+response.status);
  return kind==="text"?await response.text():await response.json();
 }finally{clearTimeout(timer)}
}
async function remote(url,timeout=8000){
 const ctl=new AbortController(),timer=setTimeout(()=>ctl.abort(),timeout);
 try{const r=await fetch(url,{signal:ctl.signal});if(!r.ok)throw Error("Roster "+r.status);return await r.json()}
 finally{clearTimeout(timer)}
}
function nbaScoresForLive(now){
 return window.DamesPicksLive?.nbaScoreboardWithBoxCarry?.(state.scores,state.nbaPublishedLive,now)??state.scores;
}
function nbaScheduleForLive(now,scores=nbaScoresForLive(now)){
 return window.DamesPicksLive?.nbaScheduleWithScoreCarry?.(state.schedule,scores,now)??state.schedule;
}
function gameRows(){
 const now=Date.now();
 const nbaScores=state.league==="NBA"?nbaScoresForLive(now):null;
 const ss=state.league==="NBA"?nbaScheduleForLive(now,nbaScores):state.nflSchedule;
 if(state.league==="NFL")return (ss?.games||[]).filter(g=>Number.isFinite(validDate(g.kickoff_utc))).map(g=>{
  const model=window.DamesPicksModel,helper=window.DamesPicksLive;
  const observations=[state.nflLive,state.nflScoreboard,state.nflPublishedLive].flatMap(feed=>
   (feed?.games||[]).filter(x=>x.game_id===g.game_id&&validDate(x.kickoff_utc)===validDate(g.kickoff_utc)&&model?.nflTeam(x.away)===model?.nflTeam(g.away)&&
    model?.nflTeam(x.home)===model?.nflTeam(g.home)).map(x=>({...x,observedAt:x.observed_at||feed.checked_at})));
  const quote=observations.filter(x=>x.status==="pre"&&x.moneyline&&validDate(x.observedAt)>now-1200000&&validDate(x.observedAt)<=now+120000)
   .sort((a,b)=>validDate(b.observedAt)-validDate(a.observedAt))[0];
  const scheduleFinal=model?.nflScheduleFinalScore?.(g,now);
  const score=helper?.newestGameScore?.([
   ...observations.map(x=>({state:x.status,awayScore:x.away_score,homeScore:x.home_score,observedAt:x.observedAt})),
   scheduleFinal&&{...scheduleFinal,state:"final",verifiedScheduleFinal:true}
  ],now);
  const moneyline=quote?.moneyline?helper?.moneylineForGame?.([quote.moneyline],{id:g.game_id,game:quote.away+" @ "+quote.home,start:g.kickoff_utc},!!score,now):null;
  return {start:g.kickoff_utc,away:g.away||g.away_team||g.away_abbreviation||"",home:g.home||g.home_team||g.home_abbreviation||"",away_code:g.away||g.away_team||g.away_abbreviation||"",home_code:g.home||g.home_team||g.home_abbreviation||"",id:g.game_id,moneyline,state:score?.state||"scheduled",
   awayScore:score?.awayScore??null,homeScore:score?.homeScore??null,
   observedAt:score?.observedAt??null,verifiedScheduleFinal:score?.verifiedScheduleFinal===true};
 });
 const scoredAt=validDate(nbaScores?.generated_at);
 const fresh=nbaScores?.is_live_score_source===true&&scoredAt>now-1200000&&scoredAt<=now+120000;
 return (ss?.games||[]).filter(g=>Number.isFinite(validDate(g.start))).map(g=>{
  const exactScore=(nbaScores?.games||[]).find(s=>{
    const observed=validDate(s.observed_at??nbaScores.generated_at);
    return s.id===g.id&&s.game===g.game&&observed>now-1200000&&observed<=now+120000;
   });
  const lookup=window.DamesPicksLive?.nbaScoreForScheduleGame;
  const score=fresh&&(typeof lookup==="function"?lookup(nbaScores,g,now):exactScore);
  return {start:g.start,away:g.away_abbreviation||g.away||"",home:g.home_abbreviation||g.home||"",
   away_code:g.away_abbreviation||"",home_code:g.home_abbreviation||"",away_name:g.away||"",home_name:g.home||"",
   id:g.id,state:score?.game_state==="in"?"live":score?.game_state==="post"?"final":"scheduled",
   moneyline:window.DamesPicksLive?.moneylineForGame?.(state.nbaMoneylines,g,score)||null,
   awayScore:n(score?.away_score),homeScore:n(score?.home_score)};
 });
}
const nbaLogoSlugs = Object.freeze({"ATL":"atl","BOS":"bos","BKN":"bkn","CHA":"cha","CHI":"chi","CLE":"cle","DAL":"dal","DEN":"den","DET":"det","GSW":"gs","HOU":"hou","IND":"ind","LAC":"lac","LAL":"lal","MEM":"mem","MIA":"mia","MIL":"mil","MIN":"min","NOP":"no","NYK":"ny","OKC":"okc","ORL":"orl","PHI":"phi","PHX":"phx","POR":"por","SAC":"sac","SAS":"sa","TOR":"tor","UTA":"utah","WAS":"wsh"});
const nflLogoSlugs=Object.freeze({"ARI":"ari","ATL":"atl","BAL":"bal","BUF":"buf","CAR":"car","CHI":"chi","CIN":"cin","CLE":"cle","DAL":"dal","DEN":"den","DET":"det","GB":"gb","HOU":"hou","IND":"ind","JAX":"jax","JAC":"jax","KC":"kc","LA":"lar","LAR":"lar","LAC":"lac","LV":"lv","MIA":"mia","MIN":"min","NE":"ne","NO":"no","NYG":"nyg","NYJ":"nyj","PHI":"phi","PIT":"pit","SEA":"sea","SF":"sf","TB":"tb","TEN":"ten","WAS":"wsh","WSH":"wsh"});
function gameTeamEmblem(league, code, fallback="●"){
 const emblem=document.createElement("span");
 emblem.className="emblem";
 emblem.setAttribute("aria-hidden","true");
 const key=String(code||"").trim().toUpperCase();
 const lookup=league==="NBA"?nbaLogoSlugs:league==="NFL"?nflLogoSlugs:{};
 const slug=Object.hasOwn(lookup,key)?lookup[key]:null;
 if(!slug){emblem.textContent=fallback;return emblem;}
 const image=document.createElement("img");
 image.alt="";image.width=17;image.height=17;image.loading="lazy";image.decoding="async";
 image.addEventListener("error",()=>{emblem.textContent=fallback;},{once:true});
 image.src="https://a.espncdn.com/i/teamlogos/"+league.toLowerCase()+"/500/"+slug+".png";
 emblem.append(image);
 return emblem;
}
window.DS5TeamEmblem=gameTeamEmblem;
const slateRank={live:0,scheduled:1,final:2};
let renderedSlateLeague=null,renderedSlateDay=null;
function renderGames(){
 const slate=$("sports");
 const oldScroll=slate.scrollLeft, active=document.activeElement;
 const focusedId=slate.contains(active)?active.dataset.ds5GameId:null;
 all(".slate .game, .slate .dataempty").forEach(e=>e.remove());
 const games=gameRows().sort((a,b)=>validDate(a.start)-validDate(b.start));
 const today=etDay(Date.now());const date=games.some(g=>etDay(validDate(g.start))===today)?today:(games.find(g=>validDate(g.start)>Date.now()-3600000)?.start||games[0]?.start);
 const day=typeof date==="string"&&date.includes("T")?etDay(validDate(date)):date;
 // Choose the date on chronological schedules first; prioritization applies
 // only to the selected slate. A passed tip-time never means "live".
 const shown=games.filter(g=>day&&etDay(validDate(g.start))===day).sort((a,b)=>
  (slateRank[a.state]??1)-(slateRank[b.state]??1)||
  validDate(a.start)-validDate(b.start)||
  (String(a.id)<String(b.id)?-1:String(a.id)>String(b.id)?1:0));
 const sameSlate=renderedSlateLeague===state.league&&renderedSlateDay===day;
 renderedSlateLeague=state.league;renderedSlateDay=day;
 let refocus=null;
 slate.classList.toggle("slate-full",shown.length>5);
 text(one(".slate-label .muted"),(state.league==="NBA"?"NBA":"NFL")+" · "+(day||"No scheduled slate")+(state.scores?.is_live_score_source===true?" · Score source available":" · Schedule only"));
 for(const g of shown){
  const box=document.createElement("button");box.className="game";box.type="button";
  const gameId=String(g.id||""),league=state.league;
  box.dataset.ds5GameId=gameId;box.dataset.ds5League=league;
  if(sameSlate&&gameId&&gameId===focusedId)refocus=box;
  if(g.state!=="live")box.setAttribute("aria-haspopup","dialog");
  box.setAttribute("aria-description",g.state==="live"?"Open live score and player stats":"Open standard player lines for this game");
  box.addEventListener("click",()=>{
   if(g.state==="live")document.dispatchEvent(new CustomEvent("ds5:open-live-score",{detail:{gameId,league}}));
   else document.dispatchEvent(new CustomEvent("ds5:open-game-lines",{detail:{gameId,league}}));
  });
  const label=document.createElement("span");label.className="status";
  const tip=validDate(g.start);
  label.textContent=g.state==="live"?"LIVE · verified":g.state==="final"?"Final · verified":new Date(tip).toLocaleTimeString("en-US",{timeZone:"America/New_York",hour:"numeric",minute:"2-digit"})+" ET";
  if(g.state==="scheduled"&&tip<=Date.now())label.textContent="Awaiting score";
  box.append(label);
  for(const [t,score,odds] of [[g.away_code||g.away,g.awayScore,g.moneyline?.away],[g.home_code||g.home,g.homeScore,g.moneyline?.home]]){
   const side=document.createElement("span");side.className="team";
   const team=document.createElement("span");team.className="teamtxt";
   const emblem=gameTeamEmblem(state.league,t);
   team.append(emblem,document.createTextNode(String(t||"—")));
   const pts=document.createElement("span");pts.textContent=odds??(score===null||score===undefined?"—":String(score));
   if(odds)pts.setAttribute("aria-label","Moneyline "+odds);side.append(team,pts);box.append(side);
  }
  if(tip>Date.now()&&g.state==="scheduled"){
   const source=document.createElement("small");source.className="status";
   const q=g.moneyline, signed=x=>x>0?"+"+x:String(x);
   const pieces=q?[q.away&&q.home?"ML":null,q.spread?"Spread "+signed(q.spread.away)+" / "+signed(q.spread.home):null,
    q.total!=null?"Total "+q.total:null].filter(Boolean):[];
   source.textContent=pieces.length?pieces.join(" · "):"Pregame odds unavailable";
   if(pieces.length){source.title=q.book+" via ESPN";source.setAttribute("aria-description",q.book+" via ESPN");}
   box.append(source);
  }
  slate.insertBefore(box,$("games-btn"));
 }
 if(!shown.length){
  const msg=document.createElement("p");msg.className="dataempty";msg.textContent="No games in the currently published schedule";slate.insertBefore(msg,$("games-btn"))
 }
 text($("games-btn"),"All "+state.league+" Games");
 if(refocus)refocus.focus({preventScroll:true});
 // Refresh in place while browsing; start at the first card on a new slate.
 slate.scrollLeft=sameSlate?oldScroll:0;
}
function picksOfSelected(){
 const item=state.league==="NBA"?state.selected:state.nflSelected;
 if(!item)return [];
 const rows=state.league==="NBA"?state.picks:state.nflPicks;
 const id=String(item.player_id||item.playerId||"");
 return rows.filter(p=>(!id||String(p.playerId||p.player_id||"")===id)&&norm(p.player)===norm(item.player)&&String(p.team||"").toUpperCase()===String(item.team||"").toUpperCase());
}
function chosenPick(){
 const games=gameRows().filter(g=>!state.detailGameId||String(g.id)===state.detailGameId),next=selectedEvent(state.league==="NBA"?state.selected:state.nflSelected);
 const rows=picksOfSelected().filter(p=>p.stat===state.stat&&n(p.line)!==null&&validDate(p.captured)<=Date.now())
  .map(p=>({...p,detailEvent:games.find(g=>matchesEvent(p,g))})).filter(p=>p.detailEvent);
 const upcoming=next?rows.filter(p=>matchesEvent(p,next)):[];
 return (upcoming.length?upcoming:rows).sort((a,b)=>validDate(b.captured)-validDate(a.captured))[0]||null;
}
const labKeys={PTS:"player_points",REB:"player_rebounds",AST:"player_assists",PRA:"player_points_rebounds_assists"};
function nbaDetailEvidenceKey(q,model){
 const x=q.model_attachment;
 return JSON.stringify([q.canonical_game_id,x.model_reference,x.error_reference_id,model.forecastCapturedAt,
  x.probability?.method,x.probability?.reference_sha256,x.probability?.sample_size,
  x.probability?.more,x.probability?.less,x.probability?.push]);
}
function nbaLabComparison(now=Date.now()){
 const item=state.selected,next=selectedEvent(item),games=gameRows().filter(g=>!state.detailGameId||String(g.id)===state.detailGameId),market=labKeys[state.stat];
 const playerId=String(item?.player_id??item?.playerId??""), team=String(item?.team||"").toUpperCase();
 if(state.league!=="NBA"||!market||!/^\d+$/.test(playerId)||!team)return null;
 const feed=window.DS5MarketCacheSnapshot?.()?.NBA,rows=feed?.quotes;
 if(!Array.isArray(rows))return null;
 const sourceContext=window.DS5ModelCards?.lineContext?.(feed,now);
 const isPair=(matchup,event)=>{
  const sides=String(matchup||"").split(" @ ").map(norm);
  return sides.length===2&&sides.every(Boolean)&&sides[0]!==sides[1]&&
   [event.away,event.away_name,event.away_code].map(norm).includes(sides[0])&&
   [event.home,event.home_name,event.home_code].map(norm).includes(sides[1]);
 };
 const out=[];
 for(const q of rows){
  const x=q?.model_attachment, cutoff=validDate(q?.event_start), seen=validDate(q?.observed_at);
  const event=games.find(g=>String(g.id)===String(q?.canonical_game_id)&&validDate(g.start)===validDate(x?.forecast_start));
  const tip=validDate(event?.start);
  if(!x||!event||q.market_key!==market||!isPair(q.matchup,event)||
   !(cutoff<=tip&&tip-cutoff<=900000&&seen<=now)||
   validDate(x.forecast_start)!==tip||x.away_team!==event.away_code||x.home_team!==event.home_code||
   norm(x.forecast_player)!==norm(item.player))continue;
  const model=window.DS5ModelCards?.nba(q,now,sourceContext);
  if(!model||String(model.playerId)!==playerId||model.team!==team)continue;
  const observation=window.DS5ModelCards?.lineObservation?.(q,sourceContext,now);
  const lineSeen=observation?.status==="current"?validDate(observation.observedAt):seen;
  out.push({researchComparison:true,line:q.line,projection:model.projection,direction:model.signal.side,
   start:event.start,captured:q.captured_at,forecastCapturedAt:model.forecastCapturedAt,seen,lineSeen,
   playerId,team,detailEvent:event,originalQuote:q,evidenceKey:nbaDetailEvidenceKey(q,model)});
 }
 const upcoming=next?out.filter(p=>String(p.detailEvent.id)===String(next.id)):[];
 // The returned line clock chooses the current contract. Same-price versions
 // then keep the latest original receipt and its own frozen forecast together.
 const chosen=(upcoming.length?upcoming:out).sort((a,b)=>b.lineSeen-a.lineSeen||b.seen-a.seen||validDate(b.captured)-validDate(a.captured));
 const first=chosen[0];
 return first&&!chosen.some(x=>x.lineSeen===first.lineSeen&&(x.line!==first.line||
  x.seen===first.seen&&validDate(x.captured)===validDate(first.captured)&&
  (x.projection!==first.projection||x.evidenceKey!==first.evidenceKey)))?first:null;
}
function nbaProjectionOnly(now=Date.now()){
 const item=state.selected,archive=window.DS5ModelOnlySnapshot?.(),matches=window.DS5CurrentSlate?.modelOnlyMatches;
 const playerId=String(item?.player_id??item?.playerId??""),team=String(item?.team||"").toUpperCase();
 if(state.league!=="NBA"||!/^[0-9]+$/.test(playerId)||!team||!supported[state.stat]||typeof matches!=="function"||
  archive?.status!=="IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE"||!Array.isArray(archive.predictions))return null;
 const games=gameRows().filter(g=>String(g.id||"")&&(!state.detailGameId||String(g.id)===state.detailGameId));
 const latest=new Map(),conflicts=new Set(),excluded=new Set(),cards=window.DS5ModelCards;
 for(const p of [...archive.predictions,...(Array.isArray(archive.prediction_versions)?archive.prediction_versions:[])]){
  if(String(p?.player_id)!==playerId||p.team!==team||p.stat!==state.stat||typeof p.player!=="string"||!p.player.trim()||
   p.is_pregame_prediction!==true||p.line!==null||p.direction!==null||typeof p.projection!=="number"||!Number.isFinite(p.projection)||
   !(validDate(p.captured_at)<=now&&validDate(p.captured_at)<validDate(p.start)))continue;
  const matched=games.filter(g=>matches(p,g));if(matched.length!==1)continue;
  const event=matched[0],id=String(event.id),upcoming=validDate(event.start)>now&&!["live","final"].includes(event.state);
  if(upcoming&&(cards?.rosterStatus?.()!=="ready"||cards?.departedBefore?.(playerId,team,p.start,cards?.rosterReports?.()||[],now)))continue;
  if(window.DS5OfficialAvailability?.out(p,event,now)===true){excluded.add(id);continue;}
  const row={projectionOnly:true,sport:"NBA",stat:p.stat,player:p.player,playerId,team,gameId:id,
   line:null,direction:null,projection:p.projection,start:event.start,captured:p.captured_at,
   forecastCapturedAt:p.captured_at,detailEvent:event,upcoming};
  const previous=latest.get(id),seen=validDate(row.captured);
  if(!previous||seen>validDate(previous.captured)){latest.set(id,row);conflicts.delete(id);}
  else if(seen===validDate(previous.captured)&&(row.projection!==previous.projection||row.player!==previous.player))conflicts.add(id);
 }
 const rows=[...latest.values()].filter(p=>!conflicts.has(p.gameId)&&!excluded.has(p.gameId));
 const upcoming=rows.filter(p=>p.upcoming).sort((a,b)=>validDate(a.start)-validDate(b.start));
 return upcoming[0]||rows.sort((a,b)=>validDate(b.start)-validDate(a.start)||validDate(b.captured)-validDate(a.captured))[0]||null;
}
function displayPick(){return state.league==="NBA"?(nbaLabComparison()||chosenPick()||nbaProjectionOnly()):chosenPick();}
function detailModel(p){
 if(!p||p.quoteOnly||p.projectionOnly||n(p.projection)===null)return null;
 if(p.researchComparison){
  const q=p.originalQuote,now=Date.now(),feed=window.DS5MarketCacheSnapshot?.()?.NBA;
  const context=window.DS5ModelCards?.lineContext?.(feed,now),model=window.DS5ModelCards?.nba(q,now,context);
  return model&&q.line===p.line&&model.projection===p.projection&&String(model.playerId)===p.playerId&&
   model.team===p.team&&nbaDetailEvidenceKey(q,model)===p.evidenceKey?
    {...model,lineObservation:window.DS5ModelCards?.lineObservation?.(q,context,now)||null}:null;
 }
 if(p.sport!=="NFL")return null;
 const model=window.DS5ModelCards?.nfl(p);
 return model?{signal:{text:model.text,color:model.color,side:model.side},estimate:model.estimate,
  estimateLabel:model.estimateLabel,estimateNote:model.estimateNote,forecastCapturedAt:p.captured}:null;
}
function savedTime(value){
 const stamp=validDate(value);
 return Number.isFinite(stamp)?new Date(stamp).toLocaleString("en-US",{timeZone:"America/New_York",
  month:"short",day:"numeric",hour:"numeric",minute:"2-digit"})+" ET":"time unavailable";
}
function lineAvailabilityNote(p,model,now=Date.now()){
 const observation=p?.researchComparison&&model?.lineObservation;
 if(observation?.status==="saved_only")return "The latest complete source receipt did not return this saved line.";
 if(observation?.status!=="current")return "Current line availability is unverified.";
 const age=now-validDate(observation.observedAt);
 return age>=0&&age<30*60000&&now<validDate(p.start)?
  "Exact line rechecked "+savedTime(observation.observedAt)+".":
  "Exact line last rechecked "+savedTime(observation.observedAt)+". Current line availability is unverified.";
}
function savedFixture(p){
 const g=p?.detailEvent;
 return g?g.away_code+" @ "+g.home_code+" · "+savedTime(g.start):"Fixture unavailable";
}
function selectedEvent(item){
 const now=Date.now(),team=String(item?.team||"").toUpperCase();
 return gameRows().filter(g=>team&&(g.home_code===team||g.away_code===team)&&g.state==="scheduled"&&validDate(g.start)>now).sort((a,b)=>validDate(a.start)-validDate(b.start))[0]||null;
}
function matchesEvent(p,g){
 const identified=!!p?.playerId||(p?.sport==="NFL"&&p.quoteOnly===true&&p.quoteVerified===true&&!!p.quoteId);
 if(!identified||!g?.id||!Number.isFinite(validDate(p.start))||validDate(p.start)!==validDate(g.start))return false;
 const sides=[String(g.away_code).toUpperCase(),String(g.home_code).toUpperCase()];
 if(sides[0]===sides[1]||!sides.includes(p.team)||!sides.includes(p.opponent)||p.team===p.opponent)return false;
 if(String(p.gameId)===String(g.id))return true;
 // Legacy NBA records use matchup text. Also require exact start and ordered schedule names.
 return p.sport==="NBA"&&p.gameId===p.game&&
   [g.away+" @ "+g.home,g.away_code+" @ "+g.home_code,
    g.away_name&&g.home_name?g.away_name+" @ "+g.home_name:null]
   .filter(Boolean).some(label=>norm(p.game)===norm(label));
}
function renderPlayer(){
 const item=state.league==="NBA"?state.selected:state.nflSelected;
 if(!item){text(one(".hero h1"),"No player selected");return}
 const team=String(item.team||"").toUpperCase(),next=selectedEvent(item);
 text(one(".hero h1"),item.player);
 text(one(".hero .player-name small"),(state.league==="NBA"?"NBA":"NFL")+" · "+team+(item.position?" · "+item.position:""));
 renderPlayerSummary();
 text(one(".next-match"),next?String(next.away_code)+" @ "+String(next.home_code):"Next matchup not in schedule");
 text(one(".hero-tile .tilebottom"),next?new Date(validDate(next.start)).toLocaleString("en-US",{timeZone:"America/New_York",month:"short",day:"numeric",hour:"numeric",minute:"2-digit"})+" ET · schedule source":"No verified next game");
 const photo=one(".portrait img");photo.hidden=true;photo.removeAttribute("src");
 const fallback=one(".portrait-fallback");text(fallback,item.player.split(" ").slice(0,2).map(x=>x[0]).join("").toUpperCase());
 state.playerPhoto=null;const seq=++photoRequest;resolvePhoto(item,seq);
}
function renderPlayerSummary(){
 const item=state.league==="NBA"?state.selected:state.nflSelected;
 if(!item)return;
 const avg=state.league==="NBA"?item.metrics?.[state.stat]?.season:chosenPick()?.form?.season;
 text(one(".hero .subline"),statName()+(n(avg)!==null?" · "+fmt(avg)+" season average":""));
 // The legacy four-stat strip remains hidden. Clear its NBA-only labels so
 // NFL completions, yards, or attempts can never appear under PTS or REB.
 all(".player-stats > div").forEach((cell,i)=>{
  text(cell.querySelector("span"),state.league==="NBA"?stats[i]:i===0?statName():"");
  text(cell.querySelector("b"),state.league==="NBA"?fmt(item.metrics?.[stats[i]]?.season):i===0?fmt(avg):"—");
 });
}
function logsOfSelected(){
 if(state.league==="NBA"){
  const x=state.selected?.log;
  return Array.isArray(x)?x.filter(row=>Array.isArray(row)&&row.length>=7&&n(row[supported[state.stat][1]])!==null&&Number.isFinite(validDate(row[0]))).map(row=>({date:row[0],opp:String(row[1]||""),value:n(row[supported[state.stat][1]]),minutes:n(row[6])})).sort((a,b)=>validDate(a.date)-validDate(b.date)):[];
 }
 const p=chosenPick()||picksOfSelected().filter(x=>x.stat===state.stat&&Array.isArray(x.logs)).sort((a,b)=>validDate(b.captured)-validDate(a.captured))[0];return Array.isArray(p?.logs)?p.logs.filter(x=>n(x?.actual)!==null).map((x,i)=>({date:x.date||"Week "+String(x.week??i+1),opp:x.opponent||"",value:n(x.actual),minutes:null})):[];
}
function renderBars(rows,line){
 const chart=$("bars"),labels=$("barlabels");
 chart.replaceChildren();labels.replaceChildren();
 if(!rows.length){const p=document.createElement("p");p.className="dataempty";p.textContent="No recent completed-game log";chart.append(p);return}
 const subset=rows.slice(-10),high=Math.max(1,...subset.map(r=>r.value),n(line)||0),low=Math.min(0,...subset.map(r=>r.value));
 const step=high>100?25:high>40?10:high>10?5:1;
 const max=Math.ceil(high/step)*step,min=Math.floor(low/step)*step,range=max-min;
 [1,.75,.5,.25,0].forEach((fraction,i)=>{const ax=document.createElement("span");ax.className="axislabel axis-"+[40,30,20,10,0][i];ax.style.setProperty("--axis-position",String(fraction));ax.textContent=String(Math.round((min+range*fraction)*10)/10);chart.append(ax)});
 subset.forEach(r=>{const b=document.createElement("div");b.className="bar tooltip";b.classList.toggle("bar-negative",r.value<0);b.style.setProperty("--v",String((r.value-min)/range*40));b.style.setProperty("--bar-height",String(Math.abs(r.value)/range));b.style.setProperty("--bar-bottom",String((Math.min(0,r.value)-min)/range));b.dataset.label=String(r.value);b.dataset.tip=r.date+(r.opp?" vs "+r.opp:"")+": "+r.value+" "+statName()+(r.minutes===null?"":", "+r.minutes+" min");b.title=b.dataset.tip;b.setAttribute("aria-label",b.dataset.tip);chart.append(b);const a=document.createElement("span");a.textContent=/^\d{4}-\d{2}-\d{2}/.test(r.date)?r.date.slice(5,10).replace("-","/"):r.date.replace(/^Week /,"W");labels.append(a)});
}
function renderTrend(rows){
 const svg=$("trend-svg");svg.replaceChildren();
 if(rows.length<2)return;
 const W=310,subset=rows.slice(-30),max=Math.max(1,40,...subset.map(r=>r.value));
 const pts=subset.map((v,i)=>[25+i*280/(subset.length-1),125-v.value/max*105]);
 const d="M"+pts.map(p=>p.join(",")).join(" L");
 const ns="http://www.w3.org/2000/svg";
 const path=document.createElementNS(ns,"path");path.setAttribute("d",d);path.setAttribute("fill","none");path.setAttribute("stroke","#cc62ff");path.setAttribute("stroke-width","2.5");svg.append(path);
 pts.forEach(p=>{const c=document.createElementNS(ns,"circle");c.setAttribute("cx",p[0]);c.setAttribute("cy",p[1]);c.setAttribute("r","2.5");c.setAttribute("fill","#e4a9ff");svg.append(c)});
}
function makeStats(){
 const item=state.league==="NBA"?state.selected:state.nflSelected;
 if(!item)return;
 const logs=logsOfSelected(),p=displayPick();
 const v=logs.map(x=>x.value);
 text($("games-title"),statName()+" · last "+Math.min(v.length,10)+" games");
 text($("games-avg"),v.length?fmt(v.slice(-10).reduce((s,x)=>s+x,0)/Math.min(v.length,10)):"—");
 text($("trend-title"),item.player+" · "+state.stat+" trend ("+v.length+" games)");
 const trendavg=one("#trends .charttitle b");text(trendavg,v.length?fmt(v.reduce((a,b)=>a+b,0)/v.length):"—");
 renderBars(logs,p?.line);renderTrend(logs);
 const logRows=logs.slice(-30).reverse();
 $("player-game-log").hidden=!logRows.length;
 rowTable("#detail-game-log",logRows.map(x=>[x.date,x.opp||"—",x.value,x.minutes??"—"]));
 const minutesHead=one("#player-game-log th:last-child");if(minutesHead)minutesHead.hidden=state.league!=="NBA";
 all("#detail-game-log td:last-child").forEach(cell=>{cell.hidden=state.league!=="NBA"});
 text(one("#player-game-log th:nth-child(3)"),statName());
 const stat=state.stat;
 if(state.league==="NBA"){
  const labels={PTS:"Points",REB:"Rebounds",AST:"Assists",PRA:"Points + Rebounds + Assists"};
  text(one("#teammates h2"),"Teammate Impact ("+stat+")");setTable("#teammates tbody",3,"Not available: source has no verified teammate on/off participation");
  text(one("#splits h2"),"More stats");
  const mf=item.metrics?.[stat]||{};
  const rows=[
   ["Last 5 completed",Math.min(5,logs.length),fmt(mf.l5),historical(logs.slice(-5),p)],
   ["Last 10 completed",Math.min(10,logs.length),fmt(mf.l10),historical(logs.slice(-10),p)],
   ["Season sample",item.games??logs.length,fmt(mf.season),"—"]
  ];rowTable("#splits tbody",rows);
 }else {
  text(one("#teammates h2"),"Teammate Impact");setTable("#teammates tbody",3,"NFL teammate on/off not in current published feed");
  rowTable("#splits tbody",[["Published season",p?.form?.games??"—",fmt(p?.form?.season),"—"],["Recent logs",logs.length,logs.length?fmt(logs.reduce((a,b)=>a+b.value,0)/logs.length):"—",historical(logs,p)]]);
 }
 const detailEvidence=detailModel(p),detailSide=detailEvidence?detailEvidence.signal.side:p?.direction;
 text($("detail-history-note"),p&&["MORE","LESS"].includes(detailSide)?
  "Past games "+(detailSide==="MORE"?"over ":"under ")+fmt(p.line)+" "+statName().toLowerCase()+". Ties do not count as clears. These counts describe past results, not the chance for this matchup.":
  "Completed-game averages. A saved line is needed to compare past results.");
 const mm=one("#matchup .charttitle"),event=selectedEvent(item);
 const opp=event&&(event.away_code===String(item.team||"").toUpperCase()?event.home_code:event.away_code);
 text(mm,opp?item.player+" vs "+opp+" · no verified matchup comparison published":"Scheduled opponent not verified");
 rowTable("#matchup tbody",stats.map(k=>[k,fmt(item.metrics?.[k]?.season),"—","—"]));
 const cols=all("#matchup th");if(cols[1])text(cols[1],item.team||"Player");if(cols[2])text(cols[2],"Opp defense");if(cols[3])text(cols[3],"Edge");
 const context=one(".contextlist");context.replaceChildren();
 const notes=[
  "Last "+Math.min(10,logs.length)+" observed games: "+(v.length?fmt(v.slice(-10).reduce((a,b)=>a+b,0)/Math.min(10,v.length))+" "+stat:"unavailable"),
  "Source: "+(state.league==="NBA"?(state.form?.source||"third-party completed game logs"):"NFL frozen standard lines"),
  "Defense vs position: unavailable until verified",
  "Teammate on/off and current injuries: not independently verified",
  "No historical hit fraction is used as a matchup hit estimate"
 ];
 for(const note of notes){const p=document.createElement("p");p.textContent="• "+note;context.append(p)}
}
function historical(logs,p){
 if(!p||n(p.line)===null||!logs.length)return "—";
 const model=detailModel(p),side=model?model.signal.side:p.direction;
 if(!["MORE","LESS"].includes(side))return "—";
 const valid=logs.filter(x=>n(x.value)!==null);
 return valid.filter(x=>side==="MORE"?x.value>p.line:x.value<p.line).length+"/"+valid.length+" past games";
}
// A vendor label can explain an unlinked quote. It never becomes a player
// record, comparison, probability or pick. Keep it outside displayPick().
function unlinkedQuoteNotice(now=Date.now()){
 const item=state.selected,market=labKeys[state.stat],collect=window.DS5GameLines?.collect;
 if(state.league!=="NBA"||!market||!item?.team||!item.player||typeof collect!=="function")return null;
 const games=gameRows(),game=state.detailGameId?games.find(g=>String(g.id)===state.detailGameId):selectedEvent(item);
 if(!game||![game.away_code,game.home_code].includes(item.team))return null;
 const raw=window.DS5MarketCacheSnapshot?.()?.NBA?.quotes;
 if(!Array.isArray(raw))return null;
 const quotes=raw.filter(q=>q?.canonical_game_id===String(game.id)&&q.market_key===market&&q.player===item.player);
 if(quotes.length!==1)return null;
 const q=quotes[0];
 if(q.model_attachment!=null||q.player_identity_verified!==false||q.model_projection!==null||
    q.grade!==null||q.hit_estimate!==null)return null;
 const {lines}=collect({league:"NBA",games,picks:[]},{league:"NBA",gameId:game.id},now,{market:{NBA:{quotes}}});
 if(lines.length!==1||lines[0].comparison||lines[0].stat!==state.stat)return null;
 return {title:"Quote only · "+state.stat+" "+fmt(lines[0].line),
  note:"PrizePicks listed this name for "+game.away_code+" @ "+game.home_code+". No verified player forecast is linked to the quote."};
}
function renderProp(){
 const p=displayPick(),dt=validDate(p?.start),has=!!p&&!p.quoteOnly&&n(p.projection)!==null,projectionOnly=p?.projectionOnly===true;
 const unlinked=p?null:unlinkedQuoteNotice();
 const model=detailModel(p),cert=has&&!projectionOnly&&!model&&!p.researchComparison&&window.DamesPicksModel?.hitEstimate?.(p);
 // Saved model evidence can be displayed without qualifying as a fresh,
 // calibrated pick. The promotion policy still governs Top5 independently.
 const action=model||projectionOnly?null:window.DamesPickPolicy?.decision(p,{hit:cert});
 const side=model?model.signal.side:p?.direction;
 const pass=model?!side:action?.status==="pass";
 const mode=model?.researchOnly?model.signal.text:pass?"PASS":side==="MORE"?"Over":side==="LESS"?"Under":"Direction unverified";
 const archived=projectionOnly?!p.upcoming:(model?.archived??(dt<=Date.now())),snapshot=archived?"Archived":"Saved";
 $("lab").classList.toggle("detail-no-record",!p);
 $("lab").classList.toggle("detail-projection-only",projectionOnly);
 text(one(".focus-line"),p?mode+" "+fmt(p.line)+" "+state.stat+" · "+snapshot.toLowerCase()+" · "+savedFixture(p):unlinked?.title||"No verified comparison");
 text($("prop-line"),p?mode+" "+fmt(p.line)+" · "+snapshot+" standard line · "+savedFixture(p):unlinked?.title||"No verified comparison");
 text($("model-proj"),has?fmt(p.projection):"—");
 text($("focus-proj"),has?fmt(p.projection):"—");
 const edge=has&&!model?.researchOnly&&n(p.line)!==null?((side==="LESS"?p.line-p.projection:p.projection-p.line)):null;
 text($("model-edge"),edge===null?"—":(edge>=0?"+":"")+fmt(edge));
 text($("focus-edge"),edge===null?"—":(edge>=0?"+":"")+fmt(edge));
 const rate=model?model.estimate:cert?.opponentAwareVerified===true?cert.rate:null;
 const good=(!pass||model?.researchOnly)&&n(rate)!==null&&rate>=0&&rate<=1;
 const displayed=good?Math.round(rate*100)+"%":"—";
 const estimateLabel=good||model?.researchOnly?(model?.estimateLabel||"Hit estimate"):"Hit estimate";
 const proofNote=model?.estimateNote||"";
 const modelNote=model?proofNote.replace(model.forecastCapturedAt,savedTime(model.forecastCapturedAt)):"";
 const savedNote=projectionOnly?snapshot+" pregame projection captured "+savedTime(p.captured)+". No line or hit estimate is attached to this forecast.":model?snapshot+" line captured "+savedTime(p.captured)+". "+(model.researchOnly?modelNote:pass?
  "No lean: the projection is within 0.25 of the saved line.":good?modelNote:
  "No compatible frozen probability reference for this saved line.")+" "+lineAvailabilityNote(p,model):null;
 text($("detail-fixture"),p?savedFixture(p):unlinked?.title||"No verified comparison for this stat");
 const compact=document.body.dataset.appShell==="simple";
 text($("detail-status"),compact?(p?(archived?"Past game":projectionOnly?"No line":""):"Projection pending"):p?(projectionOnly?(archived?"Archived projection only":"Projection only"):snapshot)+" · captured "+savedTime(p.captured):"Projection pending");
 $("detail-status").hidden=compact&&!$("detail-status").textContent;
 text($("detail-lean"),model?.researchOnly?model.signal.text:has?(pass?"No lean":mode==="Over"?"Leans over":mode==="Under"?"Leans under":"Direction unavailable"):"No projection");
 $("detail-lean").dataset.side=!pass&&has&&["MORE","LESS"].includes(side)?side:"";
 text($("detail-line"),p?fmt(p.line):"—");
 text(one(".detail-line small"),snapshot+" line");
 text($("detail-estimate-context"),unlinked?unlinked.note:model?.researchOnly?(good?"Uncalibrated estimate for the projected side · research only":"Research only · no qualifying estimate"):
  projectionOnly?"No saved line is attached. A lean and hit estimate need a matching line.":good?
  "Chance of going "+(side==="LESS"?"under":"over")+" the saved line"+(estimateLabel==="Model estimate"?" · not yet calibrated":""):
  has?(pass?"Projection is close to the saved line; no lean.":"A matching probability is not available for this saved line."):"No verified projection is available here. Check Today for saved quotes.");
 if(compact&&model?.researchOnly)text($("detail-estimate-context"),good?
  (p.projection>p.line?"Above line":p.projection<p.line?"Below line":"At line")+" · unvalidated estimate":"Estimate not available");
 if(compact&&projectionOnly)text($("detail-estimate-context"),"Waiting for a matching line");
 // Push is displayed only alongside an estimate accepted by the shared proof
 // validator. It stays separate from the probability of the displayed side.
 const pushRate=good&&model?.estimateLabel==="Model estimate"?
  n(p.researchComparison?p.originalQuote?.model_attachment?.probability?.push:p.matchupPreview?.pushRate):null;
 $("detail-push").hidden=pushRate===null||pushRate<=0;
 text($("detail-push"),pushRate!==null&&pushRate>0?(pushRate*100).toFixed(1)+"% chance of a tie (push), counted separately.":"");
 $("player-evidence").hidden=!p&&!(compact&&(state.selected||state.nflSelected));
 text(one(".ringcenter b"),displayed);
 text(one(".ringcenter small"),estimateLabel);
 text(one('[aria-label="Prop hit estimate"] h2'),good&&estimateLabel==="Model estimate"?"Model estimate":"Prop Hit Estimate");
 const ring=one(".greenring");ring.style.background=good?"conic-gradient(#36dc98 "+(rate*360)+"deg,#483d58 0)":"#40364e";
 const metrics=all(".metricboxes .metricbox b");
 if(metrics[2])text(metrics[2],displayed);if(metrics[3])text(metrics[3],"—");
 const focusPct=all(".focus-stats b")[1];text(focusPct,displayed);
 text(all(".metricboxes .metricbox small")[2],estimateLabel);
 text(all(".focus-stats small")[1],estimateLabel);
 for(const node of [one(".ringcenter b"),metrics[2],focusPct])if(node)node.title=good?proofNote||"Verified saved model estimate":"";
 text(one(".bulletnotes"),savedNote||(pass?action?.reason:good?"Verified pregame matchup-based estimate; "+(cert.calibrated?"calibrated":"not prospectively calibrated"):"No certified matchup-conditioned hit estimate for this captured standard line"));
 const hist=$("histogram");hist.replaceChildren(Object.assign(document.createElement("p"),{className:"dataempty",textContent:"No verified forecast distribution published"}));
 text(one(".grading-head small"),"Settlements from frozen standard lines only");
 const graded=picksOfSelected().filter(x=>x.stat===state.stat&&x.grade==="GRADED"&&typeof x.hit==="boolean"&&n(x.actual)!==null).sort((a,b)=>validDate(b.start)-validDate(a.start)).slice(0,8);
 $("player-past-predictions").hidden=!graded.length;
 text(one("#player-past-predictions > summary"),"Past predictions"+(graded.length?" ("+graded.length+")":""));
 if(graded.length)rowTable("#grading tbody",graded.map(x=>[(x.start||"").slice(0,10),x.opponent||"—",(x.direction==="MORE"?"Over ":x.direction==="LESS"?"Under ":"")+fmt(x.line),fmt(x.actual),x.hit?"Hit":"Miss","Settled"]));
 else setTable("#grading tbody",6,"No verified settled standard-line predictions found for this player/stat");
 const pdesc=one("#lab .muted[style]");if(pdesc)text(pdesc,"Frozen pregame predictions and exact standard lines, when published");
 const disclosure=one("#lab .labgrid .muted");
 if(disclosure)text(disclosure,savedNote||(p?snapshot+" line captured "+savedTime(p.captured)+". ":"")+(pass?(action?.reason||"No qualifying model lean.")+" Forecast and original quote remain saved for grading.":has?(dt<Date.now()?"Archived forecast. ":"")+(good?"Matchup estimate verified by model adapter.":"Hit estimate unavailable; historical hit percentages are not a matchup probability."):"Projection not published for this saved line.")+" Current line availability is unverified.");
}
let answerMode="stats";
function answer(mode="stats"){
 answerMode=mode;
 const item=state.league==="NBA"?state.selected:state.nflSelected;
 const p=displayPick(),logs=logsOfSelected();if(!item){text($("aianswer"),"No verified player is selected.");return}
 if(mode==="alternate"){
  const options=picksOfSelected().filter(x=>x.start===p?.start&&x.stat!==state.stat&&x.quoteOnly!==true&&n(x.projection)!==null).slice(0,3);
  text($("aianswer"),options.length?"Other frozen markets: "+options.map(x=>x.stat+" "+fmt(x.line)+" / projection "+fmt(x.projection)).join("; ")+". These aren't guaranteed picks.":"No alternate frozen standard market has been verified for this player and game.");return
 }
 if(mode==="compare"){
  const model=detailModel(p);
  if(model){
   const estimate=n(model.estimate)!==null&&(model.researchOnly||model.signal.side)?" "+model.signal.text+" model estimate "+
    Math.round(model.estimate*100)+"%. "+model.estimateNote:" Model estimate unavailable for this saved line.";
   text($("aianswer"),(p.researchComparison?"PrizePicks standard ":"Standard ")+state.stat+" line "+fmt(p.line)+
    ", pregame frozen projection "+fmt(p.projection)+". "+savedFixture(p)+". Line captured "+p.captured+
    ". Projection saved "+model.forecastCapturedAt+"."+estimate+" "+lineAvailabilityNote(p,model));
   return;
  }
  text($("aianswer"),p&&n(p.line)!==null?"Standard "+state.stat+" line "+fmt(p.line)+(n(p.projection)!==null?", pregame frozen projection "+fmt(p.projection):", projection missing")+". Captured "+(p.captured||"timestamp unavailable")+". Historical hit percentages are not the model's matchup probability.":"No exact captured standard line to compare. No model value was inferred.");return
 }
 const metric=item.metrics?.[state.stat],v=logs.slice(-10);
 text($("aianswer"),item.player+" ("+item.team+"): "+state.stat+". "+(metric?.l5!==undefined?"L5 average "+fmt(metric.l5)+"; ":"")+(metric?.l10!==undefined?"L10 average "+fmt(metric.l10)+"; ":"")+(v.length?v.length+" completed game logs available. ":"No verified recent logs. ")+(p&&n(p.projection)!==null?"Frozen projection "+fmt(p.projection)+" against standard "+fmt(p.line)+". ":"No current verified frozen projection. ")+"Source: "+(state.league==="NFL"?"Published frozen NFL standard-line records":state.form?.source||"verified completed-game logs")+". No unsupported injury/defense claims.");
}
function refreshLabComparison(){
 if(state.league!=="NBA"||!state.selected)return;
 makeStats();renderProp();answer(answerMode);
}
for(const event of ["ds5:market-cache-updated","ds5:roster-context-updated","ds5:availability-updated","ds5:model-archive-updated"]){
 document.addEventListener(event,refreshLabComparison);
}
function choose(name,market,playerId,team,gameId){
 const group=state.league==="NBA"?state.form?.players:state.nflPicks;
 const found=Array.isArray(group)?group.find(p=>norm(p.player)===norm(name)&&(!playerId||String(p.player_id||p.playerId)===String(playerId))&&(!team||p.team===team)):null;
 // Publish this attempt's result, rather than let the shell infer success from
 // an earlier selected name or an input changed by a later browser event.
 state.playerLookup=Object.freeze({query:String(name||""),league:state.league,matched:!!found});
 if(!found){
  if(state.league==="NBA")state.selected=null;else state.nflSelected=null;
  state.detailGameId=null;state.playerPhoto=null;photoRequest++;
  render();changeNotice("Player not found in available "+state.league+" feed");return false;
 }
 state.detailGameId=gameId===undefined||gameId===null||gameId===""?null:String(gameId);
 if(state.league==="NBA"){state.selected=found;if(market&&supported[market]){state.stat=market;wireNBAStat()}}else {state.nflSelected=found;state.stat=market||found.stat;wireNFLStat()}
 $("search").value=found.player;
 render();if(document.body.dataset.appShell!=="simple")$("intelligence")?.scrollIntoView({block:"start"});
 return true;
}
function render(){
 renderNum++;renderGames();
 const selected=state.league==="NBA"?state.selected:state.nflSelected;
 document.body.classList.toggle("ds5-no-selected-player",!selected);
 if(selected){renderPlayer();makeStats();renderProp();answer()}
 else text(one(".hero h1"),"No player selected"); 
 const available=(state.league==="NBA"?state.form?.players||[]:state.nflPicks);
 const names=[...new Set(available.slice(0,1000).map(p=>p.player))];
 const optionsKey=JSON.stringify(names);
 if(optionsKey!==playerOptionsKey){
  list.replaceChildren(...names.map(name=>{const o=document.createElement("option");o.value=name;return o}));
  playerOptionsKey=optionsKey;
 }
 document.dispatchEvent(new Event("ds5:data-updated"));
}
async function resolvePhoto(item,seq){
 // External roster headshots require an explicit licensed-media opt-in.
 // On public DS5 the verified-data initials fallback remains visible instead
 // of a blocked CORS lookup or unlicensed player photo.
 // Never derive a roster ID from an unrelated player feed.
 if(window.DAMES_ENABLE_LICENSED_PLAYER_PHOTOS!==true)return;
 const sport=state.league==="NBA"?"basketball/nba":"football/nfl";
 const head="https://site.api.espn.com/apis/site/v2/sports/"+sport+"/teams";
 try{
  let teams=teamsCache.get(sport);
  if(!teams){const j=await remote(head);teams=j?.sports?.[0]?.leagues?.[0]?.teams?.map(x=>x.team||x)||[];teamsCache.set(sport,teams)}
  const team=teams.find(t=>String(t.abbreviation||"").toUpperCase()===String(item.team||"").toUpperCase());
  if(!team?.id)return;
  const data=await remote(head+"/"+encodeURIComponent(team.id)+"/roster");
  const roster=(data.athletes||[]).flatMap(a=>Array.isArray(a.items)?a.items:[a]);
  const matches=roster.filter(a=>norm(a.displayName||a.fullName||a.name)===norm(item.player));
  if(matches.length!==1||!matches[0].id)return;
  const href=matches[0].headshot?.href;
  if(typeof href!=="string")return;const u=new URL(href);
  if(u.protocol!=="https:"||u.hostname!=="a.espncdn.com")return;
  if(seq!==photoRequest)return;
  const img=one(".portrait img");
  img.onload=()=>{if(seq!==photoRequest)return;img.hidden=false;const fb=one(".portrait-fallback");if(fb)fb.hidden=true;state.playerPhoto={source:"ESPN roster",athleteId:String(matches[0].id),url:u.href};changeNotice(state.notice.replace(" · Photo unavailable","")+" · ESPN roster photo (development preview, rights review required)")};
  img.onerror=()=>{img.hidden=true};
  img.alt=item.player+" · ESPN roster headshot (rights clearance required before commercial use)";
  img.referrerPolicy="no-referrer";img.src=u.href;
 }catch(_){/* Missing/unlicensed/blocked headshots must degrade gracefully. */}
}
function bindPlayerSearch(input,button,commit){
 // The draft belongs to input/change events, not a later native focus/blur
 // transition. Preserve the pointer's explicit query until its click commits.
 let draft=String(input.value||""),pointerQuery=null,enterPending=false;
 const setQuery=value=>{draft=String(value??"");pointerQuery=null;enterPending=false;input.value=draft;};
 const submit=query=>{
  setQuery(query);const result=commit(query);
  input.dispatchEvent(new Event("dames:player-search-committed"));return result;
 };
 for(const event of ["input","change"])input.addEventListener(event,()=>{draft=input.value;});
 input.addEventListener("focus",()=>{pointerQuery=null;enterPending=false;});
 input.addEventListener("keydown",event=>{
  if(event.key==="Enter")enterPending=!event.isComposing;
 });
 input.addEventListener("keyup",event=>{
  if(event.key!=="Enter")return;
  const ready=enterPending&&!event.isComposing;enterPending=false;
  // Native datalist selection emits input/change between keydown and keyup.
  if(ready)submit(draft);
 });
 button.addEventListener("pointerdown",()=>{pointerQuery=draft;});
 document.addEventListener("pointercancel",()=>{pointerQuery=null;},true);
 document.addEventListener("pointerup",event=>{if(!button.contains(event.target))pointerQuery=null;},true);
 button.addEventListener("keydown",()=>{pointerQuery=null;});
 button.addEventListener("click",()=>submit(pointerQuery===null?draft:pointerQuery));
 return {setQuery};
}
function wire(){
 $("stat").replaceChildren(...Object.entries(supported).map(([key,[label]])=>{const o=document.createElement("option");o.value=key;o.textContent=label==="pra"?"PRA":label[0].toUpperCase()+label.slice(1);return o}));
 $("stat").value=state.stat;
 $("stat").addEventListener("change",e=>{state.stat=e.target.value;renderPlayerSummary();makeStats();renderProp();answer()});
 $("search").addEventListener("keydown",e=>{if(e.key==="Enter"){e.preventDefault();choose(e.target.value)}});
 all("[data-scroll]").forEach(b=>b.addEventListener("click",()=>{if(document.body.dataset.appShell==="simple")return;const id=b.dataset.scroll,section=$(id);if(section)section.scrollIntoView({behavior:"smooth"});all("[data-scroll]").forEach(x=>x.classList.toggle("active",x.dataset.scroll===id))}));
 $("games-btn").addEventListener("click",()=>{$("sports").scrollIntoView({behavior:"smooth"});changeNotice("The Sports Center displays published schedule; a separate verified score is required to label LIVE.")});
 all("[data-action]").forEach(b=>b.addEventListener("click",()=>answer(b.dataset.action)));
 const sourceLink=document.createElement("a");sourceLink.href="index.html";sourceLink.className="legacy-link";sourceLink.textContent="Original live app ↗";sourceLink.setAttribute("aria-label","Open current NBA and NFL website");one(".headicons")?.replaceWith(sourceLink);
 const leagueNav=document.createElement("div");leagueNav.className="sport-nav";leagueNav.setAttribute("aria-label","Sport");
 for(const sport of ["NBA","NFL"]){
  const b=document.createElement("button");b.type="button";b.textContent=sport;b.className=sport===state.league?"selected":"";
  b.addEventListener("click",()=>{
   if(sport===state.league)return;
   state.lastStats={...(state.lastStats||{}),[state.league]:state.stat};
   state.league=sport;state.detailGameId=null;
   state.stat=state.lastStats[sport]||(sport==="NBA"?"PTS":state.nflSelected?.stat||"");
   all(".sport-nav button").forEach(btn=>btn.classList.toggle("selected",btn.textContent===sport));
   if(sport==="NFL")loadNFL();
   else if(state.form){wireNBAStat();if(state.nbaReadyNotice)changeNotice(state.nbaReadyNotice);render();}
  });leagueNav.append(b);
 }
 const toolsBar=document.createElement("div");toolsBar.className="connected-tools";toolsBar.append(leagueNav);const mobile=document.createElement("div");mobile.className="mobile-search";const search=document.createElement("input");search.id="mobile-player-search";search.setAttribute("list","concept3-players");search.placeholder="Find player…";search.setAttribute("aria-label","Find player");const go=document.createElement("button");go.type="button";go.textContent="Search";playerSearch=bindPlayerSearch(search,go,choose);mobile.append(search,go);toolsBar.append(mobile);const back=document.createElement("a");back.href="index.html";back.className="connected-back";back.textContent="Current live app ↗";toolsBar.append(back);status.after(toolsBar);
}
let nflGradeRequest=null,lastNFLGradeAttempt=0;
function refreshNFLGradeHealth(){
 if(nflGradeRequest||Date.now()-lastNFLGradeAttempt<120000)return;
 lastNFLGradeAttempt=Date.now();
 state.nflGradingStatus="loading";
 nflGradeRequest=get("nfl/data/grading_health_2026.json","json",8000).then(health=>{
  state.nflGrading=health;
  state.nflGradingStatus="loaded";
 }).catch(()=>{
  state.nflGrading=null;
  state.nflGradingStatus="unavailable";
 }).finally(()=>{
  nflGradeRequest=null;
  if(state.league==="NFL")document.dispatchEvent(new Event("ds5:data-updated"));
 });
}
function nflLoadedNotice(){return state.nflFrozenStatus==="complete"?
 "NFL linked: "+state.nflPicks.length+" valid standard-line records. No fabricated NFL game logs or probabilities.":
 state.nflFrozenCapture?"NFL refresh unavailable; showing the prior saved snapshot by capture time.":
 "NFL schedule and available archives loaded; the current saved prop snapshot is unavailable."}
let lastNFLLoad=0;
async function loadNFL(force=false){
 refreshNFLGradeHealth();
 if(state.nflLoading)return;
 if(!force&&state.nflReady&&Date.now()-lastNFLLoad<300000){if(state.league==="NFL"){changeNotice(nflLoadedNotice());wireNFLStat();render();}return}
 state.nflLoading=true;lastNFLLoad=Date.now();
 if(state.league==="NFL"&&!state.nflReady)changeNotice("Loading published NFL standard props and 2026 schedule…");
 try{
  const m=window.DamesPicksModel;
  const [sched,manifest,arch,quoteOnly]=await Promise.allSettled([get("nfl/data/schedule_2026.json"),get("nfl/data/latest_2026.json"),get("nfl/data/active_frozen_2026.json"),get("nfl/data/standard_quote_only_2026.json")]);
  if(sched.status==="fulfilled"&&Array.isArray(sched.value?.games)&&sched.value.games.length)state.nflSchedule=sched.value;
  if(!state.nflSchedule){if(state.league==="NFL")changeNotice("NFL schedule unavailable; recheck published lines to retry.");return}
  if(arch.status==="fulfilled"&&arch.value?.scope==="EXACT_ARCHIVED_PREGAME_ROWS"&&Array.isArray(arch.value.records))state.nflArchive=arch.value.records;
  const previous=validDate(state.nflFrozenCapture);
  const validManifest=candidate=>{
   const files=candidate?.files,stamp=validDate(candidate?.captured_at);
   return candidate?.season===2026&&Number.isInteger(candidate.rows)&&candidate.rows>0&&
    Array.isArray(files)&&files.length>0&&files.length<=40&&new Set(files).size===files.length&&
    files.every(name=>/^latest_2026_\d{2}\.csv$/.test(name))&&stamp<=Date.now()&&
    (!Number.isFinite(previous)||stamp>=previous);
  };
  const loadChunks=async(candidate,timeout=14000)=>{
   const sets=await Promise.allSettled(candidate.files.map(async name=>m.csv(await get("nfl/data/"+name,"text",timeout))));
   return sets.every(x=>x.status==="fulfilled"&&x.value.length&&x.value.every(row=>row.captured_at===candidate.captured_at))&&
    sets.reduce((sum,x)=>sum+x.value.length,0)===candidate.rows?sets.map(x=>x.value):null;
  };
  let candidate=manifest.status==="fulfilled"?manifest.value:null;
  state.nflFrozenStatus="unavailable";
  if(validManifest(candidate)){
   let chunks=await loadChunks(candidate);
   if(!chunks){
    // Manifest and public shards can cross a Pages publication. Re-read
    // once; never combine chunks or publish an older/incomplete snapshot.
    const refreshed=await get("nfl/data/latest_2026.json","json",6000).catch(()=>null);
    const originalTime=validDate(candidate.captured_at), refreshedTime=validDate(refreshed?.captured_at);
    if(validManifest(refreshed)&&(refreshedTime>originalTime||
       (refreshedTime===originalTime&&refreshed.rows===candidate.rows&&
        JSON.stringify(refreshed.files)===JSON.stringify(candidate.files)))){
     candidate=refreshed;chunks=await loadChunks(candidate,8000);
    }
   }
   if(chunks){state.nflCurrentChunks=chunks;state.nflFrozenCapture=candidate.captured_at;state.nflFrozenStatus="complete";}
  }
  const quoteCandidate=quoteOnly.status==="fulfilled"?quoteOnly.value:null;
  const quoteTime=validDate(quoteCandidate?.captured_at),previousQuote=validDate(state.nflQuoteOnly?.captured_at);
  if(quoteCandidate?.schema==="NFL_STANDARD_QUOTE_ONLY_V1"&&quoteTime<=Date.now()&&
     (!Number.isFinite(previousQuote)||quoteTime>=previousQuote))state.nflQuoteOnly=quoteCandidate;
  state.nflPicks=m.mergeNFLQuoteOnly(m.nfl([state.nflArchive||[],...(state.nflCurrentChunks||[])],state.nflSchedule),
   m.nflQuoteOnly(state.nflQuoteOnly,state.nflSchedule));
  state.nflReady=true;
  if(state.league==="NFL"){
   wireNFLStat();render();refreshDirectScores();changeNotice(nflLoadedNotice());
  }
 }finally{
  state.nflLoading=false;
  if(state.league==="NFL")document.dispatchEvent(new Event("ds5:data-updated"));
 }
}
document.addEventListener("ds5:recheck-published-lines",()=>{if(state.league==="NFL")loadNFL(true);});
document.addEventListener("visibilitychange",()=>{if(!document.hidden&&state.league==="NFL"&&Date.now()-lastNFLLoad>=300000)loadNFL();});
setInterval(()=>{if(!document.hidden&&state.league==="NFL"&&Date.now()-lastNFLLoad>=300000)loadNFL();},60000);
function wireNBAStat(){const keys=["PTS","REB","AST","PRA"];$("stat").replaceChildren(...keys.map(k=>{const o=document.createElement("option");o.value=k;o.textContent=statNames[k];return o}));$("stat").value=state.stat;}
function wireNFLStat(){
 const keys=[...new Set(picksOfSelected().map(p=>p.stat))];
 if(!keys.includes(state.stat))state.stat=keys.includes(state.nflSelected?.stat)?state.nflSelected.stat:keys[0]||"";
 $("stat").replaceChildren(...keys.map(k=>{const o=document.createElement("option");o.value=k;o.textContent=k;return o}));
 $("stat").value=state.stat;
}
let publishedNFLBusy=false,publishedNFLAt=0;
async function refreshPublishedNFLScore(){
 if(publishedNFLBusy||document.hidden||state.league!=="NFL"||Date.now()-publishedNFLAt<60000)return;
 publishedNFLBusy=true;publishedNFLAt=Date.now();
 try{
  const receipt=await get("nfl/data/live_2026.json","json",5000),now=Date.now(),at=validDate(receipt?.checked_at);
  if(receipt?.status==="ok"&&receipt.source==="espn_public_scoreboard"&&Array.isArray(receipt.games)&&
   at>now-1200000&&at<=now+120000&&!(at<validDate(state.nflPublishedLive?.checked_at))){
   state.nflPublishedLive=receipt;
   if(state.league==="NFL"){renderGames();document.dispatchEvent(new Event("ds5:data-updated"));}
  }
 }catch(_){/* Preserve the previous verified receipt until it expires. */}
 finally{publishedNFLBusy=false}
}
let publishedNBABusy=false,publishedNBAAt=0;
async function refreshPublishedNBAScore(){
 const now=Date.now();
 if(publishedNBABusy||document.hidden||state.league!=="NBA"||window.DamesPicksLive?.etDate?.(now).hour>=3||
    now-publishedNBAAt<60000)return;
 publishedNBABusy=true;publishedNBAAt=now;
 try{
  const receipt=await get("live_player_tracking.json","json",5000),at=validDate(receipt?.captured_at);
  if(receipt?.status==="OBSERVED_ESPN_LIVE_BOX_SCORES_SERVER_FALLBACK"&&Array.isArray(receipt.games)&&
     at>Date.now()-1200000&&at<=Date.now()+120000&&!(at<validDate(state.nbaPublishedLive?.captured_at))){
   state.nbaPublishedLive=receipt;
   if(state.league==="NBA"){renderGames();document.dispatchEvent(new Event("ds5:data-updated"));}
  }
 }catch(_){/* Original captured timestamp remains unchanged. */}
 finally{publishedNBABusy=false}
}
let directBusy=false;
async function refreshDirectScores(){
 refreshPublishedNFLScore();refreshPublishedNBAScore();
 if(directBusy||window.DAMES_DISABLE_DIRECT_SCORES===true||document.hidden)return;
 const live=window.DamesPicksLive;if(!live)return;
 directBusy=true;
 try{
  if(state.league==="NBA"){
   const observed=await live.fetchNBA({timeoutMs:7000});
   const merged=live.mergeScores(state.scores,observed?.board||null);
   if(observed){state.nbaMoneylines=observed.pregameMoneylines||[];if(observed.feed)state.nbaLiveDirect=observed.feed;}
   if(merged?.is_live_score_source===true)state.scores=merged;
   if(state.league==="NBA"){renderGames();refreshLabComparison();if(merged?.is_live_score_source===true)document.dispatchEvent(new Event("ds5:data-updated"));}
  }else if(state.league==="NFL"&&state.nflSchedule){
   const observed=await live.fetchNFL(state.nflSchedule,{timeoutMs:7000});
   if(observed?.status==="ok"&&Array.isArray(observed.games)){
    state.nflLive=live.mergeNFL(state.nflLive,observed);
    state.nflScoreboard=live.mergeNFL(state.nflScoreboard,{...observed,games:observed.scoreboard||[]});
   }
   if(state.league==="NFL"){renderGames();if(observed?.status==="ok")document.dispatchEvent(new Event("ds5:data-updated"))}
  }
 }catch(_){/* Preserve last genuinely verified observation; never invent scores. */}
 finally{directBusy=false}
}
setInterval(()=>{if(!document.hidden)refreshDirectScores()},30000);
document.addEventListener("visibilitychange",()=>{if(!document.hidden)refreshDirectScores()});
async function loadNBA(){
 resetPreview();setupPlayerDetail();wire();changeNotice("Loading verified NBA schedule and published completed-game statistics…");
 const [form,schedule,scores]=await Promise.allSettled([get("current_form.json"),get("nba_schedule.json"),get("nba_scoreboard_independent.json")]);
 if(form.status==="fulfilled"&&Array.isArray(form.value?.players))state.form=form.value;
 if(schedule.status==="fulfilled"&&Array.isArray(schedule.value?.games))state.schedule=schedule.value;
 if(scores.status==="fulfilled")state.scores=scores.value;
 state.selected=null;
 state.load=state.form?"partial":"failed";
 render();
 refreshDirectScores();
 changeNotice(state.form?"NBA player logs linked; fetching frozen forecasts and standard lines…":"NBA player feed unavailable; no example statistics shown");
 const [ledger,archive,confidence]=await Promise.allSettled([get("lagged_matchup_all_market_ledger.json","json",24000),get("prizepicks_pregame_line_archive.json","json",20000),get("nba_confidence_calibration.json")]);
 const m=window.DamesPicksModel;let picks=[];
 if(ledger.status==="fulfilled")try{state.nbaGrading=window.DS5PublishedResults?.nbaSummary(ledger.value)||null;}catch(_){state.nbaGrading=null;}
 if(ledger.status==="fulfilled"&&state.form&&m?.nba)picks=m.nba(ledger.value,state.form);
 if(archive.status==="fulfilled"&&m?.includeArchivedStandard)picks=m.includeArchivedStandard(picks,archive.value);
 if(confidence.status==="fulfilled"&&m?.attachNBAConfidence)picks=m.attachNBAConfidence(picks,confidence.value);
 if(window.DamesPicksLineHistory&&state.form)picks=window.DamesPicksLineHistory.attachGameLogs(picks,state.form);
 state.picks=Array.isArray(picks)?picks:[];
 state.load=state.form?"complete":"failed";
 render();
 state.nbaReadyNotice="NBA connected · "+(state.form?.players.length||0)+" logged players · "+state.picks.length+" validated standard-line records · "+(ledger.status==="fulfilled"?"model ledger read":"model ledger unavailable")+" · "+(archive.status==="fulfilled"?"standard archive read":"standard archive unavailable")+". Player photos are disabled until image rights are cleared.";
 if(state.league==="NBA")changeNotice(state.nbaReadyNotice);
}
/* Read-only, source-grounded adapter for the DS5 summary cards. The underlying model and ledgers are not modified. */
window.DS5DashboardSource=()=>({
 league:state.league,status:state.league==="NFL"?(state.nflReady?"complete":state.nflLoading?"loading":"failed"):state.load,
 nbaGrading:state.nbaGrading||null,
 nflFrozenCapture:state.nflFrozenCapture||null,nflFrozenStatus:state.nflFrozenStatus||"unavailable",
 nflGrading:state.nflGrading||null,nflGradingStatus:state.nflGradingStatus||"unavailable",
 picks:state.league==="NBA"?state.picks:state.nflPicks,
 games:gameRows(),selectedPick:chosenPick(),matchEvent:matchesEvent,selectPlayer:choose,
 liveGame:(request,fallback,now)=>{
  const m=window.DamesPicksModel,live=window.DamesPicksLive;
  if(!m||!live||request?.league!==state.league)return null;
  const nba=state.league==="NBA"?m.preferredNBALiveFeed(state.nbaLiveDirect,fallback,now):null;
  const nfl=state.league==="NFL"?live.mergeNFL(fallback,state.nflLive,now):null;
  const scores=nbaScoresForLive(now);
  const games=m.gameCatalog(nba,nfl,nbaScheduleForLive(now,scores),state.nflSchedule,now,scores);
  return m.matchLiveFixture(games,request);
 },
 setPlayerSearchQuery:value=>playerSearch?.setQuery(value),
 playerLookup:state.playerLookup||null,
 formPlayers:state.league==="NBA"?state.form?.players||[]:[],
 selectedPlayer:(state.league==="NBA"?state.selected:state.nflSelected)?.player||null
});
loadNBA().catch(e=>{document.body.classList.add("is-connected");changeNotice("Connected view failed safely: "+(e?.message||"unknown error")+". No example numbers displayed.")});
})();
