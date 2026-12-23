/* Free browser-direct ESPN observations. Snapshots remain the fallback.
   Never alter frozen lines, predictions, or final grades. */
(function(root){
"use strict";
const BASE="https://site.api.espn.com/apis/site/v2/sports/basketball/nba";
const STATUS="OBSERVED_ESPN_LIVE_BOX_SCORES_BROWSER_DIRECT";
const SOURCE="ESPN direct (browser)";
const stamp=v=>{const n=Date.parse(v);return Number.isFinite(n)?n:NaN};
const num=v=>{if(v===null||v===undefined||v==="")return null;const n=Number(v);return Number.isFinite(n)?n:null};
function etDate(ms){
 const p=new Intl.DateTimeFormat("en-US",{timeZone:"America/New_York",year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",hourCycle:"h23"}).formatToParts(new Date(ms));
 const v=k=>p.find(x=>x.type===k)?.value;
 return {ymd:v("year")+v("month")+v("day"),iso:v("year")+"-"+v("month")+"-"+v("day"),hour:Number(v("hour"))};
}
function matchup(competitors){
 if(!Array.isArray(competitors))return null;
 const side={};for(const c of competitors)side[c?.homeAway]=c?.team?.displayName;
 return side.away&&side.home?side.away+" @ "+side.home:null;
}
function scoresOf(competitors){
 const side={};for(const c of competitors||[])side[c?.homeAway]=num(c?.score);
 return {away:side.away??null,home:side.home??null};
}
function playerRows(summary){
 const rows=[];
 for(const group of summary?.boxscore?.players||[]){
  const team=group?.team?.abbreviation;if(!team)continue;
  for(const block of group.statistics||[]){
   const labels=(block.labels||block.names||[]).map(x=>String(x).toUpperCase());
   const ix=k=>labels.indexOf(k);
   if(ix("PTS")<0||ix("REB")<0||ix("AST")<0)continue;
   for(const a of block.athletes||[]){
    if(a?.didNotPlay||a?.didNotDress)continue;
    const name=a?.athlete?.displayName,values=a?.stats;
    if(!name||!Array.isArray(values))continue;
    const [PTS,REB,AST]=["PTS","REB","AST"].map(k=>num(values[ix(k)]));
    if(PTS===null||REB===null||AST===null)continue;
    rows.push({player_id:String(a.athlete.id||""),player:name,team,position:a.athlete.position?.abbreviation||"",PTS,REB,AST,PRA:PTS+REB+AST});
   }
  }
 }
 return rows;
}
// Quote display only: use the two pregame sides in the existing ESPN response.
function pregameMoneyline(event, nowMs){
 const comp=event?.competitions?.[0],status=event?.status?.type,id=String(event?.id||"");
 const start=stamp(event?.date),game=matchup(comp?.competitors);
 if(status?.state!=="pre"||status?.completed||status?.name!=="STATUS_SCHEDULED"||
    !/^\d+$/.test(id)||!game||!Number.isFinite(start)||start<=nowMs) return null;
 const away=comp.competitors.find(x=>x.homeAway==="away"),home=comp.competitors.find(x=>x.homeAway==="home");
 if(!away?.team?.id||!home?.team?.id||away.team.id===home.team.id)return null;
 const fmt=v=>{
  const s=typeof v==="number"&&Number.isInteger(v)&&v>0?"+"+v:String(v??"");return /^[+-][1-9]\d{2,4}$/.test(s)?s:null;
 };
 for(const quote of Array.isArray(comp.odds)?comp.odds:[]){
  if(String(quote?.provider?.id)!=="100"||quote.provider.name!=="DraftKings"||
     String(quote.awayTeamOdds?.team?.id)!==String(away.team.id)||
     String(quote.homeTeamOdds?.team?.id)!==String(home.team.id))continue;
  const a=fmt(quote.moneyline?.away?.close?.odds)??fmt(quote.awayTeamOdds.moneyLine);
  const h=fmt(quote.moneyline?.home?.close?.odds)??fmt(quote.homeTeamOdds.moneyLine);
  const total=typeof quote.overUnder==="number"&&quote.overUnder>0&&quote.overUnder<=400?quote.overUnder:null;
  // Expand the quoted favorite spread to both sides only if its abbreviation
  // and exact numeric line agree with this same matched book record.
  const detail=typeof quote.details==="string"?quote.details.match(/^([A-Z]{2,4}) (-\d{1,2}(?:\.\d+)?)$/):null;
  const fav=detail?.[1],line=Number(detail?.[2]),awayCode=away.team.abbreviation,homeCode=home.team.abbreviation;
  const hasSpread=!!fav&&awayCode!==homeCode&&(fav===awayCode||fav===homeCode)&&quote.spread===line;
  const spread=hasSpread?{away:fav===awayCode?line:-line,home:fav===homeCode?line:-line}:null;
  if((a&&h)||spread||total!==null)return {id,game,start:event.date,away:a&&h?a:null,home:a&&h?h:null,
   ...(spread?{spread}:{}),...(total!==null?{total}:{}),book:"DraftKings",observed_at:new Date(nowMs).toISOString()};
 }
 return null;
}
function moneylineForGame(quotes,scheduled,score,nowMs=Date.now()){
 const start=stamp(scheduled?.start);
 if(score||!Number.isFinite(start)||start<=nowMs||!Array.isArray(quotes))return null;
 const quote=quotes.find(q=>q.id===String(scheduled.id)&&q.game===scheduled.game&&
  Math.abs(stamp(q.start)-start)<=60000&&stamp(q.start)>nowMs&&
  stamp(q.observed_at)<=nowMs&&nowMs-stamp(q.observed_at)<120000);
 return quote||null;
}
function build(nowMs,events,summaries){
 const iso=new Date(nowMs).toISOString();
 const feed={status:STATUS,captured_at:iso,source:SOURCE,games:[],errors:[],
  player_totals_are_observations:true,not_live_sportsbook_odds:true,not_ai_predictions:true};
 const board={status:"OBSERVED_ESPN_SCOREBOARD_BROWSER_DIRECT",is_live_score_source:true,
  generated_at:iso,source:SOURCE,games:[]};
 const pregameMoneylines=[],seen=new Set();
 for(const e of events||[]){
  const id=String(e?.id||""),st=e?.status?.type?.state;
  if(!/^\d+$/.test(id)||seen.has(id))continue;
  seen.add(id);
  const competitors=e.competitions?.[0]?.competitors,game=matchup(competitors);
  if(!game)continue;
  if(st==="in"||st==="post"){
   const score=scoresOf(competitors);
   if(score.away!==null&&score.home!==null)
    board.games.push({id,game,away_score:score.away,home_score:score.home,
      start:e.date,away_abbreviation:competitors.find(c=>c.homeAway==="away")?.team?.abbreviation,
      home_abbreviation:competitors.find(c=>c.homeAway==="home")?.team?.abbreviation,
      game_state:st,period:e.status?.period??null,short_detail:e.status?.type?.shortDetail||null});
  }
  // A fresh provider pregame observation remains authoritative even after
  // the advertised start time. Keep it status-only: no zero scores/stats.
  if(st==="pre"){
   const quote=pregameMoneyline(e,nowMs);if(quote)pregameMoneylines.push(quote);
   feed.games.push({game,event_id:id,state:"pre",period:0,
    shortDetail:e.status?.type?.shortDetail||"Scheduled · awaiting tipoff",
    player_rows:[],observed_at:iso,stale:false,source_label:SOURCE});
   continue;
  }
  if(st!=="in")continue;
  const summary=summaries?.[id];
  if(!summary){feed.errors.push({event_id:id,reason:"MISSING_SOURCE"});continue}
  if(matchup(summary?.header?.competitions?.[0]?.competitors)!==game){
   feed.errors.push({event_id:id,reason:"DIFFERENT_GAME"});continue;
  }
  const rows=playerRows(summary);
  if(!rows.length){feed.errors.push({event_id:id,reason:"NO_VERIFIED_STATS"});continue}
  // Player totals and timing must describe the same fetched summary, not an
  // older scoreboard request. Missing summary timing must suppress pace.
  const competition=summary.header.competitions[0];
  if((summary.header.id!=null&&String(summary.header.id)!==id)||
     (competition.id!=null&&String(competition.id)!==id)){
   feed.errors.push({event_id:id,reason:"DIFFERENT_EVENT"});continue;
  }
  const status=competition.status||{},summaryState=status.type?.state;
  if(summaryState&&summaryState!=="in"&&summaryState!=="post"){
   feed.errors.push({event_id:id,reason:"NON_LIVE_SUMMARY"});continue;
  }
  const score=scoresOf(competition.competitors);
  if(score.away!==null&&score.home!==null&&summaryState){
   const item=board.games.find(g=>g.id===id);
   if(item)Object.assign(item,{away_score:score.away,home_score:score.home,
    game_state:summaryState,period:status.period??null,short_detail:status.type?.shortDetail||null});
  }
  feed.games.push({game,event_id:id,state:summaryState||st,period:status.period??null,
   displayClock:status.displayClock??null,clock:status.clock??null,
   shortDetail:status.type?.shortDetail||"Live · clock unavailable",away_score:score.away,home_score:score.home,
   player_rows:rows,observed_at:iso,stale:false,source_label:SOURCE});
 }
 return {feed,board,pregameMoneylines};
}
async function getJSON(url,fetchImpl,timeoutMs){
 const controller=typeof AbortController==="function"?new AbortController():null;
 const timer=controller?setTimeout(()=>controller.abort(),timeoutMs):null;
 try{
  const result=await fetchImpl(url,{cache:"no-store",signal:controller?.signal});
  if(!result.ok)throw Error("HTTP "+result.status);
  const body=await result.json();
  if(!body||typeof body!=="object")throw Error("NOT_OBJECT");
  return body;
 }finally{if(timer)clearTimeout(timer)}
}
async function fetchNBA(opts={}){
 const fetchImpl=opts.fetch||root.fetch?.bind(root);
 if(!fetchImpl)return null;
 const now=opts.now??Date.now(),timeout=opts.timeoutMs||12000;
 const today=etDate(now),dates=[today.ymd];
 if(today.hour<6)dates.unshift(etDate(now-24*3600000).ymd);
 const all=[];
 for(const d of dates){
  try{
   const body=await getJSON(BASE+"/scoreboard?dates="+d+"&limit=100",fetchImpl,timeout);
   all.push(...(body.events||[]));
  }catch(e){
   if(d===today.ymd)return null;
  }
 }
 const events=[...new Map(all.filter(e=>e?.id).map(e=>[String(e.id),e])).values()];
 const inProgress=events.filter(e=>e?.status?.type?.state==="in"&&/^\d+$/.test(String(e.id)));
 const summaries={};
 await Promise.all(inProgress.map(async e=>{
  try{summaries[e.id]=await getJSON(BASE+"/summary?event="+e.id,fetchImpl,timeout)}
  catch(_){}
 }));
 return build(now,events,summaries);
}
function mergeFeeds(snapshot,direct,now=Date.now()){
 if(!direct)return snapshot;
 const byGame=new Map();
 const valid=(g,feed)=>g?.game&&Number.isFinite(stamp(g.observed_at||feed?.captured_at))&&
   now-stamp(g.observed_at||feed?.captured_at)>=-120000&&
   now-stamp(g.observed_at||feed?.captured_at)<20*60000;
 for(const feed of [snapshot,direct]){
  for(const g of feed?.games||[]){
   if(!valid(g,feed))continue;
   const observed=g.observed_at||feed.captured_at;
   const prev=byGame.get(g.game),oldTime=stamp(prev?.observed_at);
   const rows=Array.isArray(g.player_rows)?g.player_rows:[];
   if(!prev||(rows.length>0&&(!prev.player_rows?.length||stamp(observed)>oldTime))||
      (!rows.length&&!prev.player_rows?.length&&stamp(observed)>oldTime))
     byGame.set(g.game,{...g,observed_at:observed});
  }
 }
 const games=[...byGame.values()];
 return {status:games.length?STATUS:"UNAVAILABLE",captured_at:new Date(now).toISOString(),
  source:"Newest verified ESPN observations per game",games,
  errors:direct.errors||[],player_totals_are_observations:true};
}
function mergeScores(snapshot,direct,now=Date.now()){
 // Keep independently verified scores per game. An empty, older or failed
 // direct result cannot erase a still-current genuine source observation.
 const recentTime=when=>Number.isFinite(when)&&now-when>=-120000&&now-when<20*60000;
 const recent=feed=>feed?.is_live_score_source===true&&recentTime(stamp(feed.generated_at));
 const merged=new Map();
 for(const feed of [snapshot,direct]){
  if(!recent(feed))continue;
  for(const game of feed.games||[]){
   if(!game?.game||!["in","post"].includes(game.game_state)||
      num(game.away_score)===null||num(game.home_score)===null)continue;
   // Merging a refreshed game must not give another game a new observation time.
   const when=stamp(game.observed_at??feed.generated_at);
   if(!recentTime(when))continue;
   const prev=merged.get(game.game);
   if(!prev||when>prev.when)merged.set(game.game,{...game,when});
  }
 }
 if(!merged.size)return snapshot&&recent(snapshot)?snapshot:null;
 return {status:"OBSERVED_ESPN_SCOREBOARD_BROWSER_DIRECT",is_live_score_source:true,
  generated_at:new Date(Math.max(...[...merged.values()].map(v=>v.when))).toISOString(),
  source:"Newest verified scores per game",
  games:[...merged.values()].map(({when,...g})=>({...g,observed_at:new Date(when).toISOString()}))};
}
const nflTeam=v=>({WSH:'WAS',JAC:'JAX',LA:'LAR'}[String(v).toUpperCase()]||String(v).toUpperCase());
function nflSides(e){const out={};for(const c of e?.competitions?.[0]?.competitors||[])out[c.homeAway]=nflTeam(c.team?.abbreviation);return out}
function nflPlayers(summary,away,home){
 const rows=new Map(),maps={passing:{YDS:'PASS_YDS',TD:'PASS_TD',INT:'PASS_INT','C/ATT':'PASS_CMP_ATT'},rushing:{YDS:'RUSH_YDS',CAR:'RUSH_ATT',ATT:'RUSH_ATT',TD:'RUSH_TD'},receiving:{YDS:'REC_YDS',REC:'REC',TGTS:'TGT',TAR:'TGT',TD:'REC_TD'}};
 for(const side of summary?.boxscore?.players||[]){
  const team=nflTeam(side.team?.abbreviation);if(![away,home].includes(team))continue;
  for(const block of side.statistics||[]){const map=maps[block.name];if(!map)continue;
   for(const a of block.athletes||[]){if(a.didNotPlay||!a.athlete?.id||!a.athlete?.displayName)continue;
    const id=team+':'+a.athlete.id,row=rows.get(id)||{player:a.athlete.displayName,team,espn_id:String(a.athlete.id),stats:{}};
    (block.labels||[]).forEach((label,i)=>{const target=map[String(label).toUpperCase()],value=a.stats?.[i];if(!target)return;
     if(target==='PASS_CMP_ATT'){const parts=String(value).split('/');if(parts.length===2&&parts.every(x=>num(x)!==null)){row.stats.PASS_CMP=num(parts[0]);row.stats.PASS_ATT=num(parts[1])}}
     else if(num(value)!==null)row.stats[target]=num(value);
    });rows.set(id,row);
   }
  }
 }
 for(const r of rows.values()){for(const [key,a,b] of [['RUSH_REC_YDS','RUSH_YDS','REC_YDS'],['PASS_RUSH_YDS','PASS_YDS','RUSH_YDS'],['ANY_TD','RUSH_TD','REC_TD']])if(r.stats[a]!==undefined&&r.stats[b]!==undefined)r.stats[key]=r.stats[a]+r.stats[b]}
 return [...rows.values()];
}
async function fetchNFL(schedule,opts={}){
 const now=opts.now??Date.now(),fetchImpl=opts.fetch||root.fetch?.bind(root);if(!fetchImpl)return null;
 const iso=new Date(now).toISOString(),base='https://site.api.espn.com/apis/site/v2/sports/football/nfl';
 const games=(schedule?.games||[]).filter(g=>stamp(g.kickoff_utc)<=now+24*3600000&&stamp(g.kickoff_utc)>=now-20*3600000);
 if(!games.length)return null;
 const board=await getJSON(base+'/scoreboard',fetchImpl,opts.timeoutMs||12000);
 const scoreboard=[];
 const out=await Promise.all((board.events||[]).map(async e=>{
  const sides=nflSides(e),state=e.status?.type?.state;
  if(!['pre','in','post'].includes(state)||!/^\d+$/.test(String(e.id)))return null;
  const matches=games.filter(g=>nflTeam(g.away)===sides.away&&nflTeam(g.home)===sides.home&&Math.abs(stamp(g.kickoff_utc)-stamp(e.date))<=60000);
  if(matches.length!==1)return null;
  const g=matches[0],scores=scoresOf(e.competitions?.[0]?.competitors);
  if(state!=="pre"&&(scores.away===null||scores.home===null))return null;
  const quote=state==="pre"?pregameMoneyline(e,now):null;
  const game_id=g.game_id,baseRow={game_id,kickoff_utc:g.kickoff_utc,espn_event_id:String(e.id),status:state,status_text:e.status?.type?.shortDetail||state,period:e.status?.period,clock:e.status?.displayClock,away:sides.away,home:sides.home,
   away_score:state==="pre"?null:scores.away,home_score:state==="pre"?null:scores.home,observed_at:iso,
   moneyline:quote?{...quote,id:String(game_id),game:sides.away+" @ "+sides.home}:null};
  // A verified team score is independent of player-summary identity.
  scoreboard.push(baseRow);
  let players=[];
  if(state==='in'||state==='post')try{
   const s=await getJSON(base+'/summary?event='+e.id,fetchImpl,opts.timeoutMs||12000),ss=nflSides({competitions:s.header?.competitions});
   if(String(s.header?.id||s.header?.competitions?.[0]?.id)!==String(e.id)||ss.away!==sides.away||ss.home!==sides.home)return null;
   players=nflPlayers(s,sides.away,sides.home);
  }catch(_){return null; /* Keep the last verified player snapshot. */}
  return {...baseRow,players};
 }));
 const found=out.filter(Boolean);
 return scoreboard.length?{season:2026,status:'ok',source:'espn_browser_direct',checked_at:iso,games:found,scoreboard}:null;
}
const NBA_FULL_NAMES=Object.freeze({"Atlanta Hawks":"ATL","Boston Celtics":"BOS","Brooklyn Nets":"BKN","Charlotte Hornets":"CHA","Chicago Bulls":"CHI","Cleveland Cavaliers":"CLE","Dallas Mavericks":"DAL","Denver Nuggets":"DEN","Detroit Pistons":"DET","Golden State Warriors":"GSW","Houston Rockets":"HOU","Indiana Pacers":"IND","LA Clippers":"LAC","Los Angeles Clippers":"LAC","Los Angeles Lakers":"LAL","Memphis Grizzlies":"MEM","Miami Heat":"MIA","Milwaukee Bucks":"MIL","Minnesota Timberwolves":"MIN","New Orleans Pelicans":"NOP","New York Knicks":"NYK","Oklahoma City Thunder":"OKC","Orlando Magic":"ORL","Philadelphia 76ers":"PHI","Phoenix Suns":"PHX","Portland Trail Blazers":"POR","Sacramento Kings":"SAC","San Antonio Spurs":"SAS","Toronto Raptors":"TOR","Utah Jazz":"UTA","Washington Wizards":"WAS"});
function nbaScoreboardWithBoxCarry(board,feed,now=Date.now()){
 if(feed?.status!=="OBSERVED_ESPN_LIVE_BOX_SCORES_SERVER_FALLBACK"||!Array.isArray(feed.games))return board;
 const counts=new Map(),prior=etDate(now-24*3600000).iso;
 for(const g of feed.games){const id=String(g?.event_id??"");if(id)counts.set(id,(counts.get(id)||0)+1);}
 const rows=[];
 for(const g of feed.games){
  const id=String(g?.event_id??""),start=stamp(g?.start),at=stamp(g?.observed_at),sides=String(g?.game??"").split(" @ ");
  const away=NBA_FULL_NAMES[sides[0]],home=NBA_FULL_NAMES[sides[1]];
  const roster=new Set((Array.isArray(g?.player_rows)?g.player_rows:[]).map(p=>p.team));
  if(!/^\d+$/.test(id)||counts.get(id)!==1||g.stale===true||!["in","post"].includes(g.state)||
   g.source_url!==BASE+"/summary?event="+id||!Number.isFinite(start)||start>now||now-start>5*3600000||
   !Number.isFinite(at)||at<start||at<=now-20*60000||at>now+120000||etDate(start).iso!==prior||
   g.date_eastern!==prior||sides.length!==2||!away||!home||away===home||roster.size!==2||
   !roster.has(away)||!roster.has(home)||
   ![g.away_score,g.home_score].every(v=>Number.isInteger(v)&&v>=0&&v<=300))continue;
  rows.push({id,game:g.game,start:g.start,date_eastern:prior,away_abbreviation:away,home_abbreviation:home,
   observed_at:g.observed_at,away_score:g.away_score,home_score:g.home_score,
   game_state:g.state,period:g.period??null,short_detail:g.shortDetail??null});
 }
 if(!rows.length)return board;
 const captured=rows.reduce((max,g)=>Math.max(max,stamp(g.observed_at)),0);
 return mergeScores(board,{is_live_score_source:true,status:"OBSERVED_ESPN_NBA_SCORE_FROM_VERIFIED_BOX",
  generated_at:new Date(captured).toISOString(),games:rows},now);
}
function nbaScheduleWithScoreCarry(schedule,board,now=Date.now()){
 const games=Array.isArray(schedule?.games)?schedule.games:[];
 if(board?.is_live_score_source!==true||!Array.isArray(board.games))return schedule;
 const today=etDate(now).iso, prior=etDate(now-24*3600000).iso;
 const seen=new Map();
 for(const row of board.games){
  const id=String(row?.id??"");if(id)seen.set(id,(seen.get(id)||0)+1);
 }
 const carried=[];
 for(const row of board.games){
  const id=String(row?.id??""),start=stamp(row?.start),observed=stamp(row?.observed_at??board.generated_at);
  if(!/^\d+$/.test(id)||seen.get(id)!==1||!["in","post"].includes(row.game_state)||
   !Number.isFinite(start)||start>now||now-start>5*3600000||!Number.isFinite(observed)||
   observed<start||observed<=now-20*60000||observed>now+120000||etDate(start).iso!==prior||prior===today||
   ![row.away_score,row.home_score].every(v=>Number.isInteger(v)&&v>=0&&v<=300))continue;
  const sides=String(row.game??"").split(" @ ");
  const team=root.DamesPicksModel?.nbaTeam??(x=>String(x??"").toUpperCase());
  const away=team(row.away_abbreviation),home=team(row.home_abbreviation);
  if(sides.length!==2||sides.some(x=>!x)||!away||!home||away===home||
   games.some(g=>String(g.id)===id||g.game===row.game&&stamp(g.start)===start))continue;
  carried.push({id,game:row.game,start:row.start,date_eastern:prior,
   away:sides[0],home:sides[1],away_abbreviation:away,home_abbreviation:home});
 }
 return carried.length?{...schedule,dates_eastern:[...new Set([...(schedule?.dates_eastern??[]),prior])],games:[...games,...carried]}:schedule;
}

/* Official NBA liveData and the canonical schedule can use different event IDs.
   An ID mismatch alone never authorizes a join. Cross-namespace fallback
   requires the same unique full fixture, exact tip/date, ordered teams, and
   a fresh verified numeric score. Keep the canonical schedule ID unchanged. */
function nbaScoreForScheduleGame(board,game,now=Date.now()){
 if(board?.is_live_score_source!==true||!Array.isArray(board.games)||!game?.id||!game.game)return null;
 const generated=stamp(board.generated_at);
 if(!Number.isFinite(generated)||generated<=now-20*60000||generated>now+120000)return null;
 const rows=board.games.filter(s=>{
  const at=stamp(s?.observed_at??board.generated_at);
  return s?.game===game.game&&at>now-20*60000&&at<=now+120000;
 });
 const exact=rows.filter(s=>String(s.id)===String(game.id));
 if(exact.length)return exact.length===1?exact[0]:null;
 const team=root.DamesPicksModel?.nbaTeam??(v=>String(v??"").toUpperCase());
 const tip=stamp(game.start),away=team(game.away_abbreviation),home=team(game.home_abbreviation);
 if(!Number.isFinite(tip)||!game.date_eastern||!away||!home||away===home)return null;
 const matched=rows.filter(s=>/^00\d{8}$/.test(String(s.id??""))&&stamp(s.start)===tip&&
  s.date_eastern===game.date_eastern&&team(s.away_abbreviation)===away&&team(s.home_abbreviation)===home&&
  ["in","post"].includes(s.game_state)&&[s.away_score,s.home_score].every(v=>Number.isInteger(v)&&v>=0&&v<=300));
 return matched.length===1?matched[0]:null;
}
function newestGameScore(observations,now=Date.now()){
 const normalized=observations.filter(Boolean).map(o=>({...o,state:o.state==="in"?"live":o.state==="post"?"final":o.state}));
 const valid=normalized.filter(o=>["live","final"].includes(o.state)&&
  Number.isInteger(o.awayScore)&&o.awayScore>=0&&Number.isInteger(o.homeScore)&&o.homeScore>=0&&
  (o.state==="final"&&o.verifiedScheduleFinal===true||
   stamp(o.observedAt)>now-20*60000&&stamp(o.observedAt)<=now+120000));
 return valid.sort((a,b)=>Number(b.state==="final")-Number(a.state==="final")||
  (stamp(b.observedAt)||0)-(stamp(a.observedAt)||0))[0]||null;
}
function mergeNFL(snapshot,direct,now=Date.now()){
 const games=new Map();
 for(const feed of [snapshot,direct]){
  if(feed?.status!=='ok')continue;
  for(const g of feed.games||[]){const at=stamp(g.observed_at||feed.checked_at);
   if(!g.game_id||!Number.isFinite(at)||now-at< -120000||now-at>=20*60000)continue;
   const old=games.get(g.game_id);if(!old||at>stamp(old.observed_at))games.set(g.game_id,{...g,observed_at:new Date(at).toISOString()});
  }
 }
 if(!games.size)return snapshot||null;
 return {status:'ok',season:2026,source:'newest_verified_nfl_observations',checked_at:new Date(Math.max(...[...games.values()].map(g=>stamp(g.observed_at)))).toISOString(),games:[...games.values()]};
}

root.DamesPicksLive={fetchNFL,mergeNFL,newestGameScore,nbaScoreboardWithBoxCarry,nbaScheduleWithScoreCarry,nbaScoreForScheduleGame,nflPlayers,etDate,matchup,playerRows,build,fetchNBA,mergeFeeds,mergeScores,pregameMoneyline,moneylineForGame,STATUS};
})(typeof window!=="undefined"?window:globalThis);

/* Runtime execution identity: fail closed if any cached asset predates this release. */
globalThis.__damesRunningAssets=globalThis.__damesRunningAssets||Object.create(null);
globalThis.__damesRunningAssets["live_direct.js"]="dp-nba-nfl-only-20261214-r59";
