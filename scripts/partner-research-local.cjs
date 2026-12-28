/* Personal, foreground-only research. No trading, subscription creation,
 * private-data publishing, recurring requests or production model promotion. */
"use strict";
const research=require("../docs/dames-picks/partner-research.js");
const {readBytes}=require("./nfl_csv_storage.cjs");
const TYPES={
 NBA:{PTS:"player_points",REB:"player_rebounds",AST:"player_assists",PRA:"player_points_rebounds_assists",FG3M:"player_threes",PR:"player_points_rebounds",PA:"player_points_assists",RA:"player_rebounds_assists",STL:"player_steals",BLK:"player_blocks",TOV:"player_turnovers"},
 NFL:{PASS_YDS:"player_pass_yds",RUSH_YDS:"player_rush_yds",REC_YDS:"player_rec_yds",REC:"player_receptions",PASS_ATT:"player_pass_attempts",PASS_CMP:"player_pass_completions",PASS_TD:"player_pass_tds",PASS_INT:"player_interceptions_thrown",RUSH_ATT:"player_rush_attempts",RUSH_REC_YDS:"player_rush_rec_yds",PASS_RUSH_YDS:"player_pass_rush_yds",LONGEST_REC:"player_longest_reception",KICK_PTS:"player_kicking_points"}
};
const num=v=>typeof v==="number"&&Number.isFinite(v);
const str=v=>typeof v==="string"&&v.trim().length>0&&v.length<=300;
const time=v=>typeof v==="string"&&/(Z|[+-]\d\d:\d\d)$/.test(v)?Date.parse(v):NaN;
const validBoard=x=>x?.live===true&&Number.isSafeInteger(x.seq)&&x.seq>=0;
const keys=(r)=>JSON.stringify([r.league,r.game_id,r.player_id,r.team,time(r.start),r.stat]);
function eventMatch(event,map){
 return event?.league===map.league.toLowerCase()&&str(event.id)&&event.away?.id===map.provider_away&&event.home?.id===map.provider_home&&time(event.start)===time(map.start);
}
async function collectBestBook(map,request,books,clock=Date.now){
 if(!map||!Object.hasOwn(TYPES,map.league)||!["game_id","away","home","provider_away","provider_home","start"].every(k=>str(map[k]))||
   !num(time(map.start))||map.away===map.home||!Array.isArray(map.markets)||map.markets.length<1||map.markets.length>20||
   !Array.isArray(books)||!books.length||books.length>8||new Set(books).size!==books.length||books.some(b=>!/^[a-z0-9_]{1,24}$/.test(b)))throw Error("Invalid fixture, market mapping or book list");
 const unique=new Set(),mapping=map.markets;
 for(const p of mapping){
  if(!["player_id","player","team","provider_player_id","provider_player_name","provider_team","stat"].every(k=>str(p[k]))||
   !Object.hasOwn(TYPES[map.league],p.stat)||!num(p.line)||p.line<0||
   ({[map.away]:map.provider_away,[map.home]:map.provider_home})[p.team]!==p.provider_team)throw Error("Incomplete exact player mapping");
  const k=JSON.stringify([p.player_id,p.stat,p.line]);if(unique.has(k))throw Error("Duplicate requested line");unique.add(k);
 }
 const board=await request("/events?league="+map.league.toLowerCase());
 if(!validBoard(board)||!Array.isArray(board.events))throw Error("Provider board unavailable or stale");
 const matches=board.events.filter(e=>eventMatch(e,map));
 if(matches.length!==1)throw Error("No unique exact fixture");
 const event=matches[0],types=[...new Set(mapping.map(p=>TYPES[map.league][p.stat]))];
 const data=await request("/events/"+encodeURIComponent(event.id)+"/lines?types="+encodeURIComponent(types.join(","))+"&books="+encodeURIComponent(books.join(",")));
 const now=clock();
 if(!validBoard(data)||data.event?.id!==event.id||!eventMatch(data.event,map)||!Array.isArray(data.lines))throw Error("Event response identity or freshness mismatch");
 const records=[];
 for(const p of mapping){
  const exact=data.lines.filter(l=>l.event===event.id&&str(l.id)&&l.type===TYPES[map.league][p.stat]&&l.period==="full"&&l.line===p.line&&l.player?.id===p.provider_player_id&&l.player?.name===p.provider_player_name&&l.player?.team===p.provider_team);
  if(exact.length!==1)continue;
  const l=exact[0];if(!Array.isArray(l.prices))continue;
  const prices=l.prices.filter(q=>books.includes(q.book)).map(q=>({book:q.book,side:q.side,prob:q.prob,fee:q.fee??null,size:q.size??null}));
  if(!prices.length)continue;
  records.push({league:map.league,game_id:map.game_id,player_id:p.player_id,player:p.player,team:p.team,away:map.away,home:map.home,start:map.start,observed_at:new Date(now).toISOString(),stat:p.stat,line:p.line,period:"full",
   provider_line_id:l.id,provider_event_id:event.id,provider_player_id:p.provider_player_id,prices,...(p.official_game_id?{official_game_id:p.official_game_id}:{})});
 }
 const payload={schema:research.SCHEMA,source:"bestbook",authorized_local_use:true,records};
 research.normalize(payload,now);
 return payload;
}
function freeze(payload,now,hash){
 const normalized=research.normalize(payload,now);
 // Personal local timestamps are an integrity check, not provider attestation.
 if(normalized.records.some(r=>!(time(r.observed_at)<=now&&now<time(r.start))))throw Error("Only genuinely pregame imports can enter the frozen evaluation sample");
 const body={schema:"DAMES_PARTNER_FROZEN_V1",source:normalized.source,frozen_at:new Date(now).toISOString(),records:normalized.records};
 return {...body,sha256:hash(JSON.stringify(body))};
}
function validateFrozen(receipt,hash){
 const {sha256,...body}=receipt||{};
 if(body.schema!=="DAMES_PARTNER_FROZEN_V1"||!num(time(body.frozen_at))||sha256!==hash(JSON.stringify(body)))throw Error("Frozen receipt integrity mismatch");
 const normalized=research.normalize({schema:research.SCHEMA,source:body.source,authorized_local_use:true,records:body.records},time(body.frozen_at));
 if(normalized.records.some(r=>time(r.start)<=time(body.frozen_at)))throw Error("Postgame observation");
 return {...body,records:normalized.records};
}
// Compare against existing official-final rows only. The caller must obtain
// these from the existing trusted ledger, not from a vendor or a simulation.
function evaluate(receipts,finals,hash){
 const groups=new Map(),seen=new Set();
 const add=(r,stat,kind,a,b)=>{
  const g=JSON.stringify([r.source,r.league,stat,kind]);
  if(!groups.has(g))groups.set(g,{source:r.source,league:r.league,stat,metric:kind,n:0,games:new Set(),base:0,sourceError:0});
  const v=groups.get(g);v.n++;v.games.add(r.game_id);v.base+=a;v.sourceError+=b;
 };
 const pickFinal=(r,stat,exactLine)=>{
  const id=r.official_game_id||r.game_id;
  const rows=finals.filter(f=>f.verified_final===true&&f.league===r.league&&f.game_id===id&&f.player_id===r.player_id&&f.team===r.team&&
   time(f.start)===time(r.start)&&f.stat===stat&&(exactLine===null||f.line===exactLine)&&num(f.actual)&&num(f.projection)&&time(f.captured_at)<=time(r.observed_at)&&time(f.captured_at)<time(r.start));
  if(!rows.length)return null;
  const newest=Math.max(...rows.map(f=>time(f.captured_at)));
  const latest=rows.filter(f=>time(f.captured_at)===newest);
  return new Set(latest.map(f=>JSON.stringify([f.actual,f.projection,f.over_probability??null]))).size===1?latest[0]:null;
 };
 // Keep only the earliest frozen observation for each provider and exact
 // player/game/stat metric, so later repeated imports cannot inflate samples.
 const all=receipts.map(x=>validateFrozen(x,hash)).sort((a,b)=>time(a.frozen_at)-time(b.frozen_at));
 for(const bundle of all)for(const raw of bundle.records){
  const r={...raw,source:bundle.source};
  if(r.source==="sportsking"&&r.scenario!=="baseline")continue;
  const candidates=r.source==="courtai"?Object.entries(r.context.projections||{}):
   r.source==="sportsking"&&num(r.projection)?[[r.stat,r.projection]]:[];
  for(const [stat,projection] of candidates){
   const k=keys({...r,stat})+"|"+r.source+"|mae";if(seen.has(k))continue;
   const f=pickFinal(r,stat,r.source==="sportsking"?r.line:null);if(!f)continue;
   seen.add(k);add(r,stat,"MAE",Math.abs(f.projection-f.actual),Math.abs(projection-f.actual));
  }
  if(r.source==="courtai"||Math.abs(r.line%1)!==.5)continue;
  let chance=r.source==="sportsking"?r.over_probability:null;
  if(r.source==="bestbook"){const fair=research.noVig(r);if(fair.length>=3)chance=fair.reduce((s,q)=>s+q.over,0)/fair.length;}
  const f=pickFinal(r,r.stat,r.line);
  if(!f||!num(chance)||chance<0||chance>1||!num(f.over_probability)||f.over_probability<0||f.over_probability>1)continue;
  const k=keys(r)+"|"+r.source+"|brier|"+r.line;if(seen.has(k))continue;
  seen.add(k);const hit=Number(f.actual>r.line);
  add(r,r.stat,"Brier",(f.over_probability-hit)**2,(chance-hit)**2);
 }
 return {research_only:true,promoted:false,warning:"Local imports are not independently attested; no automatic model promotion. Shared games and book sources can be correlated.",groups:[...groups.values()].map(g=>({source:g.source,league:g.league,stat:g.stat,metric:g.metric,samples:g.n,games:g.games.size,baseline:g.base/g.n,candidate:g.sourceError/g.n,minimum_sample_met:g.n>=200&&g.games.size>=20}))};
}
function csv(text){
 const out=[];let row=[],field="",quoted=false;
 for(let i=0;i<text.length;i++){const c=text[i];
  if(quoted){if(c==='"'){if(text[i+1]==='"'){field+='"';i++;}else quoted=false;}else field+=c;}
  else if(c==='"'){if(field!=="")throw Error("Invalid CSV quote");quoted=true;}
  else if(c===","){row.push(field);field="";}
  else if(c==="\n"){row.push(field.replace(/\r$/,""));out.push(row);row=[];field="";}
  else field+=c;
 }
 if(quoted)throw Error("Unclosed CSV field");if(row.length||field){row.push(field);out.push(row);}
 const header=out.shift()||[];return out.filter(r=>r.length===header.length).map(r=>Object.fromEntries(header.map((k,i)=>[k,r[i]])));
}
function finalRows(root,fs,path){
 const read=f=>JSON.parse(fs.readFileSync(path.join(root,f),"utf8")),out=[];
 const n=x=>x===null||x===""||x===undefined?NaN:Number(x);
 const nba=read("docs/ai_forecast_actual_ledger.json");
 for(const r of nba.records||[]){
  if(r.status!=="GRADED"||r.final_source!=="NBA_CDN_FINAL"||!str(r.source_game_id)||!str(r.player_id))continue;
  out.push({verified_final:true,league:"NBA",game_id:r.source_game_id,player_id:r.player_id,team:r.team,start:r.start,stat:r.stat,line:num(r.line)?r.line:null,captured_at:r.captured_at,projection:r.projection,actual:r.actual});
 }
 const schedule=read("docs/nfl/data/schedule_2026.json");
 const games=new Map((schedule.games||[]).filter(g=>g.status==="final"&&num(g.home_score)&&num(g.away_score)).map(g=>[g.game_id,g]));
 for(const r of csv(readBytes(path.join(root,"docs/nfl/data/pp_graded_2026.csv")).toString("utf8"))){
  const g=games.get(r.game_id);if(!g||r.grade_status!=="graded"||r.odds_type!=="standard"||![g.home,g.away].includes(r.team))continue;
  const p=[n(r.p_more),n(r.p_less),n(r.p_push)],prob=p.every(x=>num(x)&&x>=0&&x<=1)&&Math.abs(p.reduce((a,b)=>a+b,0)-1)<1e-6?p[0]:null;
  out.push({verified_final:true,league:"NFL",game_id:r.game_id,player_id:r.player_id,team:r.team,start:g.kickoff_utc,stat:r.target,line:n(r.line),captured_at:r.captured_at,projection:n(r.proj),actual:n(r.actual),over_probability:prob});
 }
 return out;
}
async function main(args){
 const fs=require("node:fs"),path=require("node:path"),crypto=require("node:crypto");
 const root=path.resolve(__dirname,".."),local=path.join(root,"partner-research-local");
 const hash=s=>crypto.createHash("sha256").update(s).digest("hex");
 const read=f=>JSON.parse(fs.readFileSync(path.resolve(f),"utf8"));
 const write=(prefix,x)=>{
  fs.mkdirSync(local,{recursive:true,mode:0o700});
  // Never export to public docs/ or overwrite a prior evidence file.
  if(fs.lstatSync(local).isSymbolicLink())throw Error("Private output directory must not be a symlink");
  const name=prefix+"-"+Date.now()+"-"+crypto.randomBytes(4).toString("hex")+".json",file=path.join(local,name);
  fs.writeFileSync(file,JSON.stringify(x,null,2)+"\n",{flag:"wx",mode:0o600});return file;
 };
 const mode=args[0];
 if(mode==="bestbook"){
  if(args[3]!=="--confirm-existing-license"||args.length!==4||!process.env.BESTBOOK_KEY)throw Error("Use bestbook MAPPING.json book1,book2 --confirm-existing-license with your existing BESTBOOK_KEY");
  let calls=0;
  const request=async route=>{
   if(++calls>2||!/^\/events(?:\?|\/)/.test(route))throw Error("Unexpected API request");
   const r=await fetch("https://api.bestbook.app/v2"+route,{headers:{Authorization:"Bearer "+process.env.BESTBOOK_KEY,Accept:"application/json"},redirect:"error",signal:AbortSignal.timeout(15000),cache:"no-store"});
   if(!r.ok)throw Error("BestBook HTTP "+r.status+"; no retry");
   const reader=r.body.getReader(),chunks=[];let size=0;
   while(true){const x=await reader.read();if(x.done)break;size+=x.value.byteLength;if(size>8*1024*1024){await reader.cancel();throw Error("Response exceeds bounded size");}chunks.push(x.value);}
   return JSON.parse(Buffer.concat(chunks.map(x=>Buffer.from(x))).toString("utf8"));
  };
  const result=await collectBestBook(read(args[1]),request,args[2].split(","));
  const output=write("bestbook",result);console.log("Private observation:",output,"requests:",calls);
  if(result.records.every(r=>time(r.start)>Date.now()))console.log("Frozen research:",write("frozen",freeze(result,Date.now(),hash)));
 }else if(mode==="freeze"&&args.length===2){
  console.log("Frozen research:",write("frozen",freeze(read(args[1]),Date.now(),hash)));
 }else if(mode==="evaluate"&&args.length===1){
  const receipts=fs.existsSync(local)?fs.readdirSync(local).filter(f=>/^frozen-[a-z0-9-]+\.json$/.test(f)).map(f=>read(path.join(local,f))):[];
  console.log(JSON.stringify(evaluate(receipts,finalRows(root,fs,path),hash),null,2));
 }else throw Error("Commands: bestbook MAPPING.json books --confirm-existing-license | freeze AUTHORIZED.json | evaluate");
}
module.exports={collectBestBook,freeze,validateFrozen,evaluate,csv};
if(require.main===module)main(process.argv.slice(2)).catch(e=>{console.error(String(e.message||e).slice(0,200));process.exitCode=1;});
