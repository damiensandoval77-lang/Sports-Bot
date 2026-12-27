/* Authorized, local-only external research. Neither imported data nor
 * vendor claims may replace verified scores, injury gates, picks or grades. */
((root)=>{
"use strict";
const SCHEMA="DAMES_PARTNER_RESEARCH_V1", MAX_BYTES=2*1024*1024;
const nbaStats=new Set(["PTS","REB","AST","PRA","FG3M","PR","PA","RA","STL","BLK","TOV"]);
const nflStats=new Set(["PASS_YDS","RUSH_YDS","REC_YDS","REC","PASS_ATT","PASS_CMP","PASS_TD","PASS_INT","RUSH_ATT","RUSH_REC_YDS","PASS_RUSH_YDS","LONGEST_REC","KICK_PTS"]);
const clean=x=>typeof x==="string"?x.trim():"";
const num=x=>typeof x==="number"&&Number.isFinite(x);
const stamp=x=>typeof x==="string"&&/(?:Z|[+-]\d{2}:\d{2})$/.test(x)?Date.parse(x):NaN;
const team=x=>clean(x).toUpperCase();
const allowedStat=(league,stat)=>(league==="NBA"?nbaStats:league==="NFL"?nflStats:new Set()).has(stat);
const short=(v,max=100)=>clean(v).length>0&&clean(v).length<=max;
const object=x=>x!==null&&typeof x==="object"&&!Array.isArray(x);
function core(r){
 const start=stamp(r?.start),observed=stamp(r?.observed_at);
 return object(r)&&["NBA","NFL"].includes(r.league)&&short(r.game_id)&&short(r.player_id,40)&&short(r.player,100)&&
  /^[A-Z]{2,3}$/.test(team(r.team))&&/^[A-Z]{2,3}$/.test(team(r.away))&&/^[A-Z]{2,3}$/.test(team(r.home))&&
  team(r.away)!==team(r.home)&&[team(r.home),team(r.away)].includes(team(r.team))&&num(start)&&num(observed);
}
function validCourt(r){
 const c=r.context;
 if(r.league!=="NBA"||!object(c))return false;
 const ranges={projected_minutes:[0,60],minutes_low:[0,60],minutes_high:[0,60],usage_percent:[0,100],defense_rank:[1,30]};
 for(const [k,[min,max]] of Object.entries(ranges))if(c[k]!=null&&(!num(c[k])||c[k]<min||c[k]>max))return false;
 if(c.minutes_low!=null&&c.minutes_high!=null&&c.minutes_low>c.minutes_high)return false;
 if(c.projected_minutes!=null&&((c.minutes_low!=null&&c.projected_minutes<c.minutes_low)||(c.minutes_high!=null&&c.projected_minutes>c.minutes_high)))return false;
 if(c.note!=null&&!short(c.note,350))return false;
 if(c.projections!=null&&(!object(c.projections)||Object.entries(c.projections).some(([k,v])=>!nbaStats.has(k)||!num(v)||v<0||v>200)))return false;
 return Object.keys(ranges).some(k=>c[k]!=null)||!!clean(c.note)||Object.keys(c.projections||{}).length>0;
}
const exchanges=new Set(["kalshi","polymarket","novig","novigp","px"]);
function validMarket(r){
 if(!allowedStat(r.league,r.stat)||r.period!=="full"||!num(r.line)||r.line<0||!short(r.provider_line_id,300)||!short(r.provider_event_id,160)||!short(r.provider_player_id,160)||!Array.isArray(r.prices)||r.prices.length<1||r.prices.length>80)return false;
 const seen=new Set();
 for(const p of r.prices){
  if(!object(p)||!/^[a-z0-9_]{1,24}$/.test(clean(p.book))||!["yes","no"].includes(p.side)||!num(p.prob)||p.prob<=0||p.prob>=1||seen.has(p.book+"|"+p.side))return false;
  seen.add(p.book+"|"+p.side);
  if(p.fee!=null&&(!num(p.fee)||p.fee<0||p.fee>=1))return false;
  if(p.size!=null&&(!num(p.size)||p.size<0))return false;
 }
 return true;
}
const identity=r=>JSON.stringify([r.league,r.game_id,r.player_id,team(r.team),stamp(r.start),team(r.away),team(r.home)]);
const rowKey=(r,source)=>identity(r)+(source==="bestbook"?JSON.stringify([r.stat,r.period,r.line]):"");
function normalize(payload,now=Date.now()){
 if(!object(payload)||payload.schema!==SCHEMA||!["courtai","bestbook"].includes(payload.source)||payload.authorized_local_use!==true||!Array.isArray(payload.records)||payload.records.length<1||payload.records.length>500)throw Error("Unsupported or unauthorized research file");
 const seen=new Set();
 const records=payload.records.map(r=>{
  if(!core(r)||stamp(r.observed_at)>now||!((payload.source==="courtai"?validCourt:validMarket)(r)))throw Error("Invalid identity, timestamp or source values");
  const k=rowKey(r,payload.source);if(seen.has(k))throw Error("Duplicate source contract");seen.add(k);
  // Keep only documented display fields; never accept HTML, secrets or arbitrary metadata.
  const v={league:r.league,game_id:r.game_id,player_id:r.player_id,player:r.player,team:team(r.team),away:team(r.away),home:team(r.home),start:r.start,observed_at:r.observed_at};
  if(payload.source==="courtai"){
   v.context=Object.fromEntries(Object.entries(r.context).filter(([k])=>["projected_minutes","minutes_low","minutes_high","usage_percent","defense_rank","note","projections"].includes(k)));
  }else Object.assign(v,{stat:r.stat,line:r.line,period:r.period,provider_line_id:r.provider_line_id,provider_event_id:r.provider_event_id,provider_player_id:r.provider_player_id,
    prices:r.prices.map(p=>({book:p.book,side:p.side,prob:p.prob,fee:p.fee??null,size:p.size??null}))});
  return v;
 });
 return {source:payload.source,records};
}
function ageState(r,source,now){
 const age=now-stamp(r.observed_at);
 if(!num(age)||age<0)return "unavailable";
 return age>(source==="bestbook"?120000:6*3600000)?"stale":"recent_import";
}
function fixtureMatches(r,fixture){
 return !!fixture&&r.league===fixture.league&&r.game_id===String(fixture.id)&&stamp(r.start)===fixture.start&&r.away===team(fixture.away)&&r.home===team(fixture.home);
}
function matchingPicks(r,picks){
 return (Array.isArray(picks)?picks:[]).filter(p=>p.sport===r.league&&String(p.gameId)===r.game_id&&String(p.playerId)===r.player_id&&team(p.team)===r.team&&stamp(p.start)===stamp(r.start));
}
function baseline(r,picks,stat,line=null){
 const rows=matchingPicks(r,picks).filter(p=>p.stat===stat&&(line===null||p.line===line)&&num(p.projection)&&
  stamp(p.captured)<=stamp(r.observed_at)&&stamp(p.captured)<stamp(r.start));
 const latest=Math.max(...rows.map(p=>stamp(p.captured)));
 const matching=rows.filter(p=>stamp(p.captured)===latest);
 const distinct=new Set(matching.map(p=>p.projection));
 return distinct.size===1?[...distinct][0]:null;
}
function noVig(row){
 // Only comparable two-sided sportsbook markets. Half-point player lines
 // avoid the ambiguity of push conditioning. Exchange fees are not sportsbook vig.
 if(!num(row.line)||Math.abs(row.line%1)!==.5)return [];
 const by=new Map();
 for(const p of row.prices||[]){
  if(exchanges.has(p.book)||p.fee!=null||p.size!=null)continue;
  const sides=by.get(p.book)||{};sides[p.side]=p.prob;by.set(p.book,sides);
 }
 return [...by].filter(([,p])=>num(p.yes)&&num(p.no)&&p.yes>0&&p.no>0)
  .map(([book,p])=>({book,over:p.yes/(p.yes+p.no),under:p.no/(p.yes+p.no)}));
}
function reportFor(bundle,fixture,picks,playerId,now){
 if(!bundle||!fixture)return [];
 return bundle.records.filter(r=>fixtureMatches(r,fixture)&&(!playerId||r.player_id===String(playerId))&&matchingPicks(r,picks).length>0).map(r=>{
  const status=ageState(r,bundle.source,now);
  const result={source:bundle.source,status,record:r,baseline:{},fair:[]};
  if(status!=="recent_import")return result;
  if(bundle.source==="courtai"){
   for(const stat of Object.keys(r.context.projections||{}))result.baseline[stat]=baseline(r,picks,stat);
  }else{
   result.baseline[r.stat]=baseline(r,picks,r.stat,r.line);result.fair=noVig(r);
  }
  return result;
 });
}
// No network, storage, model promotion, wager actions, or scheduled jobs.
// Imports remain in RAM and can be cleared from either of the existing views.
const bundles=new Map(),panels=new Set();
function mount(host,context){
 if(!root.document||!host)return ()=>{};
 const doc=root.document,e=(tag,txt)=>{const n=doc.createElement(tag);if(txt!=null)n.textContent=txt;return n;};
 const area=e("details");area.className="partner-research";area.dataset.partnerResearch="1";
 area.append(e("summary","CourtAI & BestBook research"),e("p","Private authorized imports only. Existing live scores, predictions and grades stay independent."));
 const links=e("p");for(const [label,url] of [["CourtAI","https://www.courtai.app/"],["BestBook","https://bestbook.app/"],["BestBook API","https://bestbook.app/api"]]){
  const a=e("a",label);a.href=url;a.target="_blank";a.rel="noopener noreferrer";links.append(a);
 }
 const input=e("input");input.type="file";input.accept=".json,application/json";input.setAttribute("aria-label","Import authorized CourtAI or BestBook research JSON");
 const erase=e("button","Clear private research");erase.type="button";
 const state=e("p","CourtAI: not connected. BestBook: not connected (subscription required).");state.setAttribute("role","status");
 const body=e("div");body.className="partner-research-data";
 const note=e("p");note.setAttribute("role","status");
 area.append(links,input,erase,state,note,body);host.append(area);
 let prior="";
 function render(){
  const x=context()||{},now=Date.now();
  const status=["courtai","bestbook"].map(key=>{const b=bundles.get(key);return (key==="courtai"?"CourtAI":"BestBook")+": "+(b?b.records.length+" local observations (not a live connection)":"not connected"+(key==="bestbook"?" (subscription required)":""));}).join(" · ");
  const rows=[...bundles.values()].flatMap(b=>reportFor(b,x.fixture,x.picks,x.playerId,now));
  const key=JSON.stringify([status,rows,!!x.fixture]);if(key===prior)return;prior=key;
  state.textContent=status;body.replaceChildren();
  if(!rows.length){body.append(e("p",x.fixture?"No exact player/game research match. Unmatched imports remain excluded.":"Select a player or a live game to review matched research."));return;}
  for(const v of rows.slice(0,24)){
   const r=v.record,p=e("article");p.append(e("strong",r.player+" · "+r.team+" · "+(v.source==="courtai"?"CourtAI":"BestBook")));
   p.append(e("small",v.status==="stale"?"Stale import — values withheld":"Imported observation, "+new Date(stamp(r.observed_at)).toLocaleString()+" · not independently verified"));
   if(v.status==="recent_import"){
    if(v.source==="courtai"){
     const c=r.context,fields=[["Projected minutes",c.projected_minutes],["Minutes low",c.minutes_low],["Minutes high",c.minutes_high],["Usage %",c.usage_percent],["Defense rank (source definition)",c.defense_rank]];
     for(const [k,value] of fields)if(num(value))p.append(e("p",k+": "+value));
     for(const [k,value] of Object.entries(c.projections||{}))p.append(e("p",k+": source "+value+(num(v.baseline[k])?" · existing model "+v.baseline[k]:" · no comparable frozen baseline")));
     if(c.note)p.append(e("p",c.note));
    }else{
     p.append(e("p",r.stat+" "+r.line+" · full game"+(num(v.baseline[r.stat])?" · existing projection "+v.baseline[r.stat]:"")));
     for(const q of r.prices.slice(0,12))p.append(e("p",q.book+" "+(q.side==="yes"?"Over":"Under")+" "+(q.prob*100).toFixed(1)+"% implied"+(q.fee!==null?" · fee per $1 "+q.fee:"")+(q.size!==null?" · size "+q.size:"")));
     for(const f of v.fair.slice(0,6))p.append(e("small",f.book+" two-sided no-vig: "+(f.over*100).toFixed(1)+"% Over / "+(f.under*100).toFixed(1)+"% Under"));
    }
   }
   body.append(p);
  }
  if(rows.length>24)body.append(e("p","Showing 24 matched observations. Filter to one player for a smaller view."));
 }
 panels.add(render);input.addEventListener("change",async()=>{
  const f=input.files?.[0];if(!f)return;
  try{if(f.size>MAX_BYTES)throw Error("Research file exceeds 2 MB");const b=normalize(JSON.parse(await f.text()));bundles.set(b.source,b);note.textContent="Loaded "+b.records.length+" authorized local observations; no upload.";for(const fn of panels)fn();}
  catch(err){note.textContent="Import rejected: "+String(err.message||err).slice(0,180);}
  finally{input.value="";}
 });
 erase.addEventListener("click",()=>{bundles.clear();note.textContent="Private imports cleared.";for(const fn of panels)fn();});render();return render;
}
const api={SCHEMA,normalize,ageState,fixtureMatches,matchingPicks,baseline,noVig,reportFor,mount};
if(typeof module==="object"&&module.exports)module.exports=api;else root.DS5PartnerResearch=api;
})(typeof window!=="undefined"?window:globalThis);
