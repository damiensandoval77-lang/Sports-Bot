/* DS5 card workspaces: one navigation, native filters and verified data;
   matching card presentation for both the embedded and standalone tools. */
(() => {
 "use strict";
 // The four-view shell owns routing on the main app. Keep this adapter only
 // for pages that explicitly use the original standalone workspaces.
 if(document.body.dataset.appShell==="simple")return;
 const names={player:"Player Intelligence",board:"Prop Board",live:"Live Scores",tracker:"Live Tracker",saved:"Saved Picks"};
 const captions={board:"Original pregame projections and exact standard PrizePicks lines",
  live:"Independent NBA/NFL scoreboards and verified player totals",
  tracker:"Verified live actuals and on-pace readings, separate from frozen forecasts",
  saved:"Saved standard-line picks, settlement and verified grading"};
 const allowed=Object.keys(names);
 const route=()=>{const key=new URLSearchParams(location.search).get("workspace");return allowed.includes(key)?key:"player";};
 const toolbar=document.querySelector(".connected-tools")||document.querySelector(".connected-banner")||document.querySelector(".topbar");
 const dashboard=document.querySelector(".wrap");if(!toolbar||!dashboard)return;
 let current=route(),loaded=false,frameReady=false,lastSignal="",restoreElement=null,restoreY=0,resize=null;
 const bar=document.createElement("nav");
 bar.className="unified-navigation";bar.setAttribute("aria-label","Dame's Picks workspaces");
 const tabs=new Map();
 for(const key of allowed){
  const btn=document.createElement("button");btn.type="button";btn.className="unified-tab";btn.textContent=names[key];
  btn.dataset.workspace=key;btn.addEventListener("click",()=>activate(key,true,btn));
  tabs.set(key,btn);bar.append(btn);
 }
 const edge=document.createElement("div");edge.className="unified-status";
 edge.textContent="NBA • NFL · Verified-data workspace";bar.append(edge);toolbar.after(bar);
 const stage=document.createElement("section");
 stage.id="unified-workspace";stage.className="unified-workspace";stage.hidden=true;
 stage.setAttribute("aria-labelledby","unified-title");
 stage.innerHTML='<header class="workspace-head"><div><p class="workspace-eyebrow">Dame’s Picks · Full view</p><h1 id="unified-title" tabindex="-1">Prop Board</h1><p id="unified-subtitle"></p></div><div class="workspace-actions"><button id="unified-back" type="button">Back to dashboard</button><a href="classic.html" id="unified-direct" target="_blank" rel="noopener">Open in new tab ↗</a></div></header><iframe id="unified-frame" title="Dame’s Picks verified cards" loading="lazy" referrerpolicy="same-origin"></iframe>';
 dashboard.after(stage);
 const style=document.createElement("style");
 style.textContent=`
  .unified-navigation{background:#1c1b27;border-color:#383645}
  .unified-tab{background:#262333;color:#f5effb;border:1px solid #383645;border-radius:.65rem;min-height:44px}
  .unified-tab.selected{background:#352b49;border-color:#c5afff;box-shadow:none;color:#f6efff}
  .unified-status{color:#bfb9ce}.unified-workspace{max-width:1460px;padding:12px clamp(12px,3vw,28px) 28px;color:#f6f2fb}
  .unified-workspace .workspace-head{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;background:#1c1b27;border:1px solid #383645;border-radius:.65rem;padding:12px 14px;margin-bottom:8px}
  .unified-workspace .workspace-head h1{color:#f6f2fb;line-height:1.2;font-size:clamp(1.15rem,4vw,1.6rem);margin:3px 0}
  .unified-workspace .workspace-head p{color:#bfb9ce;font-size:.76rem;line-height:1.4;margin:0}
  .unified-workspace .workspace-head .workspace-eyebrow{color:#c5afff;font-size:.68rem;letter-spacing:.07em;text-transform:uppercase}
  .workspace-actions{display:flex;flex-wrap:wrap;gap:6px}
  .unified-workspace .workspace-actions :is(a,button){font:inherit;font-size:.75rem;display:inline-flex;align-items:center;min-height:44px;padding:7px 9px;border:1px solid #383645;border-radius:.65rem;background:#262333;text-decoration:none;color:#f6f2fb}
  .unified-workspace .workspace-actions :is(a,button):hover{border-color:#c5afff}
  .unified-workspace :focus-visible,.unified-navigation :focus-visible{outline:2px solid #c5afff;outline-offset:2px}
  #unified-frame{width:100%;height:440px;min-height:180px;border:1px solid #383645;border-radius:.65rem;background:#111017}
  @media(max-width:600px){.unified-workspace{padding:9px 8px 18px}.unified-workspace .workspace-head{padding:10px}.workspace-actions{width:100%}.unified-navigation{padding:7px}}
 `;
 document.head.append(style);
 const frame=stage.querySelector("iframe"),title=stage.querySelector("#unified-title"),sub=stage.querySelector("#unified-subtitle"),direct=stage.querySelector("#unified-direct");
 stage.querySelector("#unified-back").addEventListener("click",()=>activate("player",true));
 function league(){return document.querySelector(".sport-nav .selected")?.textContent.trim()==="NFL"?"NFL":"NBA";}
 function url(key,embedded=false){
  const u=new URL("classic.html",location.href);
  u.searchParams.set("league",league());u.searchParams.set("view",key==="player"?"board":key);
  u.searchParams.set("layout","workspace-player-tiles-20261213");
  if(embedded)u.searchParams.set("embedded","1");
  return u.href;
 }
 function resizeFrame(){
  if(stage.hidden)return;
  const app=frame.contentDocument?.querySelector("main.app");
  if(!app)return;
  const height=Math.max(180,Math.min(30000,Math.ceil(app.getBoundingClientRect().height)+2));
  if(frame.style.height!==height+"px")frame.style.height=height+"px";
 }
 function syncWorkspace(){
  if(current==="player")return;
  direct.href=url(current);
  const next=current+":"+league();
  if(!frameReady||next===lastSignal)return;
  lastSignal=next;
  frame.contentWindow?.postMessage({type:"dames:select-view",view:current,league:league()},location.origin);
  requestAnimationFrame(resizeFrame);
 }
 frame.addEventListener("load",()=>{
  frameReady=true;lastSignal="";
  resize?.disconnect();const app=frame.contentDocument?.querySelector("main.app");
  if(app&&typeof ResizeObserver!=="undefined"){resize=new ResizeObserver(resizeFrame);resize.observe(app);}
  syncWorkspace();resizeFrame();
 });
 window.addEventListener("message",event=>{
  if(event.origin!==location.origin||event.source!==frame.contentWindow||stage.hidden)return;
  if(event.data?.type==="dames:workspace-detail")title.scrollIntoView({block:"start",behavior:"instant"});
  if(event.data?.type==="dames:workspace-league"&&["NBA","NFL"].includes(event.data.league)&&event.data.league!==league()){
   [...document.querySelectorAll(".sport-nav button")].find(b=>b.textContent.trim()===event.data.league)?.click();
  }
 });
 let previous=route();
 function activate(key,push,opener){
  if(!allowed.includes(key))key="player";
  const old=previous,isPlayer=key==="player";
  if(push&&old==="player"&&!isPlayer){restoreElement=opener||document.activeElement;restoreY=window.scrollY;}
  current=key;previous=key;
  document.body.classList.toggle("unified-tool-mode",!isPlayer);stage.hidden=isPlayer;
  tabs.forEach((b,k)=>{b.classList.toggle("selected",k===key);b.setAttribute("aria-pressed",String(k===key));});
  if(!isPlayer){
   title.textContent=names[key];sub.textContent=captions[key];direct.textContent="Open "+names[key]+" in new tab ↗";direct.href=url(key);
   frame.title=names[key]+" · Dame’s Picks verified cards";
   if(!loaded){loaded=true;frameReady=false;frame.src=url(key,true);}else syncWorkspace();
   requestAnimationFrame(resizeFrame);
  }
  if(push&&old!==key){
   const u=new URL(location.href);if(isPlayer)u.searchParams.delete("workspace");else u.searchParams.set("workspace",key);
   history.pushState({workspace:key},"",u);
  }
  if(!isPlayer){
   window.scrollTo({top:0,behavior:"instant"});
   if(push||old!==key)title.focus({preventScroll:true});
  } else if(old!==key){
   requestAnimationFrame(()=>{const backFocus=restoreElement?.isConnected&&restoreElement!==document.body?restoreElement:tabs.get("player");backFocus?.focus({preventScroll:true});window.scrollTo({top:restoreY,behavior:"instant"});});
  }
 }
 for(const b of document.querySelectorAll("[data-scroll]"))b.addEventListener("click",()=>{if(current!=="player")activate("player",true);});
 document.addEventListener("click",e=>{if(e.target.closest?.(".sport-nav button"))syncWorkspace();});
 document.addEventListener("ds5:data-updated",syncWorkspace);
 const link=document.querySelector(".legacy-link");
 if(link){link.href=url("board");link.textContent="Prop Board ↗";link.addEventListener("click",e=>{e.preventDefault();activate("board",true);});}
 window.addEventListener("popstate",()=>activate(route(),false));
 window.DamesUnifiedUI={open:(key,opener)=>activate(key,true,opener),current:()=>current,version:"workspace-player-tiles-20261213"};
 activate(current,false);
})();
