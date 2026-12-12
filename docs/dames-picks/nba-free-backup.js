(() => {
 "use strict";
 const zone="America/New_York";
 const day=t=>new Intl.DateTimeFormat("en-CA",{timeZone:zone,year:"numeric",month:"2-digit",day:"2-digit"}).format(t);
 function eligibleRows(data,home,now){
  if(home?.league!=="NBA"||data?.status!=="VERIFIED_BACKUP_COMPARISONS"||data.date!==day(now)||
    data.calibrated!==false||!Array.isArray(data.rows)||data.rows.length>32)return [];
  return data.rows.filter(r=>{
   const observed=Date.parse(r.observed),start=Date.parse(r.start);
   return Number.isFinite(r.line)&&Number.isFinite(r.projection)&&observed<=now&&now-observed<=90*60000&&
    observed<start&&start>now&&(home.games||[]).filter(g=>String(g.id)===String(r.gameId)&&Date.parse(g.start)===start&&
     g.away_code===r.away&&g.home_code===r.home&&g.state==="scheduled").length===1;
  });
 }
 if(typeof module==="object"&&module.exports){module.exports={eligibleRows};return;}
 const root=document.getElementById("ds5-model-only");
 if(!root)return;
 const el=(tag,value)=>{const e=document.createElement(tag);if(value)e.textContent=value;return e;};
 const fmt=n=>Number.isFinite(n)?String(n):"—";
 const details=el("details");details.id="ds5-free-backup";details.className="ds5-model-only";details.hidden=true;
 root.after(details);
 let last="",data=null;
 function render(){
  const home=window.DS5DashboardSource?.(),now=Date.now();
  details.hidden=home?.league!=="NBA"||!data||data.date!==day(now);
  if(details.hidden)return;
  const rows=eligibleRows(data,home,now);
  const fingerprint=JSON.stringify(rows);
  if(last===fingerprint&&details.hasChildNodes())return;
  last=fingerprint;
  const total=new Set(rows.map(r=>r.gameId)).size;
  const heading=el("summary",rows.length?"Backup NBA line comparisons ("+rows.length+")":"Backup NBA lines expired or unavailable");
  details.replaceChildren(heading);
  if(!rows.length)return;
  details.append(el("p","Sample across "+total+" scheduled games. Standard PrizePicks lines beside model projections. No calibrated hit estimates; these are not ranked picks."));
  const list=el("ul");
  for(const r of rows)list.append(el("li",r.away+" @ "+r.home+" · "+r.player+" · "+r.stat+" · line "+fmt(r.line)+
   " · projection "+fmt(r.projection)+(r.near===true?" · Pass (within 0.25)":"")));
  const link=el("a","Data by PrizePicks API");link.href="https://prizepicksapi.com/?ref=attribution";
  details.append(list,link);
 }
 // A single Pages snapshot read feeds both the rail and this comparison. A
 // newer publication can update an already-open tab without contacting a book.
 document.addEventListener("ds5:backup-snapshot-updated",e=>{data=e.detail;render();});
 document.addEventListener("ds5:data-updated",render);
 document.addEventListener("visibilitychange",()=>{if(!document.hidden)render();});
 setInterval(()=>{if(!document.hidden)render();},15000);
})();
