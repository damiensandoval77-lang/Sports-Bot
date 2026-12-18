/* DS5 first-concept dashboard — DOM presentation only.
   Reuses existing connected NBA/NFL data and original unified app workspaces.
   Never manufactures game scores, props, probabilities, actuals, or grade counts. */
(() => {
 "use strict";
 function createModelArchiveLoader({fetcher,now=()=>Date.now(),url,onChange=()=>{},retryMs=60000,timeoutMs=30000}){
  // Cache successful immutable evidence; only failed requests may be retried.
  // Clearing the in-flight promise cannot create a render/finally retry loop.
  let pending=null,data=null,status="idle",attempts=0,lastAttempt=null,nextRetry=null,error=null;
  function diagnostics(){return {status,attempts,last_attempt_at:lastAttempt,next_retry_at:nextRetry,error};}
  function load(force=false){
   if(pending)return pending;
   if(status==="ready")return Promise.resolve(data);
   if(!force&&nextRetry!==null&&now()<nextRetry)return Promise.resolve(null);
   status="loading";error=null;lastAttempt=now();attempts++;
   pending=Promise.resolve().then(()=>fetcher(url,{signal:AbortSignal.timeout(timeoutMs)}))
    .then(response=>{if(!response?.ok)throw Error("archive_http_"+(response?.status||"unavailable"));return response.json();})
    .then(archive=>{
     if(archive?.status!=="IMMUTABLE_OBSERVED_PRETIP_NOLINE_AI_ARCHIVE"||!Array.isArray(archive.predictions))throw Error("invalid_archive");
     data=archive;status="ready";nextRetry=null;return data;
    })
    .catch(problem=>{data=null;status="unavailable";nextRetry=now()+retryMs;
     error=/^(?:archive_http_|invalid_archive)/.test(problem?.message||"")?problem.message:
      ["AbortError","TimeoutError"].includes(problem?.name)?"archive_timeout":"archive_fetch_failed";return null;})
    .finally(()=>{pending=null;onChange(diagnostics(),data);});
   return pending;
  }
  return {load,recheck:()=>load(true),snapshot:()=>data,diagnostics};
 }
 if(typeof module==="object"&&module.exports)module.exports={createModelArchiveLoader};
 if(typeof document==="undefined")return;
 const $ = s => document.querySelector(s);
 const el = (tag,cls,txt) => {const x=document.createElement(tag);if(cls)x.className=cls;if(txt!==undefined)x.textContent=txt;return x};
 const num = v => v===null||v===undefined||v===""||!Number.isFinite(Number(v))?null:Number(v);
 const fmt = v => num(v)===null?"—":Number(v).toFixed(1);
 const stamp = v => {const n=Date.parse(v);return Number.isFinite(n)?n:NaN};
 const etDate=v=>{const t=typeof v==="number"?v:stamp(v);return Number.isFinite(t)?new Intl.DateTimeFormat("en-CA",{timeZone:"America/New_York",year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date(t)):null};
 const today = ()=>etDate(Date.now());
 const wrap=$("main.wrap"),slate=$("#sports"),hero=$("#intelligence"),gridtop=$(".gridtop"),gridmid=$(".gridmiddle"),gridbottom=$(".gridbottom"),tabs=$(".tabs");
 const recent=gridtop?.querySelector('[aria-label="Recent game performance"]');
 const distribution=gridtop?.querySelector('[aria-label="Projection distribution"]');
 const matchup=$("#matchup");
 if(!wrap||!slate||!hero||!gridtop||!gridmid||!gridbottom||!tabs||!recent||!distribution||!matchup)return;

 const board = el("div","ds5-dashboard");
 const sidebar=el("aside","ds5-sidebar");sidebar.setAttribute("aria-label","DS5 site navigation");
 const logo=el("div","ds5-side-logo");
 logo.innerHTML='<strong>DS<em>5</em></strong><small>SPORTS MEDIA</small>';
 const nav=el("nav","ds5-side-nav");nav.setAttribute("aria-label","Sections");
 const items=[
  ["▥","Dame's Picks","home"],["♙","Player Intelligence","research:player"],["⚗","Prediction Lab","research:lab"],
  ["▦","Sports Center","#sports"],["◉","NBA","league:NBA"],["◉","NFL","league:NFL"],
  ["◉","Live Tracker","tracker"],["✓","Grading & Results","saved"],["▤","Research Hub","#ds5-research"],["☆","Saved Picks","saved"]
 ];
 for(const [ico,label,dest] of items){
  const b=el("button",dest==="home"?"active":dest.startsWith("league:")?"ds5-subnav":"");
  b.dataset.ds5Destination=dest;
  if(dest==="home")b.setAttribute("aria-current","location");
  if(dest.startsWith("research:"))b.setAttribute("aria-controls","ds5-research-landing");
  b.type="button";b.innerHTML='<span class="ico" aria-hidden="true"></span><span class="ds5-nav-label"></span>';
  b.querySelector(".ico").textContent=ico;b.querySelector(".ds5-nav-label").textContent=label;
  b.addEventListener("click",()=>{
   nav.querySelectorAll("button").forEach(x=>x.classList.remove("active"));b.classList.add("active");
   if(dest==="home"||dest.startsWith("research:")){
    navigateSlate(dest);
   } else if(dest.startsWith("#")) {
    if(document.body.classList.contains("unified-tool-mode"))window.DamesUnifiedUI?.open("player");
    window.requestAnimationFrame(()=>document.querySelector(dest)?.scrollIntoView({behavior:"smooth",block:"start"}));
   } else if(dest.startsWith("league:")){
    const sport=dest.split(":")[1];
    if(document.body.classList.contains("unified-tool-mode"))window.DamesUnifiedUI?.open("player");
    const x=[...document.querySelectorAll(".sport-nav button")].find(btn=>btn.textContent.trim()===sport);
    if(x)x.click();
   } else window.DamesUnifiedUI?.open(dest,b);
  });
  nav.append(b);
 }
 sidebar.append(logo,nav,el("p","ds5-side-footer","DS5 Sports Media · NBA / NFL intelligence and verified-data research"));
 const main=el("div","ds5-main");
 const title=el("header","ds5-titlebar");
 title.innerHTML='<div><h1>TODAY’S <span>SLATE</span></h1><p>Verified lines, form and matchup context.</p></div><div class="ds5-dames-stamp">DAME\'S PICKS</div>';
 const feature=el("div","ds5-feature-grid");
 const left=el("div","ds5-player-feature"),right=el("div","ds5-matchup-feature");
 const next=hero.querySelector(".hero-tile:not(.focus)");
 recent.classList.add("ds5-recent");
 left.append(hero,recent);
 const rows=el("div","ds5-matchup-rows");rows.append(matchup,distribution);
 const take=el("section","ds5-take");take.setAttribute("aria-label","Dame's Take");
 take.innerHTML='<b>Dame\'s Take</b><p id="ds5-take-text">Waiting for a verified player projection.</p>';
 right.append(next,rows,take);
 feature.append(left,right);

 const lower=el("div","ds5-lower-grid");
 function createPanel(panelTitle,target,html){
  const sec=el("section","ds5-summary");
  const head=el("div","ds5-summary-head");
  head.append(el("h2","",panelTitle));
  const btn=el("button","","Open full view");btn.type="button";btn.setAttribute("aria-label","Open "+panelTitle);
  const body=el("div","ds5-inline-panel-body");
  body.id="ds5-panel-"+panelTitle.toLowerCase().replace(/[^a-z0-9]+/g,"-").replace(/-+$/,"");
  btn.setAttribute("aria-controls",body.id);btn.setAttribute("aria-expanded","false");
  const tools=el("button","ds5-inline-tools",target==="board"?"Advanced prop tools":target==="tracker"?"Advanced tracker tools":"Advanced grading and saved tools");
  tools.type="button";tools.hidden=true;tools.addEventListener("click",()=>window.DamesUnifiedUI?.open(target,tools));
  btn.addEventListener("click",()=>{
   const expanded=sec.classList.toggle("ds5-inline-expanded");
   btn.setAttribute("aria-expanded",String(expanded));
   btn.setAttribute("aria-label",(expanded?"Collapse ":"Open ")+panelTitle);
   btn.textContent=expanded?"Show less":"Open full view";
   tools.hidden=!expanded;
   if(sec===grade)toggleInlineGrades(expanded,body);
   refresh();
  });
  head.append(btn);body.innerHTML=html;sec.append(head,body,tools);return sec;
 }
 const props=createPanel("Today's Player Props","board",'<table><thead><tr><th>Player</th><th>Market</th><th>Std. line</th><th>Proj.</th><th>Hit est.</th><th>Lean</th></tr></thead><tbody id="ds5-props-rows"><tr><td colspan="6" class="ds5-empty">Loading verified standard-line data…</td></tr></tbody></table>');
 const propsNote=el("p","ds5-subtitle");propsNote.id="ds5-frozen-props-note";propsNote.hidden=true;
 const propsCtl=el("div","ds5-frozen-controls");propsCtl.hidden=true;
 const gameSelect=el("select");gameSelect.setAttribute("aria-label","Filter NFL props by game");
 const playerFilter=el("input");playerFilter.type="search";playerFilter.placeholder="Find a player or market";playerFilter.setAttribute("aria-label","Filter NFL props by player or market");
 const showMore=el("button","","Show more");showMore.type="button";showMore.hidden=true;
 propsCtl.append(gameSelect,playerFilter,showMore);
 props.querySelector("table").before(propsNote,propsCtl);
 let boardLimit=8,previousLeague=null;
 function propFilterChange(){boardLimit=8;const s=source();if(s)renderPicks(s,cleanedPicks(s));}
 gameSelect.addEventListener("change",propFilterChange);playerFilter.addEventListener("input",propFilterChange);
 showMore.addEventListener("click",()=>{boardLimit+=12;const s=source();if(s)renderPicks(s,cleanedPicks(s));});
 const live=createPanel("Live Tracker","tracker",'<div id="ds5-live-info" class="ds5-empty">Waiting for independently verified game and player totals…</div>');
 const grade=createPanel("Grading (Last 30 Days)","saved",'<div class="ds5-grade-meter"><div class="ds5-grade-ring"><strong id="ds5-grade-rate">—</strong><small>HIT RATE</small></div><div class="ds5-grade-stats"><div><b id="ds5-grade-total">—</b> graded</div><div><b id="ds5-grade-hits">—</b> hits</div><div><b id="ds5-grade-misses">—</b> misses</div></div></div><div class="ds5-subtitle" id="ds5-grade-note">Verified settled predictions only. Incomplete results are excluded.</div>');
 lower.append(props,live,grade);
 let gradeOrigin=null,gradePanel=null,gradeWasOpen=false;
 function toggleInlineGrades(expanded,body){
  if(expanded){
   const panel=$("#ds5-official-results");
   if(!panel)return;
   gradeOrigin=document.createComment("Return Grading & Results here");
   panel.before(gradeOrigin);gradePanel=panel;
   const details=panel.querySelector("details");gradeWasOpen=details?.open===true;
   panel.classList.add("ds5-inline-embedded-results");body.append(panel);
   if(details)details.open=true;
  }else if(gradePanel&&gradeOrigin){
   const details=gradePanel.querySelector("details");if(details)details.open=gradeWasOpen;
   gradePanel.classList.remove("ds5-inline-embedded-results");
   gradeOrigin.replaceWith(gradePanel);gradeOrigin=null;gradePanel=null;
  }
 }
 const researchTitle=el("h2","ds5-research-title","Detailed matchup research");
 researchTitle.id="ds5-research";
 const footer=el("footer","ds5-footer");
 footer.innerHTML='<span><strong>DS<em>5</em></strong> SPORTS MEDIA &nbsp; | &nbsp; DAME\'S PICKS ANALYTICS</span><span>NBA &nbsp; · &nbsp; NFL &nbsp; · &nbsp; PROJECTIONS &nbsp; · &nbsp; VERIFIED GRADES</span>';
 wrap.insertBefore(board,tabs);
 board.append(sidebar,main);
 const foot=$(".footnote");
 const top=createPanel("Today’s Top 5","board",'<div id="ds5-top-cards" class="ds5-top-cards" aria-live="polite"></div><div id="ds5-pass-summary" class="ds5-model-only"></div><div id="ds5-model-only" class="ds5-model-only"></div>');
 top.classList.add("ds5-slate-top");top.id="ds5-top-five";
 let onePerPlayer=false;
 const topMode=el("button","ds5-top-mode","One pick per player");
 topMode.type="button";topMode.setAttribute("aria-pressed","false");topMode.setAttribute("aria-controls","ds5-top-cards");
 top.querySelector(".ds5-summary-head").append(topMode);
 topMode.addEventListener("click",()=>{
  onePerPlayer=!onePerPlayer;topMode.setAttribute("aria-pressed",String(onePerPlayer));
  const s=source();if(s)renderPicks(s,cleanedPicks(s));
 });
 const landing=el("section","ds5-research-landing");
 landing.id="ds5-research-landing";landing.hidden=true;
 landing.setAttribute("aria-labelledby","ds5-research-heading");
 const landingTitle=el("h2","","Player Intelligence");
 landingTitle.id="ds5-research-heading";landingTitle.tabIndex=-1;
 const landingCopy=el("p");
 const landingStatus=el("p");landingStatus.setAttribute("role","status");landingStatus.hidden=true;
 const finder=$(".connected-tools .mobile-search");
 const finderInput=finder?.querySelector("input"),finderButton=finder?.querySelector("button");
 landing.append(landingTitle,landingCopy);
 if(finder)landing.append(finder);
 landing.append(landingStatus);
 let researchMode=null;
 function navigateSlate(dest){
  if(window.DamesUnifiedUI?.current()!=="player")window.DamesUnifiedUI?.open("player");
  researchMode=dest==="home"?null:dest.split(":")[1];
  landing.hidden=researchMode===null;
  landingStatus.hidden=true;
  nav.querySelectorAll("button").forEach(btn=>{
   const current=btn.dataset.ds5Destination===dest;
   btn.classList.toggle("active",current);
   if(current)btn.setAttribute("aria-current","location");else btn.removeAttribute("aria-current");
  });
  if(researchMode){
   const lab=researchMode==="lab";
   landingTitle.textContent=lab?"Prediction Lab":"Player Intelligence";
   landingCopy.textContent=lab?"Find a player to compare a projection with any verified line.":"Find a player to see recent games and matchup context.";
   requestAnimationFrame(()=>{landingTitle.focus({preventScroll:true});landing.scrollIntoView({block:"start"});});
  }else{
   requestAnimationFrame(()=>window.scrollTo({top:0,behavior:"instant"}));
  }
 }
 function afterPlayerLookup(){
  const input=finderInput?.value.trim();
  if(!researchMode||!input)return;
  const normalize=t=>t.normalize("NFKD").toLowerCase().replace(/[^a-z0-9]/g,"");
  const match=normalize(hero.querySelector("h1")?.textContent||"")===normalize(input);
  landingStatus.hidden=match;
  if(!match){landingStatus.textContent="Player not found in this sport’s available data. Choose a full name from the suggestions.";return;}
  if(researchMode==="lab")requestAnimationFrame(()=>$("#lab")?.scrollIntoView({block:"start"}));
 }
 finderButton?.addEventListener("click",afterPlayerLookup);
 finderInput?.addEventListener("keydown",event=>{if(event.key==="Enter")afterPlayerLookup();});
 finderInput?.addEventListener("input",()=>{landingStatus.hidden=true;});
 for(const [target,dest] of [["top","home"],["intelligence","research:player"],["lab","research:lab"]]){
  const control=$(".topbar .nav button[data-scroll='"+target+"']");
  control?.addEventListener("click",()=>navigateSlate(dest));
 }
 const navStyle=el("style");navStyle.textContent=`
  .ds5-research-landing{margin:0 0 12px;padding:16px;border:1px solid #654581;border-radius:14px;background:#21162e;scroll-margin-top:88px}
  .ds5-research-landing[hidden]{display:none!important}
  .ds5-research-landing h2{margin:0 0 6px;color:#fff;font-size:1.3rem}
  .ds5-research-landing p{margin:0 0 9px;color:#e0cbea;font-size:.88rem}
  .ds5-research-landing .mobile-search{display:flex;gap:8px;max-width:540px}
  .ds5-research-landing .mobile-search input{width:100%;min-width:0;min-height:44px}
  .ds5-research-landing .mobile-search button{min-height:44px}
  #lab,#intelligence{scroll-margin-top:84px}
 `;document.head.append(navStyle);
 main.append(title,landing,top,feature,lower,tabs,researchTitle,gridtop,gridmid,gridbottom);
 if(foot)main.append(foot);
 main.append(footer);

 /* Move existing NBA/NFL selector into the first concept's top-right header. */
 const sport=$(".connected-tools .sport-nav"),search=$(".topbar .searchbox");
 if(sport&&search)search.before(sport);
 /* Keep the title corresponding to the actual parent brand. */
 const topNav=$(".topbar .nav button[data-scroll='top']");
 if(topNav){topNav.lastChild.textContent="Overview"}
 document.body.classList.add("ds5-first-concept");

 function source(){try{return window.DS5DashboardSource?.()||null}catch(_){return null}}
 function setBodyText(selector,txt){const x=$(selector);if(x)x.textContent=txt}
 function cleanedPicks(s){
  const records=s?.picks;
  if(!Array.isArray(records))return [];
  return records.filter(p=>{
   if(!p||!["NBA","NFL"].includes(p.sport||s.league))return false;
   if(!Number.isFinite(stamp(p.start))||!Number.isFinite(stamp(p.captured))||stamp(p.captured)>stamp(p.start))return false;
   const mode=String(p.marketTier||p.lineVariant||p.lineType||p.variant||"").toLowerCase();
   if(/demon|goblin|alternate|alt[ _-]?line/.test(mode))return false;
   return num(p.line)!==null;
  });
 }
 function setCells(row,values){
  for(const [t,className,sub] of values){
   const td=el("td",className||"");td.textContent=String(t??"—");
   if(sub){const small=el("em","",sub);td.append(small)}
   row.append(td);
  }
 }
 function reviewSlate(s,rows,now=Date.now(),estimate=p=>window.DamesPicksModel?.hitEstimate?.(p),decide=window.DamesPickPolicy?.decision,distinctPlayers=false){
  const games=(s?.games||[]).filter(g=>g.state==="scheduled"&&stamp(g.start)>now&&etDate(g.start)===etDate(now));
  const latest=new Map(), ambiguous=new Set();
  for(const p of rows){
   if(p.sport!==s.league||p.source!=="PrizePicks"||p.marketTier!=="standard"||p.quoteOnly||
     !p.playerId||num(p.projection)===null||!["MORE","LESS"].includes(p.direction))continue;
   const seen=stamp(p.quoteObservedAt),captured=stamp(p.captured);
   if(!(seen<=captured&&captured<=now&&now-seen<=90*60000))continue;
   const targets=games.filter(g=>s.matchEvent?.(p,g));if(targets.length!==1)continue;
   const game=targets[0],key=[game.id,p.playerId,p.stat].join("|"),old=latest.get(key);
   if(!old||seen>old.seen||(seen===old.seen&&captured>old.captured)){
    latest.set(key,{p,game,seen,captured});ambiguous.delete(key);
   }else if(seen===old.seen&&captured===old.captured&&(num(p.line)!==num(old.p.line)||p.direction!==old.p.direction))ambiguous.add(key);
  }
  const reviewed=[...latest.entries()].filter(([key])=>!ambiguous.has(key)).map(([,row])=>{
   const out=row.p.sport==="NBA"&&globalThis.DS5OfficialAvailability?.out(row.p,row.game,now);
   if(out)return {...row,hit:null,decision:{status:"pass",code:"official-out",reason:"The official NBA report lists this player Out."}};
   const hit=estimate(row.p);
   return {...row,hit,decision:decide?.(row.p,{now,hit})};
  });
  const passes=reviewed.filter(x=>x.decision?.status==="pass");
  const qualified=reviewed.filter(({decision,hit})=>decision?.status==="lean"&&hit?.opponentAwareVerified===true&&
     hit.calibrated===true&&Number.isFinite(hit.rate)&&hit.rate>=0&&hit.rate<=1);
  const ranked=qualified.sort((a,b)=>b.hit.rate-a.hit.rate||a.p.player.localeCompare(b.p.player)||a.p.stat.localeCompare(b.p.stat));
  const list=ranked.slice(0,5),players=new Set();
  const topList=distinctPlayers?ranked.filter(({p})=>{
   const id=String(p.playerId).trim();
   if(!id||players.has(id))return false;
   players.add(id);return true;
  }).slice(0,5):list;
  return {list,topList,passes,reviewed:reviewed.length,qualified:qualified.length,unverified:reviewed.length-passes.length-qualified.length};
 }
 function quoteEvidence(p){
  const t=stamp(p.quoteObservedAt);
  if(!Number.isFinite(t)||!p.source)return "";
  return p.source+" standard line · observed "+new Intl.DateTimeFormat("en-US",{
    timeZone:"America/New_York",hour:"numeric",minute:"2-digit",timeZoneName:"short"
  }).format(new Date(t));
 }
 function matchupTime(game){
   return new Intl.DateTimeFormat("en-US",{timeZone:"America/New_York",hour:"numeric",minute:"2-digit"}).format(new Date(stamp(game.start)))+" ET";
 }
 function nflProjectionLean(p){
  if(window.DS5ModelCards)return window.DS5ModelCards.nfl(p);
  const line=num(p?.line),projection=num(p?.projection);
  if(line===null||projection===null)return {text:"No projection",color:"neutral",estimate:null};
  const gap=projection-line;
  if(Math.abs(gap)<=.25+1e-9)return {text:"Pass",color:"neutral",estimate:null};
  const more=gap>0, h=window.DamesPicksModel?.hitEstimate?.(p);
  // A probability for the saved model's opposite direction is not this lean's estimate.
  const allowed=p.direction===(more?"MORE":"LESS")&&h?.calibrated===true&&Number.isFinite(h.rate)&&h.rate>=0&&h.rate<=1;
  return {text:more?"Over":"Under",color:more?"over":"under",estimate:allowed?h.rate:null};
 }
 function playerMarketTile({market,line,projection,signal,estimate=null,unknown="Not calibrated",estimateLabel="Hit estimate",estimateNote=""}){
  const tile=el("section","ds5-stat-box ds5-nfl-market-tile");
  const heading=el("header","ds5-nfl-market-heading");
  // Direction is a display label, not certification or a replacement for Pass.
  const gap=num(projection)===null||num(line)===null?null:num(projection)-num(line);
  const research=signal.text==="Research only"&&gap!==null&&Math.abs(gap)>.25+1e-9;
  const direction=research?(gap>0?"over":"under"):signal.color;
  const label=direction==="over"||direction==="under"?
   direction.toUpperCase()+(research?" · Research":""):signal.text;
  const badge=el("span","ds5-nfl-lean ds5-nfl-lean-"+direction,label);
  badge.setAttribute("aria-label",signal.text==="No line"?"Verified line unavailable":signal.text==="Quote only"?"Source-verified quote, no prediction":"Projection lean: "+label);
  heading.append(el("h5","",market),badge);
  const values=el("dl","ds5-nfl-market-values");
  for(const [caption,value] of [["Line",num(line)===null?"—":String(line)],["Projection",fmt(projection)]]){
   const cell=el("div","");cell.append(el("dt","",caption),el("dd","",value));values.append(cell);
  }
  const confidence=el("div","ds5-nfl-hit-estimate");
  confidence.append(el("span","",estimateLabel),el("strong","",Number.isFinite(estimate)?Math.round(estimate*100)+"%":signal.text==="Pass"?"No lean":unknown));
  if(estimateNote)confidence.title=estimateNote;
  tile.append(heading,values,confidence);return tile;
 }
 function playerMarketCard({player,context,markets,className=""}){
  const card=el("article","ds5-projection-player "+className);
  const head=el("header","ds5-projection-player-head");
  head.append(el("h4","",player),el("span","",context));
  const tiles=el("div","ds5-nfl-market-grid");
  for(const market of markets)tiles.append(playerMarketTile(market));
  card.append(head,tiles);
  return card;
 }
 window.DS5PlayerMarketCard=playerMarketCard;
 function renderFrozenNFL(s,host,games){
  propsNote.hidden=false;propsCtl.hidden=!games?.rows.length;showMore.hidden=true;
  if(!games?.rows.length){
   propsNote.textContent=s.status==="loading"?"Loading the saved NFL board…":s.status==="failed"?"The saved NFL board could not load. Try rechecking published lines.":"No saved standard NFL lines for today’s games.";
   return false;
  }
  const labels=new Map(games.rows.map(({game,archived})=>[String(game.id),game.away_code+" @ "+game.home_code+" · "+matchupTime(game)+(archived?" · Archived":"")]));
  const old=gameSelect.value;
  const choices=[["","All games"],...labels];
  const optionSignature=JSON.stringify(choices);
  if(gameSelect.dataset.options!==optionSignature){
   gameSelect.replaceChildren(...choices.map(([id,label])=>{const o=el("option","",label);o.value=id;return o;}));
   gameSelect.value=labels.has(old)?old:"";gameSelect.dataset.options=optionSignature;
  }
  const query=playerFilter.value.trim().toLowerCase(), gameId=gameSelect.value;
  const subset=games.rows.filter(({p,game})=>(!gameId||String(game.id)===gameId)&&(!query||(p.player+" "+p.stat+" "+p.team).toLowerCase().includes(query)));
  const players=new Map();
  for(const row of subset){
   const id=JSON.stringify([row.game.id,row.p.playerId]);
   if(!players.has(id))players.set(id,{p:row.p,game:row.game,archived:row.archived,received:row.received,lines:[]});
   players.get(id).lines.push(row.p);
  }
  const expanded=props.classList.contains("ds5-inline-expanded");
  const limit=expanded?players.size:boardLimit;
  const visible=[...players.values()].slice(0,limit);
  const visibleLineCount=visible.reduce((total,player)=>total+player.lines.length,0);
  propsNote.textContent=games.rows.length+" saved PrizePicks standard lines across "+games.covered+" of "+games.total+
   " games today · "+(games.rows.length-games.archivedCount)+" upcoming · "+games.archivedCount+
   " archived. Saved before kickoff; not live odds or calibrated picks."+
   (visibleLineCount<subset.length?" Showing "+visibleLineCount+" of "+subset.length+".":"");
  let lastGame=null;
  function appendRow(content,cls){
   const tr=el("tr",cls),td=el("td");td.colSpan=6;td.append(content);tr.append(td);host.append(tr);
  }
  for(const {p,game,received,archived,lines} of visible){
   if(lastGame!==game.id){
    lastGame=game.id;
    const group=el("div","ds5-projection-game-head");
    const state=el("span","ds5-projection-game-status",archived?"Archived pregame":"Saved pregame");
    state.title="Saved "+matchupTime({start:new Date(received).toISOString()});
    group.append(el("h3","",game.away_code+" @ "+game.home_code),state);
    appendRow(group,"ds5-nfl-game-row");
   }
   const player=playerMarketCard({player:p.player,context:p.team,className:"ds5-nfl-player",
    markets:lines.map(market=>{
     const signal=nflProjectionLean(market);
     return {market:market.stat,line:market.line,projection:market.projection,signal,estimate:signal.estimate,
      estimateLabel:signal.estimateLabel,estimateNote:signal.estimateNote};
    })});
   appendRow(player,"ds5-nfl-player-row");
  }
  if(!visible.length)appendRow(el("p","ds5-empty","No saved lines match these filters."),"ds5-nfl-game-row");
  showMore.hidden=players.size<=limit;
  return true;
 }
 function renderPicks(s,rows){
  const host=$("#ds5-props-rows"),cards=$("#ds5-top-cards");if(!host||!cards)return;
  host.replaceChildren();cards.replaceChildren();
  if(previousLeague!==s.league){previousLeague=s.league;boardLimit=8;playerFilter.value="";gameSelect.value="";}
  const nflCards=s.league==="NFL", table=host.closest("table");
  table.classList.toggle("ds5-nfl-card-board",nflCards);
  if(nflCards)table.setAttribute("role","presentation");else table.removeAttribute("role");
  const frozen=s.league==="NFL"?window.DS5CurrentSlate?.frozenNFLBoard(s,Date.now(),{includeStarted:true}):null;
  const populated=s.league==="NFL"?renderFrozenNFL(s,host,frozen):false;
  // When the verified saved NFL board has data, lead with it instead of empty fresh-market panels.
  // Preserve the original grid position on NBA, loading and empty NFL states.
  if(populated){
   if(props.parentElement!==main)title.after(props);
  }else if(props.parentElement!==lower){
   lower.prepend(props);
  }
  if(s.league!=="NFL"){propsNote.hidden=true;propsCtl.hidden=true;}
  const priorPassOpen=$("#ds5-pass-summary details")?.open===true;
  const passPanel=$("#ds5-pass-summary");passPanel?.replaceChildren();
  const {list,topList,passes,reviewed,qualified,unverified}=reviewSlate(s,rows,undefined,undefined,undefined,onePerPlayer);
  if(passPanel){
   if(reviewed||qualified||passes.length)passPanel.append(el("p","ds5-subtitle",reviewed+" lines reviewed · "+qualified+" qualified · "+passes.length+" passed"+
     (unverified?" · "+unverified+" without a qualifying estimate":"")));
   if(passes.length){
    const details=el("details","");details.open=priorPassOpen;
    details.append(el("summary","","Why the bot passed ("+passes.length+")"));
    const ul=el("ul","");
    ul.className="ds5-pass-summary-evidence";
    for(const {p,game,decision} of passes.slice(0,12)){
     const line=el("li","",p.player+" · "+p.stat+" · Line "+fmt(p.line)+" / projection "+fmt(p.projection)+" · "+decision.reason);
     const logs=(p.logs||[]).filter(x=>num(x?.actual)!==null&&Number.isFinite(stamp(x.date))&&stamp(x.date)<stamp(game.start))
        .sort((a,b)=>stamp(b.date)-stamp(a.date)).slice(0,5).map(x=>fmt(x.actual));
     line.append(el("small","ds5-line-evidence",game.away_code+" @ "+game.home_code+" · "+matchupTime(game)+
       " · "+quoteEvidence(p)+(logs.length?" · Last "+logs.length+": "+logs.join(", "):" · Verified recent results unavailable")));
     ul.append(line);
    }
    details.append(ul);if(passes.length>12)details.append(el("small","","Showing the first 12 passes."));
    passPanel.append(details);
   }
  }
  if(!list.length){
   const msg=s.status==="loading"?"Loading the current slate…":passes.length?"No picks qualified. Passed forecasts are listed below.":"No verified picks yet. A fresh standard line and calibrated hit estimate are required.";
   const tr=el("tr"),td=el("td","ds5-empty",msg);td.colSpan=6;tr.append(td);if(!populated&&s.league!=="NFL")host.append(tr);
   cards.append(el("p","ds5-empty",msg));return;
  }
  for(const {p,game,hit} of list){
   if(populated||s.league==="NFL")break;
   const tr=el("tr"),lean=p.direction==="MORE"?"More":"Less",pct=Math.round(hit.rate*100)+"%";
   const context=p.opponent+" · "+matchupTime(game);
   setCells(tr,[[p.player,"",context],[p.stat,""],[fmt(p.line),""],[fmt(p.projection),""],[pct,""],[lean,p.direction==="LESS"?"ds5-bad":"ds5-good"]]);host.append(tr);
  }
  if(!topList.length){cards.append(el("p","ds5-empty","No verified picks with a valid player ID for this view."));return;}
  for(const {p,game,hit} of topList){
   const over=p.direction==="MORE";
   const context=p.opponent+" · "+matchupTime(game);
   const card=el("article","ds5-top-card ds5-projection-player");
   const header=el("header","ds5-projection-player-head");
   header.append(el("h3","",p.player),el("span","",p.team||""));
   card.append(header,playerMarketTile({market:modelStatName[p.stat]||p.stat,line:p.line,projection:p.projection,
    signal:{text:over?"Over":"Under",color:over?"over":"under"},estimate:hit.calibrated===true?hit.rate:null}),
    el("small","","vs "+context),el("small","","Last 5 completed"));
   const logs=(Array.isArray(p.logs)?p.logs:[]).filter(x=>num(x?.actual)!==null&&Number.isFinite(stamp(x.date))&&stamp(x.date)<stamp(game.start))
     .sort((a,b)=>stamp(b.date)-stamp(a.date)).slice(0,5).reverse();
   const log=el("div","ds5-top-log");
   for(const x of logs){
    const value=num(x.actual),line=num(p.line),state=value===line?"Push":((p.direction==="MORE"?value>line:value<line)?"Cleared":"Did not clear");
    const chip=el("span",state==="Cleared"?"ds5-good":state==="Push"?"":"ds5-bad",fmt(value));
    chip.title=[x.date,x.opponent||x.label,state].filter(Boolean).join(" · ");chip.setAttribute("aria-label",chip.title+" · "+fmt(value));log.append(chip);
   }
   card.append(logs.length?log:el("small","","Verified game logs unavailable"));
   card.append(el("small","ds5-line-evidence",quoteEvidence(p)));
   const factors=p.matchupEstimate?.factors;
   const display=[["projected_minutes","Projected minutes"],["usage_opportunities","Usage / opportunities"],["opponent_position_defense","Opponent vs position"],["pace_possessions","Projected possessions"]]
     .filter(([k])=>num(factors?.[k]?.matchup)!==null).map(([k,name])=>name+": "+fmt(factors[k].matchup));
   card.append(el("small","",display.length?"Model inputs: "+display.slice(0,3).join(" · "):"Verified advanced matchup inputs unavailable"));
   const detail=el("button","","Player details");detail.type="button";detail.addEventListener("click",()=>window.DamesSimpleApp?
    window.DamesSimpleApp.selectPlayer(p.player,p.stat,p.playerId,p.team,game.id):s.selectPlayer?.(p.player,p.stat,p.playerId,p.team));card.append(detail);cards.append(card);
  }
 }
 let modelOnly,modelArchive,modelGameSignature="",modelStatSignature="",modelLimit=8,modelArchived=false;
 const modelLoader=createModelArchiveLoader({fetcher:(url,options)=>fetch(url,options),
  url:new URL("../ai_no_line_pregame_archive.json",location.href),
  onChange:(state,archive)=>{
   modelArchive=archive;modelOnly=null;
   if(state.status==="ready"){
    window.DS5ModelCards?.setRosterDepartures(archive);modelOnly=new Map();
    for(const p of [...archive.predictions,...(Array.isArray(archive.prediction_versions)?archive.prediction_versions:[])]){
     const day=p&&etDate(p.start);if(!day)continue;if(!modelOnly.has(day))modelOnly.set(day,[]);modelOnly.get(day).push(p);
    }
   }
   refresh();document.dispatchEvent(new Event("ds5:model-archive-updated"));
  }});
 window.DS5ModelOnlySnapshot=()=>modelArchive;
 window.DS5ModelArchiveStatus=()=>modelLoader.diagnostics();
 const modelHost=$("#ds5-model-only");
 const modelPanel=el("details","");
 modelPanel.open=true;
 modelPanel.append(el("summary","","NBA projections"),el("p","ds5-projection-hint","Model forecasts, not picks or hit estimates."));
 const modelModeRow=el("div","ds5-frozen-controls");
 const modelMode=el("button","","Show archived pregame projections");modelMode.type="button";
 modelMode.setAttribute("aria-pressed","false");modelMode.setAttribute("aria-controls","ds5-model-forecast-list");modelModeRow.append(modelMode);
 const modelControls=el("div","ds5-frozen-controls ds5-projection-controls");
 const modelGame=el("select");modelGame.setAttribute("aria-label","Filter NBA projections by game");
 const modelStat=el("select");modelStat.setAttribute("aria-label","Filter NBA projections by stat");
 const modelSearch=el("input");modelSearch.type="search";modelSearch.placeholder="Find a player";
 modelSearch.setAttribute("aria-label","Filter NBA projections by player");
 const modelMore=el("button","","Show more NBA projections");modelMore.type="button";
 const modelNote=el("p","","Loading published forecasts…");modelNote.setAttribute("role","status");
 const modelList=el("div","ds5-projection-games");modelList.id="ds5-model-forecast-list";
 modelControls.append(modelSearch,modelGame,modelStat);
 modelControls.hidden=true;
 modelMore.className="ds5-projection-more";modelMore.hidden=true;
 modelPanel.append(modelModeRow,modelControls,modelNote,modelList,modelMore);modelHost?.append(modelPanel);
 const modelStatName={PTS:"Points",REB:"Rebounds",AST:"Assists",PRA:"Points + rebounds + assists"};
 const modelStatOrder=["PTS","REB","AST","PRA"];
 function modelOptions(select,label,options){
  const last=select.value;
  const all=el("option","",label);all.value="";select.replaceChildren(all);
  for(const [id,name] of options){const x=el("option","",name);x.value=id;select.append(x);}
  if(options.some(([id])=>id===last))select.value=last;
 }
 for(const [control,event] of [[modelGame,"change"],[modelStat,"change"],[modelSearch,"input"]]){
  control.addEventListener(event,()=>{modelLimit=8;const s=source();if(s)renderModelOnly(s);});
 }
 modelMode.addEventListener("click",()=>{
  modelArchived=!modelArchived;modelMode.setAttribute("aria-pressed",String(modelArchived));
  modelLimit=8;modelGame.value="";modelStat.value="";modelSearch.value="";const s=source();if(s)renderModelOnly(s);
 });
 modelMore.addEventListener("click",()=>{modelLimit+=12;const s=source();if(s)renderModelOnly(s);});
 function renderModelOnly(s){
  if(!modelHost)return;
  modelHost.hidden=s.league!=="NBA";
  if(modelHost.hidden)return;
  modelLoader.load();
  modelList.replaceChildren();
  modelMore.hidden=true;
  if(modelLoader.diagnostics().status==="loading"){modelNote.textContent="Loading published forecasts…";return;}
  if(modelOnly==null){modelNote.textContent="The published NBA projection archive is unavailable. Recheck published lines to retry.";return;}
  if(!modelArchived&&window.DS5ModelCards?.rosterStatus()!=="ready"){
   modelNote.textContent=window.DS5ModelCards?.rosterStatus()==="loading"?"Checking published roster evidence…":"Published roster evidence is unavailable. Recheck published lines to retry.";return;
  }
  const now=Date.now(),day=etDate(now);
  const games=s.games.filter(g=>{
   const tip=stamp(g.start);
   if(!Number.isFinite(tip)||etDate(tip)!==day)return false;
   if(modelArchived)return g.state==="live"||g.state==="final"||g.state==="scheduled"&&tip<=now;
   return g.state==="scheduled"&&tip>now;
  });
  const group=new Map(),officialExclusions=new Set();
  for(const p of modelOnly.get(day)||[]){
   if(p.is_pregame_prediction!==true||p.line!==null||p.direction!==null||num(p.projection)===null||!p.player_id||typeof p.player!=="string"||!p.player.trim()||typeof p.stat!=="string"||!/^[A-Z][A-Z0-9_ +.-]{1,23}$/i.test(p.stat)||!(stamp(p.captured_at)<=now&&stamp(p.captured_at)<stamp(p.start)))continue;
   const matches=games.filter(g=>window.DS5CurrentSlate?.modelOnlyMatches(p,g));if(matches.length!==1)continue;
   if(!modelArchived&&window.DS5ModelCards?.departedBefore(p.player_id,p.team,p.start,window.DS5ModelCards.rosterReports(),now))continue;
   const [game]=matches;
   const key=[game.id,p.player_id,p.stat].join("|"),old=group.get(key);
   if(window.DS5OfficialAvailability?.out(p,game,Math.min(now,stamp(game.start)-1))){officialExclusions.add(key);continue;}
   if(!old||stamp(p.captured_at)>stamp(old.p.captured_at))group.set(key,{p,game});
  }
  for(const k of officialExclusions)group.delete(k);
  const rows=[...group.values()].sort((a,b)=>stamp(a.game.start)-stamp(b.game.start)||a.p.player.localeCompare(b.p.player)||a.p.stat.localeCompare(b.p.stat));
  const labels=new Map(rows.map(({game})=>[String(game.id),game.away_code+" @ "+game.home_code]));
  const signature=JSON.stringify([...labels]);
  if(modelGameSignature!==signature){modelOptions(modelGame,"All games",[...labels]);modelGameSignature=signature;}
  const stats=[...new Set(rows.map(({p})=>p.stat))].sort().map(stat=>[stat,modelStatName[stat]||stat]);
  const statSignature=JSON.stringify(stats);
  if(modelStatSignature!==statSignature){modelOptions(modelStat,"All stats",stats);modelStatSignature=statSignature;}
  modelControls.hidden=!rows.length;
  if(!rows.length){modelNote.textContent=modelArchived?"No saved pregame projections for today’s started games.":"No published model-only forecasts for today’s remaining games.";return;}
  const query=modelSearch.value.trim().toLowerCase();
  const filtered=rows.filter(({p,game})=>(!modelGame.value||String(game.id)===modelGame.value)&&
   (!modelStat.value||p.stat===modelStat.value)&&(!query||p.player.toLowerCase().includes(query)));
  const players=new Map();
  for(const row of filtered){
   const key=JSON.stringify([row.game.id,row.p.player_id]);
   if(!players.has(key))players.set(key,{game:row.game,p:row.p,stats:[]});
   players.get(key).stats.push(row.p);
  }
  const limit=top.classList.contains("ds5-inline-expanded")?players.size:modelLimit;
  const displayed=[...players.values()].slice(0,limit), sections=new Map();
  const rank=stat=>modelStatOrder.includes(stat)?modelStatOrder.indexOf(stat):modelStatOrder.length;
  for(const {p,game,stats:playerStats} of displayed){
   const key=String(game.id);
   if(!sections.has(key)){
    const section=el("section","ds5-projection-game");
    const title=el("h3","",labels.get(key));
    const status=el("span","ds5-projection-game-status",modelArchived?"SAVED BEFORE TIP":
      new Intl.DateTimeFormat("en-US",{timeZone:"America/New_York",hour:"numeric",minute:"2-digit"}).format(stamp(game.start))+" ET");
    const header=el("div","ds5-projection-game-head");
    const deck=el("div","ds5-projection-deck");
    header.append(title,status);section.append(header,deck);modelList.append(section);
    sections.set(key,deck);
   }
   const card=el("article","ds5-projection-player");
   const cardHeader=el("div","ds5-projection-player-head");
   cardHeader.append(el("h4","",p.player),el("span","",p.team||""));
   const metrics=el("div","ds5-nfl-market-grid");
   for(const stat of playerStats.sort((a,b)=>rank(a.stat)-rank(b.stat)||a.stat.localeCompare(b.stat))){
    metrics.append(playerMarketTile({market:modelStatName[stat.stat]||stat.stat,line:null,projection:stat.projection,
     signal:{text:"No line",color:"neutral"},unknown:"Unavailable"}));
   }
   card.append(cardHeader,metrics);sections.get(key).append(card);
  }
  const exclusions=officialExclusions.size?" "+officialExclusions.size+" officially out forecasts hidden.":"";
  modelNote.textContent=rows.length+" published forecast"+(rows.length===1?"":"s")+" across "+labels.size+(modelArchived?" started game":" upcoming game")+(labels.size===1?"":"s")+
   ". "+(modelArchived?"Saved before tip; not live projections. ":"")+(filtered.length?
    (displayed.length<players.size?"Showing "+displayed.length+" of "+players.size+" players.":""):"No forecasts match these filters.")+exclusions;
  modelMore.hidden=players.size<=displayed.length;
 }
 function renderLive(s){
  const info=$("#ds5-live-info");if(!info)return;
  const liveGames=(s?.games||[]).filter(g=>g.state==="live");
  info.replaceChildren();
  const summary=el("p","",liveGames.length?liveGames.length+" independently verified live "+s.league+" game"+(liveGames.length===1?"":"s")+" currently on the scoreboard.":"No independently verified live "+(s?.league||"NBA")+" games in the loaded slate.");
  info.append(summary);
  if(liveGames.length){
   const t=el("table");
   const tb=el("tbody");
   for(const g of live.classList.contains("ds5-inline-expanded")?liveGames:liveGames.slice(0,5)){
    const tr=el("tr");
    setCells(tr,[[String(g.away_code||g.away||"—")+" @ "+String(g.home_code||g.home||"—"),""],[num(g.awayScore)!==null&&num(g.homeScore)!==null?String(g.awayScore)+"–"+String(g.homeScore):"—",""]]);
    tb.append(tr);
   }t.append(tb);info.append(t);
  }
  if(liveGames.length&&live.classList.contains("ds5-inline-expanded"))info.append(el("p","","Verified scores. Player details are in Advanced tracker tools."));
 }
 function nflSeasonGrades(x){
  if(x?.official_grading_scope!=="FROZEN_STANDARD_LINE_ONLY"||x.source_snapshot_status!=="verified"||x.season!==2026)return null;
  const {standard_wins:w,standard_settled:n,standard_graded_picks_including_pushes:including,standard_pending_picks:p}=x;
  if(![w,n,including,p].every(v=>Number.isInteger(v)&&v>=0)||w>n||including<n)return null;
  const percent=n?w/n*100:null;
  if(n&&(!Number.isFinite(x.standard_hit_rate)||Math.abs(x.standard_hit_rate-percent)>.011))return null;
  const invalid=globalThis.DS5PublishedResults?.invalidFixtures?.(x)||0;
  return {wins:w,losses:n-w,decisions:n,pushes:including-n,pending:p-invalid,invalid,percent};
 }
 function renderGrades(s,rows){
  const title=grade.querySelector("h2"),btn=grade.querySelector("button");
  title.textContent=s?.league==="NFL"?"NFL grading (2026 season)":"Grading (Last 30 Days)";
  btn.setAttribute("aria-label",(grade.classList.contains("ds5-inline-expanded")?"Collapse ":"Open ")+(s?.league==="NFL"?"NFL grading":"Grading (Last 30 Days)"));
  if(s?.league==="NFL"){
   const pub=nflSeasonGrades(s.nflGrading);
   setBodyText("#ds5-grade-rate",pub&&pub.percent!==null?pub.percent.toFixed(2)+"%":"—");
   setBodyText("#ds5-grade-total",pub?String(pub.decisions):"—");
   setBodyText("#ds5-grade-hits",pub?String(pub.wins):"—");
   setBodyText("#ds5-grade-misses",pub?String(pub.losses):"—");
   setBodyText("#ds5-grade-note",pub?("Published 2026 frozen standard lines · "+pub.pushes+
      " pushes excluded · "+(pub.invalid?pub.invalid+" wrong-game entries excluded · ":"")+pub.pending+" pending"):
      s.nflGradingStatus==="loading"?"Loading published NFL grades…":"Published NFL grading totals unavailable.");
   const ring=$("#ds5-grade-rate")?.parentElement;
   if(ring)ring.style.borderColor=pub&&pub.percent!==null?(pub.percent>=50?"#38e8a6":"#ff6687"):"#34273c";
   return;
  }
  const pub=s?.nbaGrading;
  const n=pub?.decisions??0,hits=pub?.win??0;
  setBodyText("#ds5-grade-rate",n?pub.rate.toFixed(2)+"%":"—");
  setBodyText("#ds5-grade-total",pub?String(n):"—");
  setBodyText("#ds5-grade-hits",pub?String(hits):"—");
  setBodyText("#ds5-grade-misses",pub?String(pub.loss):"—");
  setBodyText("#ds5-grade-note",pub?(n?"Published frozen standard NBA results · "+pub.push+
   " pushes excluded · "+pub.pending+" pending, not counted as losses.":"No verified decisions in the past 30 Eastern calendar days."):
   ["loading","partial"].includes(s?.status)?"Loading published NBA grades…":"Published NBA grading totals unavailable.");
  const ring=$("#ds5-grade-rate")?.parentElement;
  if(ring)ring.style.borderColor=n?(hits/n>=.5?"#38e8a6":"#ff6687"):"#34273c";
 }
 function renderTake(s,rows){
  const p=s?.selectedPick,host=$("#ds5-take-text");
  if(!host)return;
  const eligible=p&&p.quoteOnly!==true&&num(p.projection)!==null&&num(p.line)!==null
   &&stamp(p.captured)<=stamp(p.start)&&stamp(p.start)>Date.now();
  if(!eligible){host.textContent="No verified current projection and standard line for the selected player.";return}
  const action=window.DamesPickPolicy?.decision(p,{hit:window.DamesPicksModel?.hitEstimate?.(p)});
  if(action?.status==="pass"){host.textContent="PASS. "+action.reason;return;}
  const lean=p.direction==="MORE"?"over":p.direction==="LESS"?"under":"no direction";
  host.textContent=lean==="no direction"?"Published projection: "+fmt(p.projection)+"; standard line: "+fmt(p.line)+". No verified lean.":"Model leans "+lean+". "+fmt(p.projection)+" projection vs "+fmt(p.line)+" standard line.";
 }
 function refresh(){
  const s=source();if(!s)return;
  const rows=cleanedPicks(s);
  renderPicks(s,rows);renderModelOnly(s);renderLive(s);renderGrades(s,rows);renderTake(s,rows);
 }
 document.addEventListener("ds5:data-updated",refresh);
 document.addEventListener("ds5:roster-context-updated",refresh);
 document.addEventListener("ds5:recheck-published-lines",()=>{
  if(source()?.league==="NBA"){modelLoader.recheck();refresh();}
 });
 refresh();
 setInterval(()=>{if(!document.hidden){const s=source();if(s){renderPicks(s,cleanedPicks(s));renderModelOnly(s);}}},30000);
 /* Updates to direct ESPN scores do not alter models or consume paid odds credits. */
 document.addEventListener("visibilitychange",()=>{if(!document.hidden)refresh()});
 window.DS5ConceptOne={refresh,version:"first-concept-20261117"};
})();
