(() => {
 "use strict";
 const zone="America/New_York";
 const day=t=>new Intl.DateTimeFormat("en-CA",{timeZone:zone, year:"numeric",month:"2-digit",day:"2-digit"}).format(t);
 const el=(tag,value)=>{const e=document.createElement(tag);if(value)e.textContent=value;return e;};
 const fmt=n=>Number.isFinite(n)?String(n):"—";
 async function init() {
  const root=document.getElementById("ds5-model-only");
  if (!root) return;
  let data;
  try {
   const r=await fetch(new URL("nba-free-backup.json",location.href),{cache:"no-store",signal:AbortSignal.timeout(7500)});
   if(!r.ok)return;
   data=await r.json();
  } catch {return;}
  if(data?.status!=="VERIFIED_BACKUP_COMPARISONS"||data.calibrated!==false||
     !Array.isArray(data.rows)||data.rows.length>32)return;
  const details=el("details");
  details.id="ds5-free-backup";
  details.className="ds5-model-only";
  root.after(details);
  let last="";
  function render(){
   const home=window.DS5DashboardSource?.();
   const now=Date.now();
   details.hidden=home?.league!=="NBA"||data.date!==day(now);
   if(details.hidden)return;
   const rows=data.rows.filter(r=>{
    const observed=Date.parse(r.observed),start=Date.parse(r.start);
    return Number.isFinite(r.line)&&Number.isFinite(r.projection)&&observed<=now&&now-observed<=90*60000
      && start>now && home.games.some(g=>String(g.id)===String(r.gameId)&&Date.parse(g.start)===start&&
         g.away_code===r.away&&g.home_code===r.home&&g.state==="scheduled");
   });
   const fingerprint=rows.map(r=>r.gameId+r.stat).join("|");
   if(last===fingerprint&&details.hasChildNodes())return;
   last=fingerprint;
   const total=new Set(rows.map(r=>r.gameId)).size;
   const heading=el("summary", rows.length?"Backup NBA line comparisons ("+rows.length+")":"Backup NBA lines expired or unavailable");
   details.replaceChildren(heading);
   if(!rows.length)return;
   details.append(el("p","Sample across "+total+" scheduled games. Standard PrizePicks lines beside model projections. No calibrated hit estimates; these are not ranked picks."));
   const list=el("ul");
   for(const r of rows){
    list.append(el("li",r.away+" @ "+r.home+" · "+r.player+" · "+r.stat+" · line "+fmt(r.line)+
      " · projection "+fmt(r.projection)+(r.near===true?" · Pass (within 0.25)":"")));
   }
   const link=el("a","Data by PrizePicks API");link.href="https://prizepicksapi.com/?ref=attribution";
   details.append(list,link);
  }
  render();
  document.addEventListener("click",()=>requestAnimationFrame(render));
  setInterval(render,15000); // Expire local display; never re-request the provider.
 }
 if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",init);
 else init();
})();
