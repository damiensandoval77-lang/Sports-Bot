/* Read-only NFL review over existing exact-line drafts. No order placement. */
((root)=>{
"use strict";
const clean=v=>typeof v==="string"?v.trim():"";
const num=v=>typeof v==="number"&&Number.isFinite(v);
const iso=v=>typeof v==="string"&&/(Z|[+-]\d\d:\d\d)$/.test(v)?Date.parse(v):NaN;
const team=v=>({LAR:"LA",JAC:"JAX",WSH:"WAS",OAK:"LV",SD:"LAC",STL:"LA"}[clean(v).toUpperCase()]||clean(v).toUpperCase());
const targets={PASS_YDS:["passing_yards"],RUSH_YDS:["rushing_yards"],REC_YDS:["receiving_yards"],REC:["receptions"],TGT:["targets"],PASS_ATT:["attempts"],PASS_CMP:["completions"],PASS_TD:["passing_tds"],PASS_INT:["passing_interceptions"],RUSH_ATT:["carries"],RUSH_REC_YDS:["rushing_yards","receiving_yards"],PASS_RUSH_YDS:["passing_yards","rushing_yards"]};
function value(row,stat){const fields=targets[stat];return fields&&fields.every(k=>num(row?.[k]))?fields.reduce((a,k)=>a+row[k],0):null;}
function compare(contract,schedule,primary,espn,now){
  const cutoff=Math.min(now,iso(contract.start)),stat=contract.stat,club=team(contract.team),pid=clean(contract.playerId);
  const base={player:contract.player,team:club,stat,line:contract.line,pfr:null,pfr_status:"permission_required",espn:null,nflverse:null,matched_games:0,espn_games:0,nflverse_games:0,espn_observed_total:null,nflverse_observed_total:null,mismatches:[],prior_team_games:0,hit_rate:null,status:"unavailable"};
  if(!pid||!club||!num(cutoff)||!targets[stat]||schedule?.season!==2026||!num(contract.line))return base;
  const finals=new Set((schedule.games||[]).filter(g=>g.status==="final"&&iso(g.kickoff_utc)<cutoff&&g.game_id).map(g=>g.game_id));
  const collect=(games,requireEspn)=>{const found=new Map(),old=new Set(),duplicates=new Set();
    for(const g of games||[]){
      if(!finals.has(g.game_id)||requireEspn&&(g.verified_final!==true||g.source!=="ESPN_COMPLETED_EXPLICIT_STATS"||!(iso(g.fetched_at)<=now)))continue;
      const rows=(g.players||[]).filter(p=>p.player_id===pid);
      if(rows.length!==1){if(rows.length>1)duplicates.add(g.game_id);continue;}
      const p=rows[0];if(team(p.team)!==club){old.add(g.game_id);continue;}
      const v=value(p,stat);if(v===null)continue;
      if(found.has(g.game_id))duplicates.add(g.game_id);else found.set(g.game_id,v);
    }
    for(const id of duplicates)found.delete(id);
    return {found,old};
  };
  const a=collect(primary,false),b=collect(espn,true);
  base.prior_team_games=new Set([...a.old,...b.old]).size;
  base.nflverse_games=a.found.size;base.espn_games=b.found.size;
  for(const [label,data] of [["nflverse_observed_total",a.found],["espn_observed_total",b.found]])if(data.size)base[label]=[...data.values()].reduce((s,v)=>s+v,0);
  const matched=[...a.found].filter(([id])=>b.found.has(id));
  const threshold=stat.endsWith("_YDS")?5:0;
  base.matched_games=matched.length;
  if(matched.length){
    base.nflverse=matched.reduce((s,[,v])=>s+v,0);
    base.espn=matched.reduce((s,[id])=>s+b.found.get(id),0);
    base.mismatches=matched.filter(([id,v])=>Math.abs(v-b.found.get(id))>threshold).map(([game_id,nflverse])=>({game_id,nflverse,espn:b.found.get(game_id)}));
    if(Math.abs(base.nflverse-base.espn)>threshold)base.aggregate_mismatch=true;
  }
  const stats=[...a.found.values()];if(stats.length)base.hit_rate={games:stats.length,over:stats.filter(v=>v>contract.line).length,under:stats.filter(v=>v<contract.line).length,push:stats.filter(v=>v===contract.line).length,scope:"current_team_only_nflverse_observed_games"};
  base.status=base.mismatches.length||base.aggregate_mismatch?"mismatch":matched.length&&matched.length===a.found.size&&matched.length===b.found.size?"paired_observed_games":matched.length?"partial_overlap":"single_or_missing";
  return base;
}
function exposure(bankroll,already,stake){
  if(![bankroll,already,stake].every(v=>num(v)&&v>=0)||bankroll<=0)return {status:"unknown",limit:null,remaining:null};
  const limit=Math.floor(bankroll*2)/100;
  return {status:already+stake<=limit+1e-9?"within_limit":"over_limit",limit,remaining:Math.max(0,limit-already),after:already+stake};
}
const requiredContext=["official_inactives","offensive_line","defensive_injuries","skill_usage","quarterback","roster","home_away","defensive_matchup","turnover_risk","special_teams","recent_form","line_moves"];
function checklist(c,leg,now){
  const issues=[],weather=c?.weather;
  const fresh=(x,maxAge)=>x&&clean(x.source)&&num(iso(x.observed_at))&&iso(x.observed_at)<=now&&now-iso(x.observed_at)<=maxAge;
  for(const key of requiredContext){
    const x=c?.[key];if(!fresh(x,key==="line_moves"?15*60000:6*3600000)||!["clear","risk"].includes(x.status))issues.push(key+": unavailable or stale");
    else if(x.status==="risk")issues.push(key+": risk");
  }
  if(!fresh(weather,6*3600000)||weather.game_id!==leg.game_id||!["dome","closed","outdoors","open"].includes(weather.roof))issues.push("stadium weather: unknown");
  else if(!["dome","closed"].includes(weather.roof)){
    if(!num(weather.wind_mph)||!num(weather.temp_f)||typeof weather.rain!=="boolean"||!(iso(weather.valid_from)<=iso(leg.start)&&iso(leg.start)<iso(weather.valid_until)))issues.push("kickoff weather: incomplete");
    else if(weather.rain||weather.wind_mph>15)issues.push("weather risk: review passing/receiving ceilings and low-total sides");
  }
  if(leg.kind==="rushing_yards"&&/^\s*josh jacobs\s*$/i.test(leg.player||""))issues.push("excluded player rushing market");
  if(leg.kind==="rushing_yards"&&leg.floor_verified!==true)issues.push("rushing floor unverified");
  return issues;
}
/* Imported quote scenarios, never a trade or recommendation. User imports
 * source-bound prices and contextual receipts; manual evidence isn't certified. */
function marketReview(input,now){
  const rows=Array.isArray(input?.legs)?input.legs:[],kind=input?.type,issues=[],out=[];
  if(!["separate","combo","sportsbook_sgp"].includes(kind)||!rows.length)return {status:"review",issues:["Choose separate positions or a quoted combo."],rows:[]};
  let stake=0;const keys=new Set(),games=new Set();
  for(const leg of rows){
    const p=leg.price,amount=leg.stake,contract=clean(leg.contract_id);
    if(!contract||keys.has(contract))issues.push("Missing or duplicate exact contract");
    keys.add(contract);
    if(!clean(leg.game_id)||!(iso(leg.start)>now))issues.push("Game identity/kickoff missing or started");
    if(!["full_game","first_half","second_half"].includes(leg.period))issues.push("Unsupported quarter or period");
    if(leg.kind==="anytime_td")issues.push("Anytime TD excluded from standard review");
    if(["team_total","moneyline"].includes(leg.kind)&&leg.period!=="full_game")issues.push("Half team total or moneyline excluded");
    if(leg.kind==="spread"&&(!clean(leg.spread_team)||!num(leg.spread_margin)||!["Yes","No"].includes(leg.outcome)))issues.push("Spread needs Team to win by X — Yes/No");
    if(kind!=="separate"&&num(p)&&p>=.8&&input.longshot!==true)issues.push("80¢+ padding leg");
    if(!num(p)||p<=0||p>=1||!(iso(leg.observed_at)<=now)||now-iso(leg.observed_at)>120000||!clean(leg.quote_source))issues.push("Price missing or stale");
    if(kind==="separate"){
      if(!num(amount)||amount<=0)issues.push("Invalid separate position amount");else stake+=amount;
      if(!num(leg.ask_size)||!num(p)||!num(amount)||leg.ask_size*p+1e-9<amount)issues.push("Insufficient quoted liquidity");
    }else{
      if(games.has(leg.game_id))issues.push("Shared game: joint probability needs validation");
      games.add(leg.game_id);
    }
    // Imported estimates are not calibrated model receipts. Never use them
    // as a qualified edge or imply positive expected value.
    if(["moneyline","spread"].includes(leg.kind))issues.push("Side requires a validated price edge from existing model");
    issues.push(...checklist(input.context?.[leg.game_id],leg,now).map(x=>(leg.player||leg.game_id)+": "+x));
    const decimal=num(p)&&p>0&&p<1?1/p:null;
    out.push({player:leg.player||"",team:leg.team||"",prop:leg.kind==="spread"&&clean(leg.spread_team)?leg.spread_team+" to win by "+leg.spread_margin+" — "+leg.outcome:leg.kind||"",line:leg.line??null,price:num(p)?p:null,decimal,implied:num(p)?p:null,stake:kind==="separate"&&num(amount)?amount:null,payout:kind==="separate"&&decimal&&num(amount)?amount*decimal:null});
  }
  if(kind!=="separate"){
    if(rows.length<2)issues.push("A combo requires at least two legs");
    if(input.longshot!==true&&rows.filter(x=>x.kind==="game_total").length>1)issues.push("At most one game total");
    if(!num(input.stake)||input.stake<=0)issues.push("Invalid combo amount");else stake=input.stake;
    if(!num(input.combo_decimal)||input.combo_decimal<=1||!clean(input.combo_quote_id)||!(iso(input.combo_observed_at)<=now)||now-iso(input.combo_observed_at)>120000)issues.push("Actual fresh combo/SGP quote required");
    else if(input.longshot!==true&&input.combo_decimal<3)issues.push("Below standard 3x gross return threshold");
  }
  const risk=exposure(input.bankroll,input.already_at_risk,stake);
  if(risk.status!=="within_limit")issues.push("Daily exposure "+risk.status);
  // No automatic recommendation, payout eligibility, or cash-out assurance.
  return {status:"hypothetical_review_only",issues:[...new Set(issues)],rows:out,risk,combo_return:kind!=="separate"&&num(input.combo_decimal)&&num(input.stake)?input.combo_decimal*input.stake:null,weakest_leg:null,notes:["Gross returns before fees; executable fill and settlement not guaranteed.","Fair odds and weakest leg unavailable without calibrated exact-market forecasts and joint evidence."]};
}
// The historical reader is deliberately independent of the private projection
// board. An old or absent forecast cannot stop retrospective source review.
function captureHealth(manifest,now){
  const stamp=iso(manifest?.captured_at);
  if(manifest?.season!==2026||!num(stamp)||stamp>now||!Number.isInteger(manifest?.rows)||manifest.rows<=0)
    return {status:"unavailable",age_hours:null,captured_at:null};
  const hours=(now-stamp)/3600000;
  return {status:hours>36?"stale":"observed",age_hours:hours,captured_at:manifest.captured_at};
}
async function loadReviewContext(fetcher,now){
  const path="../nfl/data/",get=async p=>{try{const r=await fetcher(path+p,{cache:"no-cache",signal:AbortSignal.timeout(10000)});return r.ok?await r.json():null;}catch{return null;}};
  const [schedule,manifest,espn,review,capture]=await Promise.all([get("schedule_2026.json"),get("boxscores/manifest.json"),get("boxscores/espn_verified_finals.json"),get("boxscores/espn_review_finals.json"),get("latest_2026.json")]);
  const health=captureHealth(capture,now);
  if(schedule?.season!==2026||!Array.isArray(schedule.games))return {schedule:null,source:[],espn:[],health};
  const known=new Set(manifest?.season===2026&&Array.isArray(manifest.game_ids)?manifest.game_ids:[]);
  const finals=new Map(schedule.games.filter(g=>g.status==="final"&&iso(g.kickoff_utc)<now&&g.game_id).map(g=>[g.game_id,g]));
  const weeks=[...new Set([...finals.values()].filter(g=>known.has(g.game_id)&&Number.isInteger(g.week)&&g.week>=1&&g.week<=18).map(g=>g.week))];
  const files=await Promise.all(weeks.map(w=>get("boxscores/week_"+String(w).padStart(2,"0")+".json")));
  const source=files.flatMap((f,i)=>f?.season===2026&&f.week===weeks[i]&&Array.isArray(f.games)?f.games.filter(g=>known.has(g.game_id)&&finals.get(g.game_id)?.week===weeks[i]):[]);
  const es=new Map();for(const archive of [review,espn])if(archive?.season===2026&&Array.isArray(archive.games))for(const g of archive.games)if(finals.has(g.game_id))es.set(g.game_id,g);
  return {schedule,source,espn:[...es.values()],health};
}
function findHistoricalPlayer(context,query,club,stat,line,now){
  const q=clean(query).toLowerCase(),t=team(club);
  if(!q||!/^[A-Z]{2,3}$/.test(t)||!targets[stat]||!num(line)||line<0)
    return {status:"invalid_input"};
  const matches=new Map();
  const finals=new Set((context.schedule?.games||[]).filter(g=>g.status==="final"&&iso(g.kickoff_utc)<now).map(g=>g.game_id));
  for(const g of [...(context.source||[]),...(context.espn||[])]){
    if(!finals.has(g.game_id))continue;
    for(const p of g.players||[]){
      const name=clean(p.player),id=clean(p.player_id);
      if(team(p.team)!==t||!id||!name||(q!==name.toLowerCase()&&q!==id.toLowerCase()))continue;
      matches.set(id,name);
    }
  }
  if(matches.size!==1)return {status:matches.size?"ambiguous_player":"no_observed_player"};
  const [playerId,player]=matches.entries().next().value;
  return {status:"history_only",contract:{playerId,player,team:t,stat,line,start:new Date(now).toISOString()}};
}
async function loadDraft(contracts,fetcher,now){
  const x=await loadReviewContext(fetcher,now);
  return contracts.map(c=>compare(c,x.schedule,x.source,x.espn,now));
}
/* Public GET-only diagnostics. Never sign, place, or request an RFQ. */
async function weatherReceipt(fetcher,lat,lon,start,now=Date.now()){
 if(!num(lat)||!num(lon)||Math.abs(lat)>90||Math.abs(lon)>180||!(iso(start)>now))throw Error("Valid stadium coordinates and future kickoff required");
 const get=async url=>{const parsed=new URL(url);if(parsed.origin!=="https://api.weather.gov")throw Error("Unexpected weather origin");const r=await fetcher(url,{headers:{Accept:"application/geo+json"},cache:"no-cache"});if(!r.ok)throw Error("Weather HTTP "+r.status);return r.json();};
 const point=await get("https://api.weather.gov/points/"+lat.toFixed(4)+","+lon.toFixed(4));
 const forecast=await get(point.properties?.forecastHourly||"");
 const periods=(forecast.properties?.periods||[]).filter(p=>iso(p.startTime)<iso(start)+3*3600000&&iso(p.endTime)>iso(start)).sort((a,b)=>iso(a.startTime)-iso(b.startTime));
 const winds=periods.map(p=>{const m=String(p.windSpeed||"").match(/\d+(?:\.\d+)?/g);return m&&/mph/i.test(p.windSpeed)?Math.max(...m.map(Number)):null;});
 if(!periods.length||iso(periods[0].startTime)>iso(start)||iso(periods.at(-1).endTime)<iso(start)+3*3600000||periods.some((p,i)=>i&&iso(p.startTime)!==iso(periods[i-1].endTime))||!periods.every(p=>p.temperatureUnit==="F"&&num(p.temperature)&&clean(p.shortForecast))||winds.some(v=>v===null))throw Error("Incomplete kickoff forecast window");
 return {source:"NWS hourly forecast; user-supplied coordinates",observed_at:new Date(now).toISOString(),valid_from:periods[0].startTime,valid_until:periods.at(-1).endTime,wind_mph:Math.max(...winds),temp_f:Math.min(...periods.map(p=>p.temperature)),rain:periods.some(p=>/\b(?:rain|showers?|thunderstorms?)\b/i.test(p.shortForecast)),forecast:periods.map(p=>p.shortForecast),latitude:lat,longitude:lon,venue_verified:false};
}
async function bookReceipt(fetcher,token,now=Date.now()){
 if(!/^(?:\d{1,100}|0x[0-9a-f]{1,100})$/i.test(token))throw Error("Exact public outcome token ID required");
 const r=await fetcher("https://clob.polymarket.com/book?token_id="+encodeURIComponent(token),{cache:"no-cache"});
 if(!r.ok)throw Error("Public order book HTTP "+r.status);
 const x=await r.json();
 if(String(x.asset_id)!==token||!clean(x.market))throw Error("Order-book identity mismatch");
 const stamp=Number(x.timestamp),ms=stamp<1e12?stamp*1000:stamp;
 if(!num(ms)||ms>now+5000||now-ms>120000)throw Error("Stale order book");
 const levels=rows=>(Array.isArray(rows)?rows:[]).map(v=>({price:Number(v.price),size:Number(v.size)})).filter(v=>num(v.price)&&v.price>0&&v.price<1&&num(v.size)&&v.size>0);
 const asks=levels(x.asks).sort((a,b)=>a.price-b.price),bids=levels(x.bids).sort((a,b)=>b.price-a.price);
 return {source:"Polymarket public CLOB",observed_at:new Date(ms).toISOString(),token_id:token,condition_id:x.market,best_ask:asks[0]||null,best_bid:bids[0]||null,asks,bids,contract_verified:false,fees_verified:false};
}

function mount(host,snapshot,analyze){
  if(!root.document||!host||host.querySelector("[data-nfl-review]"))return;
  const d=root.document,el=(tag,txt)=>{const n=d.createElement(tag);if(txt!==undefined)n.textContent=txt;return n;};
  const panel=el("details");panel.dataset.nflReview="1";panel.className="nfl-review-panel";
  const title=el("summary","NFL pregame verification & risk");panel.append(title);
  const body=el("div");body.className="slip-builder-detail-content";
  const button=el("button","Check selected NFL props");button.type="button";button.className="slip-builder-browse";
  const status=el("p","Select NFL props in the existing slip. Review is on demand.");status.setAttribute("aria-live","polite");
  const table=el("table"),head=el("thead"),tr=el("tr");for(const label of ["Player / team / stat","PFR","ESPN","nflverse","Coverage / mismatch"])tr.append(el("th",label));head.append(tr);const tb=el("tbody");table.append(head,tb);
  table.hidden=true;
  const explain=el("p","Totals use paired observed games only; not full-season totals. PFR requires authorized use. The ESPN archive is partial. Missing data never counts as zero.");
  const health=el("p","Prediction freshness: not checked. History is not a model forecast.");
  const freshness=x=>{health.textContent=x.status==="unavailable"?"Prediction board unavailable. Historical review only.": "Published prediction board: "+x.age_hours.toFixed(1)+" hours old"+(x.status==="stale"?"; STALE — historical review only.":"; observed timestamp, not qualification.");};
  const renderRows=rows=>{
    tb.replaceChildren();
    for(const r of rows){const row=el("tr");for(const text of [r.player+" / "+r.team+" / "+r.stat,"Unavailable (permission)",r.espn===null?(r.espn_observed_total===null?"—":r.espn_observed_total+" ("+r.espn_games+" observed, unpaired)"):String(r.espn),r.nflverse===null?(r.nflverse_observed_total===null?"—":r.nflverse_observed_total+" ("+r.nflverse_games+" observed, unpaired)"):String(r.nflverse),r.status+" · "+r.matched_games+" paired · "+r.prior_team_games+" former-team games excluded"+(r.hit_rate?" · "+r.hit_rate.over+"O/"+r.hit_rate.under+"U/"+r.hit_rate.push+"P in "+r.hit_rate.games+" selected-team games":"")])row.append(el("td",text));tb.append(row);}
    table.hidden=false;
  };
  const manual=el("details"),manualTitle=el("summary","Historical lookup (no prediction required)");
  const player=el("input"),club=el("input"),stat=el("select"),line=el("input"),go=el("button","Review published history");
  player.placeholder="Exact player name or GSIS ID";club.placeholder="Team abbreviation";line.type="number";line.min="0";line.step=".5";line.placeholder="Historical reference line";
  for(const [n,label] of [[player,"Player name or GSIS ID"],[club,"Team abbreviation"],[stat,"Stat type"],[line,"Historical reference line"]])n.setAttribute("aria-label",label);
  for(const name of Object.keys(targets)){const o=el("option",name);o.value=name;stat.append(o);}stat.value="REC_YDS";
  go.type="button";go.className="slip-builder-browse";
  go.addEventListener("click",async()=>{
    if(!line.value.trim()){status.textContent="Enter a reference line.";return;}
    const args=[player.value,club.value,stat.value,Number(line.value)],now=Date.now();
    go.disabled=true;button.disabled=true;table.hidden=true;status.textContent="Checking historical sources…";
    try{
      const x=await loadReviewContext(root.fetch.bind(root),now);freshness(x.health);
      const found=findHistoricalPlayer(x,...args,now);
      if(found.status!=="history_only"){status.textContent="Historical lookup: "+found.status.replaceAll("_"," ")+". No match guessed.";return;}
      renderRows([compare(found.contract,x.schedule,x.source,x.espn,now)]);
      status.textContent="Historical selected-team observations only. Current roster, live line and forecast not verified.";
    }catch{status.textContent="Historical review unavailable."; }finally{go.disabled=false;button.disabled=false;}
  });
  manual.append(manualTitle,el("p","Works without a current prop board. Enter the team you want to review; the source does not establish the current roster."),player,club,stat,line,go);

  button.addEventListener("click",async()=>{
    const analysis=analyze(),contracts=(analysis?.legs||[]).map(x=>x.contract).filter(c=>c.league==="NFL");
    if(!contracts.length){status.textContent="No NFL selections.";table.hidden=true;return;}
    const key=JSON.stringify(contracts.map(c=>c.key));button.disabled=true;status.textContent="Checking published data…";table.hidden=true;
    try{
      const now=Date.now(),x=await loadReviewContext(root.fetch.bind(root),now);freshness(x.health);
      if(JSON.stringify((analyze()?.legs||[]).map(c=>c.contract).filter(c=>c.league==="NFL").map(c=>c.key))!==key){status.textContent="Selections changed; check again.";return;}
      renderRows(contracts.map(c=>compare(c,x.schedule,x.source,x.espn,now)));
      status.textContent="Published-source review complete. No new market or wagering calls.";
    }catch{status.textContent="Review unavailable; do not assume verification.";}finally{button.disabled=false;}
  });
  const bank=el("input"),used=el("input");for(const n of [bank,used]){n.type="number";n.min="0";n.step=".01";n.inputMode="decimal";}
  const l1=el("label","Bankroll ($, local input)"),l2=el("label","Already at risk today ($)");l1.append(bank);l2.append(used);
  const risk=el("p","Enter current exposure and bankroll to check the 2% daily cap.");
  const check=el("button","Check 2% cap against draft");check.type="button";check.className="slip-builder-browse";
  check.addEventListener("click",()=>{const v=n=>n.value.trim()?Number(n.value):null,r=exposure(v(bank),v(used),snapshot()?.stake);risk.textContent=r.status==="unknown"?"Enter valid bankroll, total risk and draft amount.":r.status.replaceAll("_"," ")+" · cap $"+r.limit.toFixed(2)+" · remaining before draft $"+r.remaining.toFixed(2);});
  const quotes=el("details"),qsum=el("summary","Separate positions / quoted combo review"),input=el("textarea"),run=el("button","Review imported quote JSON"),result=el("pre");input.rows=4;input.setAttribute("aria-label","Read-only quote and context JSON");input.placeholder='{"type":"separate","legs":[],"context":{}}';run.type="button";run.className="slip-builder-browse";
  run.addEventListener("click",()=>{try{const x=JSON.parse(input.value);if(bank.value.trim())x.bankroll=Number(bank.value);if(used.value.trim())x.already_at_risk=Number(used.value);const a=marketReview(x,Date.now());result.textContent=["Hypothetical only",...(a.issues||[]),"Player | Team | Prop | Line | Price | Payout | Stake",...(a.rows||[]).map(r=>[r.player,r.team,r.prop,r.line??"—",r.price??"—",r.payout===null?"—":r.payout.toFixed(2),r.stake??"—"].join(" | ")),...(a.notes||[])].join("\n");}catch{result.textContent="Invalid JSON; no quote evaluated.";}});
  quotes.append(qsum,el("p","Import exact quotes and timestamped context. Missing checks remain unresolved; no account connection or order placement."),input,run,result);
  const sources=el("details"),ss=el("summary","Public source diagnostics"),sourceOut=el("pre");
  const token=el("input"),book=el("button","Read public order book");token.placeholder="Exact outcome token ID";token.setAttribute("aria-label","Outcome token ID");
  const lat=el("input"),lon=el("input"),game=el("input"),weather=el("button","Read kickoff weather");
  lat.placeholder="Stadium latitude";lon.placeholder="Stadium longitude";game.placeholder="Kickoff ISO with timezone";for(const [n,label] of [[lat,"Stadium latitude"],[lon,"Stadium longitude"],[game,"Kickoff timestamp"]])n.setAttribute("aria-label",label);
  for(const b of [book,weather]){b.type="button";b.className="slip-builder-browse";}
  const read=async(b,fn)=>{b.disabled=true;sourceOut.textContent="Reading public source…";try{sourceOut.textContent=JSON.stringify(await fn(),null,2);}catch(e){sourceOut.textContent=String(e.message||e)+"; source not verified.";}finally{b.disabled=false;}};
  book.addEventListener("click",()=>read(book,()=>bookReceipt(root.fetch.bind(root),token.value.trim())));
  weather.addEventListener("click",()=>read(weather,()=>weatherReceipt(root.fetch.bind(root),lat.value.trim()?Number(lat.value):null,lon.value.trim()?Number(lon.value):null,game.value.trim())));
  sources.append(ss,el("p","Read-only, manual exact token / venue input. Verify contract, venue and roof independently. No account or order submission."),token,book,lat,lon,game,weather,sourceOut);

  body.append(button,manual,status,health,table,explain,l1,l2,check,risk,quotes,sources);panel.append(body);host.append(panel);
}
const api={compare,exposure,checklist,marketReview,captureHealth,loadReviewContext,findHistoricalPlayer,loadDraft,weatherReceipt,bookReceipt,mount};
if(typeof module==="object"&&module.exports)module.exports=api;
root.DamesNFLReview=api;
})(typeof window!=="undefined"?window:globalThis);
