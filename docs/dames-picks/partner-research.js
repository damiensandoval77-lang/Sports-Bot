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
function validKing(r){
 if(!allowedStat(r.league,r.stat)||r.period!=="full"||!num(r.line)||r.line<0||
  !["baseline","what_if"].includes(r.scenario)||!short(r.source_reference,200))return false;
 if(r.projection!=null&&(!num(r.projection)||r.projection<0||r.projection>1000))return false;
 if(r.over_probability!=null&&(!num(r.over_probability)||r.over_probability<0||r.over_probability>1))return false;
 if(r.draws!=null&&(!Number.isSafeInteger(r.draws)||r.draws<1||r.draws>10000000))return false;
 if(r.note!=null&&!short(r.note,350))return false;
 return r.projection!=null||r.over_probability!=null||!!clean(r.note);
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
const rowKey=(r,source)=>identity(r)+(source==="courtai"?"":JSON.stringify([r.stat,r.period,r.line,r.scenario||"baseline"]));
function normalize(payload,now=Date.now()){
 if(!object(payload)||payload.schema!==SCHEMA||!["courtai","bestbook","sportsking"].includes(payload.source)||payload.authorized_local_use!==true||!Array.isArray(payload.records)||payload.records.length<1||payload.records.length>(payload.source==="sportsking"?20:100))throw Error("Unsupported or unauthorized research file");
 const seen=new Set();
 const records=payload.records.map(r=>{
  if(!core(r)||stamp(r.observed_at)>now||!((payload.source==="courtai"?validCourt:payload.source==="sportsking"?validKing:validMarket)(r)))throw Error("Invalid identity, timestamp or source values");
  const k=rowKey(r,payload.source);if(seen.has(k))throw Error("Duplicate source contract");seen.add(k);
  // Keep only documented display fields; never accept HTML, secrets or arbitrary metadata.
  const v={league:r.league,game_id:r.game_id,player_id:r.player_id,player:r.player,team:team(r.team),away:team(r.away),home:team(r.home),start:r.start,observed_at:r.observed_at};
  if(short(r.official_game_id,100))v.official_game_id=r.official_game_id;
  if(payload.source==="courtai"){
   v.context=Object.fromEntries(Object.entries(r.context).filter(([k])=>["projected_minutes","minutes_low","minutes_high","usage_percent","defense_rank","note","projections"].includes(k)));
  }else if(payload.source==="sportsking"){
   Object.assign(v,{stat:r.stat,line:r.line,period:r.period,scenario:r.scenario,source_reference:r.source_reference,
    projection:r.projection??null,over_probability:r.over_probability??null,draws:r.draws??null,note:r.note??null});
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
 const rows=matchingPicks(r,picks).filter(p=>(p.stat===stat||p.sport==="NFL"&&p.target===stat)&&(line===null||p.line===line)&&num(p.projection)&&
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
   result.baseline[r.stat]=baseline(r,picks,r.stat,r.line);
   if(bundle.source==="bestbook")result.fair=noVig(r);
   // Conditional simulations are context, never a substitute for pregame baseline.
   if(bundle.source==="sportsking"&&r.scenario!=="baseline")result.baseline={};
  }
  return result;
 });
}
// No network, storage, model promotion, wager actions, or scheduled jobs.
// Imports remain in RAM and can be cleared from either of the existing views.
const bundles=new Map(),panels=new Set();
const vendors={
 courtai:{name:"CourtAI",purpose:"Role & matchup",url:"https://www.courtai.app/",access:"Use authorized personal exports"},
 bestbook:{name:"BestBook",purpose:"Market prices",url:"https://bestbook.app/api",access:"Existing licensed API only"},
 sportsking:{name:"SportsKing",purpose:"Model comparison",url:"https://thesportsking.win/mcp/connect#chatgpt",access:"Personal MCP; no background queries"}
};
// Use the existing exact game catalog; no duplicate fixture or guessed
// name/team mapping can drive an external research request.
const easternDay=ms=>{const f=new Intl.DateTimeFormat("en-US",{timeZone:"America/New_York",year:"numeric",month:"2-digit",day:"2-digit"}).formatToParts(ms);
 const p=Object.fromEntries(f.map(x=>[x.type,x.value]));return p.year+"-"+p.month+"-"+p.day;};
function slateFixtures(x){
 if(!["NBA","NFL"].includes(x?.league)||!Array.isArray(x.games))return [];
 const seen=new Map();
 for(const g of x.games){const id=String(g?.id??"");if(id)seen.set(id,(seen.get(id)||0)+1);}
 return x.games.flatMap(g=>{
  const id=String(g?.id??""),start=stamp(g?.start),away=team(g?.away_code||g?.away),home=team(g?.home_code||g?.home);
  if(seen.get(id)!==1||!num(start)||!/^[A-Z]{2,3}$/.test(away)||!/^[A-Z]{2,3}$/.test(home)||away===home||
   x.day&&easternDay(start)!==x.day||x.liveOnly&&g.state!=="live")return [];
  return [{league:x.league,id,start,away,home}];
 }).sort((a,b)=>a.start-b.start||a.id.localeCompare(b.id)).slice(0,40);
}
const fixtureKey=f=>JSON.stringify([f.league,f.id,f.start]);
function fixturePicks(x){
 const f=x?.fixture;
 return !f?[]:(Array.isArray(x.picks)?x.picks:[]).filter(p=>p.sport===f.league&&String(p.gameId)===String(f.id)&&stamp(p.start)===f.start&&short(String(p.playerId??""),40)&&short(p.player,100)&&[team(f.away),team(f.home)].includes(team(p.team)));
}
function requestText(x,source,playerId){
 const f=x?.fixture,requested=playerId||x?.playerId;
 if(!f||!["courtai","sportsking"].includes(source)||source==="courtai"&&f.league!=="NBA")return null;
 const picks=fixturePicks(x).filter(p=>!requested||String(p.playerId)===String(requested));
 if(new Set(picks.map(p=>String(p.playerId))).size!==1)return null;
 const p=picks[0],markets=[];
 for(const q of picks){const stat=q.sport==="NFL"?q.target||q.stat:q.stat;
  if(allowedStat(f.league,stat)&&num(q.line)&&q.line>=0&&!markets.some(m=>m.stat===stat&&m.line===q.line))markets.push({stat,line:q.line});
 }
 const core={league:f.league,game_id:String(f.id),player_id:String(p.playerId),player:p.player,team:team(p.team),away:team(f.away),home:team(f.home),start:new Date(f.start).toISOString()};
 if(!markets.length)return null;
 const format=source==="courtai"?
  'One record, with context containing only returned fields: projected_minutes, minutes_low, minutes_high, usage_percent, defense_rank, note, optional projections keyed by canonical stat.':
  'At most four full-game records for these exact stat/line pairs. Include stat, line, period:"full", scenario:"baseline" or "what_if", source_reference, and only returned projection, over_probability (0–1 for Over on that exact line), draws, note.';
 return ["Use my already authorized "+vendors[source].name+" connector for a small personal research request only. No bulk queries, wagering, recurring job, public sharing or subscription.",
  "Confirm player, team, opponent, fixture and source observation timestamp. If unavailable, stop. Do not fabricate IDs, stats, timestamps or probabilities.",
  "Dame's canonical mapping: "+JSON.stringify(core),"Exact full-game markets: "+JSON.stringify(markets.slice(0,4)),format,
  "Return JSON with schema:"+JSON.stringify(SCHEMA)+", source:"+JSON.stringify(source)+", authorized_local_use:true only if permitted, records:[...]. Every record must contain the canonical mapping and its actual source observed_at with timezone. Save only as a private local JSON file for the Research context import."].join("\n");
}
let deskSequence=0;
function mount(host,context,before=null,options={}){
 if(!root.document||!host)return ()=>{};
 const doc=root.document,e=(tag,txt)=>{const n=doc.createElement(tag);if(txt!=null)n.textContent=txt;return n;};
 const wrapper=e("section");wrapper.className="partner-research intelligence-desk";wrapper.dataset.partnerResearch="1";wrapper.dataset.partnerView=options.view||"player";
 wrapper.setAttribute("aria-label",options.view==="today"?"Today's intelligence":"Player and game intelligence");
 const header=e("div");header.className="intelligence-heading";
 const title=e("h2",options.view==="today"?"Intelligence":"Research context");
 const stateLabel=e("small","Private research");stateLabel.className="intelligence-state";header.append(title,stateLabel);
 const status=e("div");status.className="partner-status";status.setAttribute("role","group");status.setAttribute("aria-label","Research sources");
 const area=e("details");area.className="partner-drawer";
 const panelId="partner-drawer-"+(++deskSequence);
 area.id=panelId;
 const summary=e("summary","Research & sources");summary.className="partner-drawer-summary";area.append(summary);
 const chips=new Map();
 for(const [k,v] of Object.entries(vendors)){
  const button=e("button");button.type="button";button.className="partner-source";button.dataset.partnerSource=k;
  button.setAttribute("aria-label",v.name+" research");button.setAttribute("aria-controls",panelId);
  const caption=e("small","Not connected");caption.className="partner-chip-state";
  button.append(e("strong",v.name),e("small",k==="courtai"?"Role & matchup":k==="bestbook"?"Markets":"Simulations"),caption);
  chips.set(k,{button,caption});status.append(button);
 }
 const gameSelect=e("select");gameSelect.setAttribute("aria-label","Research game");gameSelect.hidden=true;
 function selectedContext(){
  const raw=context()||{};
  if(raw.fixture)return raw;
  const games=slateFixtures(raw);
  return {...raw,fixture:games.find(f=>fixtureKey(f)===gameSelect.value)||null};
 }

 const toolbar=e("div");toolbar.className="partner-controls";
 const sourceSelect=e("select");sourceSelect.setAttribute("aria-label","Research source");
 for(const [key,label] of [["all","All sources"],...Object.entries(vendors).map(([k,v])=>[k,v.name])]){
  const o=e("option",label);o.value=key;sourceSelect.append(o);
 }
 const playerSelect=e("select");playerSelect.setAttribute("aria-label","Research player");playerSelect.hidden=true;
 toolbar.append(gameSelect,playerSelect,sourceSelect);
 const body=e("div");body.className="partner-research-data";
 const manage=e("details");manage.className="partner-manage";manage.append(e("summary","Manage sources"));
 const sourceLinks=e("div");sourceLinks.className="partner-source-links";
 for(const [key,v] of Object.entries(vendors)){
  const a=e("a",v.name+" · "+v.purpose);a.href=v.url;a.target="_blank";a.rel="noopener noreferrer";
  const group=e("div");group.append(a,e("small",v.access));sourceLinks.append(group);
 }
 const input=e("input");input.type="file";input.accept=".json,application/json";input.setAttribute("aria-label","Import authorized private research JSON");
 const clear=e("button","Clear private research");clear.type="button";
 const note=e("p");note.setAttribute("role","status");
 const hint=e("p","Import one authorized, exact-game JSON file. Nothing is uploaded or persisted; values are never used as live scores or automatic picks.");
 const requests=e("div");requests.className="partner-controls";
 const fallback=e("textarea");fallback.hidden=true;fallback.readOnly=true;fallback.rows=5;fallback.setAttribute("aria-label","Private research request");
 for(const [key,label] of [["courtai","Copy CourtAI request"],["sportsking","Copy SportsKing request"]]){
  const copy=e("button",label);copy.type="button";
  copy.addEventListener("click",async()=>{
   const text=requestText(selectedContext(),key,playerSelect.value);
   if(!text){note.textContent="Choose one player with a matched current or saved line first. CourtAI is NBA only.";return;}
   try{await root.navigator.clipboard.writeText(text);note.textContent="Copied a private research request for your authorized connector.";}
   catch{fallback.hidden=false;fallback.value=text;fallback.select();note.textContent="Copy the request from the text area below.";}
  });requests.append(copy);
 }
 manage.append(sourceLinks,requests,fallback,hint,input,clear,note);
 area.append(toolbar,body,manage);wrapper.append(header,status,area);
 if(before&&before.parentElement===host)host.insertBefore(wrapper,before);else host.append(wrapper);
 let prior="";
 function render(){
  const raw=context()||{},now=Date.now();
  const league=raw.fixture?.league||raw.league;
  if(league==="NFL"&&sourceSelect.value==="courtai")sourceSelect.value="all";
  for(const [key,c] of chips){
   const available=key!=="courtai"||league!=="NFL",b=bundles.get(key);
   const s=!available?"NBA only":!b?"Not connected":b.records.some(r=>r.league===league&&ageState(r,key,now)==="recent_import")?"Local import":"Stale / other slate";
   if(c.caption.textContent!==s)c.caption.textContent=s;
   c.button.disabled=!available;
   c.button.setAttribute("aria-pressed",String(area.open&&sourceSelect.value===key));
   c.button.dataset.sourceState=s==="Local import"?"local":s==="Not connected"?"offline":"unavailable";
  }
  const n=[...bundles.values()].filter(b=>b.records.some(r=>r.league===league&&ageState(r,b.source,now)==="recent_import")).length;
  stateLabel.textContent=n?n+" sources · local imports":"Personal research · no live connection";
  // Closed panels do no fixture scanning or data matching.
  if(!area.open)return;
  const fixtures=raw.fixture?[]:slateFixtures(raw),gameChoices=fixtures.map(g=>[fixtureKey(g),g.away+" @ "+g.home+" · "+new Date(g.start).toLocaleTimeString("en-US",{hour:"numeric",minute:"2-digit",timeZone:"America/New_York"})+" ET"]);
  const gameKey=JSON.stringify(gameChoices),oldGame=gameSelect.value;
  gameSelect.hidden=!!raw.fixture||!Array.isArray(raw.games);
  if(gameSelect.dataset.choices!==gameKey){
   gameSelect.replaceChildren();const blank=e("option","Choose a game");blank.value="";gameSelect.append(blank);
   for(const [key,label] of gameChoices){const o=e("option",label);o.value=key;gameSelect.append(o);}
   gameSelect.value=gameChoices.some(([key])=>key===oldGame)?oldGame:"";
   gameSelect.dataset.choices=gameKey;
  }
  const x=selectedContext();
  const all=[...bundles.values()].flatMap(b=>reportFor(b,x.fixture,x.picks,x.playerId,now));
  const choices=new Map([...fixturePicks(x).map(p=>[String(p.playerId),p.player]),...all.map(v=>[v.record.player_id,v.record.player])]);
  const keep=playerSelect.value;
  playerSelect.hidden=!!x.playerId||choices.size<1;
  const choiceKey=JSON.stringify([...choices]);
  if(playerSelect.dataset.choices!==choiceKey){
   playerSelect.replaceChildren();const o=e("option","All matched players");o.value="";playerSelect.append(o);
   for(const [id,name] of [...choices].sort((a,b)=>a[1].localeCompare(b[1]))){const item=e("option",name);item.value=id;playerSelect.append(item);}
   playerSelect.value=choices.has(keep)?keep:"";playerSelect.dataset.choices=choiceKey;
  }
  const rows=all.filter(r=>(sourceSelect.value==="all"||r.source===sourceSelect.value)&&(!playerSelect.value||r.record.player_id===playerSelect.value));
  const states=Object.keys(vendors).map(k=>{
   const b=bundles.get(k),matched=all.filter(v=>v.source===k);
   return [k,!b?"Not connected":matched.some(v=>v.status==="recent_import")?"Local evidence":matched.length?"Stale":"Imported · unmatched"];
  });
  const key=JSON.stringify([states,rows,!!x.fixture,choices.size,sourceSelect.value,playerSelect.value,gameSelect.value]);if(key===prior)return;prior=key;
  summary.textContent="Research & sources"+(all.length?" · "+all.length+" matched":"");
  for(const [k,s] of states)if(chips.get(k)&&!(k==="courtai"&&league==="NFL")&&(x.fixture||s==="Not connected"))chips.get(k).caption.textContent=s;
  body.replaceChildren();toolbar.hidden=false;
  if(!rows.length){
   body.append(e("p",x.fixture?"Choose a player and import authorized research to compare it with Dame's saved model.":gameChoices.length?"Choose a game, then a player.":"Select a player or available game to compare research."));
   return;
  }
  for(const v of rows.slice(0,8)){
   const r=v.record,article=e("article");
   const heading=e("div");heading.className="partner-row-head";
   heading.append(e("strong",r.player+" · "+r.team),e("small",vendors[v.source].name));article.append(heading);
   article.append(e("small",v.status==="stale"?"Stale import — values withheld":"Imported "+new Date(stamp(r.observed_at)).toLocaleTimeString()+" · not independently verified"));
   if(v.status==="recent_import"){
    const line=e("p");
    if(v.source==="courtai"){
     const c=r.context,parts=[];
     if(num(c.projected_minutes))parts.push(c.projected_minutes+" min projected");
     if(num(c.minutes_low)&&num(c.minutes_high))parts.push(c.minutes_low+"–"+c.minutes_high+" min range");
     if(num(c.usage_percent))parts.push(c.usage_percent+"% usage");
     if(num(c.defense_rank))parts.push("Defense rank "+c.defense_rank+" (source definition)");
     line.textContent=parts.join(" · ");article.append(line);
     for(const [k,value] of Object.entries(c.projections||{}).slice(0,4))article.append(e("p",k+" "+value+(num(v.baseline[k])?" · Dame's model "+v.baseline[k]:" · no comparable baseline")));
     if(c.note)article.append(e("small",c.note));
    }else if(v.source==="sportsking"){
     line.textContent=r.stat+" "+r.line+" · "+(r.scenario==="what_if"?"What-if simulation":"Source baseline");
     article.append(line);
     const parts=[];
     if(num(r.projection))parts.push("Source projection "+r.projection);
     if(num(v.baseline[r.stat]))parts.push("Dame's "+v.baseline[r.stat]);
     if(num(r.over_probability))parts.push("Source Over "+(r.over_probability*100).toFixed(1)+"%");
     if(num(r.draws))parts.push(r.draws+" simulations");
     article.append(e("p",parts.join(" · ")));
     if(r.note)article.append(e("small",r.note));
    }else{
     article.append(e("p",r.stat+" "+r.line+" · full game"+(num(v.baseline[r.stat])?" · Dame's "+v.baseline[r.stat]:"")));
     const prices=e("div");prices.className="partner-prices";
     for(const q of r.prices.slice(0,6))prices.append(e("span",q.book+" "+(q.side==="yes"?"O":"U")+" "+(q.prob*100).toFixed(1)+"%"+(q.fee!==null?" +fee":"")));
     article.append(prices);
     for(const f of v.fair.slice(0,3))article.append(e("small",f.book+" no-vig: O "+(f.over*100).toFixed(1)+"% / U "+(f.under*100).toFixed(1)+"%"));
     article.append(e("small","Imported prices, not executable quotes. Check the operator."));
    }
   }
   body.append(article);
  }
  if(rows.length>8)body.append(e("p","Showing 8 of "+rows.length+" observations. Select a player or source to narrow."));
 }
 panels.add(render);
 for(const [key,c] of chips)c.button.addEventListener("click",()=>{
  const same=area.open&&sourceSelect.value===key;
  if(same){area.open=false;prior="";render();return;}
  sourceSelect.value=key;area.open=true;
  if(!bundles.has(key))manage.open=true;
  prior="";render();
 });
 area.addEventListener("toggle",()=>{prior="";render();});
 gameSelect.addEventListener("change",()=>{playerSelect.value="";prior="";render();});
 sourceSelect.addEventListener("change",()=>{prior="";render();});playerSelect.addEventListener("change",()=>{prior="";render();});
 input.addEventListener("change",async()=>{
  const f=input.files?.[0];if(!f)return;
  try{if(f.size>MAX_BYTES)throw Error("Research file exceeds 2 MB");const b=normalize(JSON.parse(await f.text()));bundles.set(b.source,b);note.textContent="Loaded "+b.records.length+" private observations. No upload.";for(const fn of panels)fn();}
  catch(err){note.textContent="Import rejected: "+String(err.message||err).slice(0,180);}
  finally{input.value="";}
 });
 clear.addEventListener("click",()=>{bundles.clear();note.textContent="Private imports cleared.";for(const fn of panels)fn();});render();return render;
}
const api={SCHEMA,normalize,ageState,fixtureMatches,matchingPicks,baseline,noVig,reportFor,requestText,slateFixtures,mount};
if(typeof module==="object"&&module.exports)module.exports=api;else root.DS5PartnerResearch=api;
})(typeof window!=="undefined"?window:globalThis);
