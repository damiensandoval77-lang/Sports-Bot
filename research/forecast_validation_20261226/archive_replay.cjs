// Read-only replay. No live imports, external services or production writes.
'use strict';
function createReplay(){
  const DAY=864e5,mean=a=>a.length?a.reduce((s,x)=>s+x,0)/a.length:null,valid=x=>typeof x==="number"&&Number.isFinite(x),clip=(x,l,h)=>Math.max(l,Math.min(h,x));
  const ts=s=>typeof s==="string"&&/(Z|[+-]\d\d:\d\d)$/.test(s)&&Number.isFinite(Date.parse(s))?Date.parse(s):null;
  const date=s=>typeof s==="string"&&/^\d{4}-\d\d-\d\d$/.test(s)&&Number.isFinite(Date.parse(s+"T00:00:00Z"))?Date.parse(s+"T00:00:00Z"):null;
  const group=(a,f)=>{const m=new Map;for(const x of a){const k=f(x);if(!m.has(k))m.set(k,[]);m.get(k).push(x)}return m};
  const uniq=a=>new Set(a).size;
  const quant=(a,p)=>{const s=[...a].sort((a,b)=>a-b);return s[Math.min(s.length-1,Math.max(0,Math.ceil(p*s.length)-1))]??null};
  function unique(a,key){
    const r=[];let conflicting=0,repeated=0;
    for(const g of group(a,key).values()){if(g.some(x=>JSON.stringify(x)!==JSON.stringify(g[0]))){conflicting+=g.length;continue}r.push(g[0]);repeated+=g.length-1}
    return {rows:r,conflicting,repeated};
  }
  function ci(rows,delta){
    const g=[...group(rows,r=>r.day).values()].map(a=>[a.reduce((s,x)=>s+delta(x),0),a.length]);
    if(g.length<5)return null;
    let seed=626;const rnd=()=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed/2**32};
    const samples=[];for(let i=0;i<1000;i++){let sum=0,n=0;for(let j=0;j<g.length;j++){const [v,c]=g[Math.floor(rnd()*g.length)];sum+=v;n+=c}samples.push(sum/n)}
    return [quant(samples,.025),quant(samples,.975)];
  }
  function pointMetrics(rows){
    if(!rows.length)return {n:0};
    const m={n:rows.length,games:uniq(rows.map(r=>r.game)),dates:uniq(rows.map(r=>r.day)),arms:{}};
    for(const arm of Object.keys(rows[0].pred)){
      const loss=r=>Math.abs(r.pred[arm]-r.actual),mae=mean(rows.map(loss)),rmse=Math.sqrt(mean(rows.map(r=>(r.pred[arm]-r.actual)**2)));
      m.arms[arm]={mae,rmse,delta_mae_ci95:arm==="baseline"?null:ci(rows,r=>loss(r)-Math.abs(r.pred.baseline-r.actual)),production_approved:false};
    }
    return m;
  }
  function nbaRows(cache){
    if(cache.version!==1)throw Error("unknown NBA final cache schema");
    const rows=[];
    for(const r of cache.rows){
      if(r.final_confirmed!==true||!["NBA_CDN_FINAL","ESPN_FINAL"].includes(r.source)||!r.nba_person_id||!r.source_game_id||!r.team||date(r.date)===null||!valid(r.MIN)||r.MIN<=0||r.MIN>60||!["PTS","REB","AST","PRA"].every(k=>valid(r[k])&&r[k]>=0)||r.PTS+r.REB+r.AST!==r.PRA)continue;
      rows.push({game:r.source_game_id,player:String(r.nba_person_id),team:r.team,day:r.date,start:date(r.date),minutes:r.MIN,PTS:r.PTS,REB:r.REB,AST:r.AST,PRA:r.PRA});
    }
    const dedup=unique(rows,r=>r.game+"|"+r.player);return {...dedup,rejected:cache.rows.length-rows.length};
  }
  function minutesPred(prior){
    const last=n=>prior.slice(-n).map(r=>r.minutes),m=n=>mean(last(n)),vol=Math.sqrt(mean(last(5).map(v=>(v-m(5))**2))),median=quant(last(10),.5);
    // Same fixed V2 formula as the checked-in implementation, except its reported rounding is applied below.
    const l10=[...last(10)].sort((a,b)=>a-b),mid=(l10.length-1)/2,med=(l10[Math.floor(mid)]+l10[Math.ceil(mid)])/2;
    const shrink=clip((vol-4)/20,0,.4);
    const base=Math.round(clip((1-shrink)*(.5*m(3)+.3*m(5)+.2*m(10))+shrink*med,0,48)*100)/100;
    return {baseline:base,v3_rotation_only:clip(base+clip(.35*(m(3)-m(10)),-2,2),0,46),last5:m(5),median10:med,conservative_blend:.5*base+.5*med};
  }
  function nbaReplay(cache){
    const source=nbaRows(cache),all=source.rows,minutes=[],stats={PTS:[],REB:[],AST:[],PRA:[]},residuals=[];
    for(const g of group(all,r=>r.player+"|"+r.team).values()){
      g.sort((a,b)=>a.start-b.start);
      for(const r of g){
        // Exact original settlement times are absent; day-only conservative embargo.
        const past=g.filter(x=>x.start+3*DAY<=r.start);
        if(past.length<8)continue;
        const min=minutesPred(past),common={game:r.game,day:r.day,start:r.start,player:r.player};
        minutes.push({...common,actual:r.minutes,pred:min});
        const rates=Object.fromEntries(["PTS","REB","AST"].map(k=>[k, past.slice(-10).reduce((s,x)=>s+x[k],0)/past.slice(-10).reduce((s,x)=>s+x.minutes,0)]));
        const raw=Object.fromEntries(["PTS","REB","AST"].map(k=>[k,mean(past.slice(-5).map(x=>x[k]))]));
        const candidate=Object.fromEntries(["PTS","REB","AST"].map(k=>[k,min.baseline*rates[k]]));
        raw.PRA=raw.PTS+raw.REB+raw.AST;candidate.PRA=candidate.PTS+candidate.REB+candidate.AST;
        for(const k of Object.keys(stats))stats[k].push({...common,actual:r[k],pred:{baseline:raw[k],minutes_rate:candidate[k]}});
        residuals.push({...common,projection:raw,actual:r.PRA,vector:["PTS","REB","AST"].map(k=>r[k]-raw[k])});
      }
    }
    const interval=[];
    for(const [d,hold] of group(residuals,r=>r.day)){
      const train=residuals.filter(x=>x.start+3*DAY<=hold[0].start);
      if(train.length<100||uniq(train.map(x=>x.game))<20)continue;
      // Deterministic permutations, no current-game residual. Same number of samples.
      let seed=Date.parse(d)>>>0;const rnd=()=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed/2**32};
      const n=Math.min(500,train.length),indices=Array.from({length:n},()=>Array.from({length:3},()=>Math.floor(rnd()*train.length)));
      for(const r of hold){
        const p=["PTS","REB","AST"].map(k=>r.projection[k]),draws={joint:[],independent:[]};
        for(const ids of indices){
          draws.joint.push(p.reduce((s,v,k)=>s+Math.max(0,Math.round(v+train[ids[0]].vector[k])),0));
          draws.independent.push(p.reduce((s,v,k)=>s+Math.max(0,Math.round(v+train[ids[k]].vector[k])),0));
        }
        const limits=Object.fromEntries(Object.entries(draws).map(([k,a])=>[k,[quant(a,.05),quant(a,.95)]]));
        interval.push({...r,limits});
      }
    }
    const intervals={n:interval.length,games:uniq(interval.map(x=>x.game)),dates:uniq(interval.map(x=>x.day)),arms:{}};
    const score=(r,k)=>{const [l,u]=r.limits[k];return u-l+20*Math.max(0,l-r.actual)+20*Math.max(0,r.actual-u)};
    for(const k of ["independent","joint"]){
      intervals.arms[k]={coverage:mean(interval.map(r=>+(r.actual>=r.limits[k][0]&&r.actual<=r.limits[k][1]))),mean_width:mean(interval.map(r=>r.limits[k][1]-r.limits[k][0])),mean_interval_score:mean(interval.map(r=>score(r,k))),delta_score_ci95:k==="joint"?ci(interval,r=>score(r,k)-score(r,"independent")):null,production_approved:false};
    }
    return {source_rows:cache.rows.length,usable:all.length,excluded:source.rejected,conflicting:source.conflicting,repeated:source.repeated,minutes:pointMetrics(minutes),stats:Object.fromEntries(Object.entries(stats).map(([k,v])=>[k,pointMetrics(v)])),pra_intervals:intervals,limitations:["Retrospectively reconstructed forecasts only; original forecast and settlement timestamps are absent.","Same-team positive-minute players conditional on actual participation; no DNP or pretip roster availability forecast.","Three-day calendar embargo excludes near-date outcomes; does not prove when data became available historically.","V3 rotation arm excludes injury adjustment without pregame labels. Minute values use the existing verified final cache, not mixed-format raw logs.","Joint and independent simulations compare the same historical residual population and target rows; no reconstructed sportsbook lines or real-line calibration claim."]};
  }
  function nflReplay(archive,schedule){
    const sch=new Map(schedule.games.map(x=>[x.game_id,x])),rows=[];
    for(const g of archive.games){
      const s=sch.get(g.game_id),start=ts(g.kickoff_utc),receipt=ts(g.fetched_at);
      if(g.verified_final!==true||!s||s.status!=="final"||s.home!==g.home||s.away!==g.away||ts(s.kickoff_utc)!==start||start===null||receipt===null||receipt<=start||!g.source_url||!g.source_payload_sha256)continue;
      for(const p of g.players){
        // Do not infer zero for omitted or null rows, or reconstruct unobserved snap or route counts.
        if(!p.player_id||![g.home,g.away].includes(p.team)||!["WR","TE","RB"].includes(p.position)||![p.targets,p.receptions,p.receiving_yards].every(valid)||p.targets<0||p.receptions<0||p.receptions>p.targets)continue;
        rows.push({game:g.game_id,player:p.player_id,team:p.team,day:g.kickoff_utc.slice(0,10),start,receipt,targets:p.targets,receptions:p.receptions,yards:p.receiving_yards});
      }
    }
    const dedup=unique(rows,r=>r.game+"|"+r.player),metrics={targets:[],receptions:[],yards:[]};
    for(const g of group(dedup.rows,r=>r.player+"|"+r.team).values()){
      g.sort((a,b)=>a.start-b.start);
      for(const r of g){
        // Hypothetical fixed prediction cutoff 60 min before kickoff. Historical
        // actual receipts must have been fetched strictly before that cutoff.
        const cutoff=r.start-3600000,past=g.filter(x=>x.start<cutoff&&x.receipt<cutoff);
        if(past.length<5)continue;
        const a=past.slice(-5),long=past.slice(-10),weightedTargets=.5*mean(a.slice(-3).map(x=>x.targets))+.5*mean(long.map(x=>x.targets));
        const sum=(a,k)=>a.reduce((s,r)=>s+r[k],0);
        const catchRate=(sum(long,"receptions")+1)/(sum(long,"targets")+2),receivingYards=sum(long,"yards"),receptions=sum(long,"receptions");
        if(receptions<=0)continue;
        const pred={targets:weightedTargets,receptions:weightedTargets*catchRate,yards:weightedTargets*catchRate*receivingYards/receptions};
        for(const k of Object.keys(metrics)){const base=mean(a.map(x=>x[k]));metrics[k].push({game:r.game,day:r.day,actual:r[k],pred:{baseline:base,opportunity_proxy:pred[k],blend50:.5*(base+pred[k])}})}
      }
    }
    return {source_games:archive.games.length,eligible_player_games:dedup.rows.length,conflicting:dedup.conflicting,repeated:dedup.repeated,markets:Object.fromEntries(Object.entries(metrics).map(([k,v])=>[k,pointMetrics(v)])),limitations:["Conditional on explicit final WR/TE/RB receiving observations; missing and null are not zero.","Strict timestamp cutoff for observed historical final-stat receipts, but candidate forecasts reconstructed now, not originally frozen.","No verified complete snap or route counts in ESPN partial-stat archive, no inferred team pass totals or route data.","The opportunity proxy estimates player targets and conversion rates; it is not a route model or a live production comparison."]};
  }
  function selftest(){
    let n=0;const check=(ok,l)=>{if(!ok)throw Error(l);n++};
    const fake=Array.from({length:15},(_,i)=>({game:String(i),player:"1",team:"A",day:new Date(Date.UTC(2025,0,i+1)).toISOString().slice(0,10),start:Date.UTC(2025,0,i+1),minutes:30,PTS:12,REB:5,AST:3,PRA:20}));
    check(minutesPred(fake).baseline===30,"constant minutes");check(minutesPred(fake).v3_rotation_only===30,"constant V3");
    const cached={version:1,rows:fake.map(x=>({source_game_id:x.game,nba_person_id:x.player,team:x.team,date:x.day,MIN:x.minutes,PTS:x.PTS,REB:x.REB,AST:x.AST,PRA:x.PRA,final_confirmed:true,source:"NBA_CDN_FINAL"}))};
    check(nbaReplay(cached).minutes.n===5,"3 day embargo plus minimum history");
    check(nbaReplay(cached).minutes.arms.baseline.mae===0,"constant replay");
    check(nbaRows({version:1,rows:[...cached.rows,{...cached.rows[0],MIN:31}]}).conflicting===2,"conflicting source rows excluded");
    check(nbaRows({version:1,rows:[{...cached.rows[0],MIN:0}]}).rows.length===0,"zero minutes excluded");
    check(nflReplay({games:[]},{games:[]}).eligible_player_games===0,"empty NFL source");
    return {passed:n,failed:0,fixture_type:"synthetic guardrail tests"};
  }
  return {nbaReplay,nflReplay,selftest};
}
const replay=createReplay();module.exports=replay;
if(require.main===module){const fs=require('node:fs'),path=require('node:path');if(process.argv.includes('--selftest')){console.log(JSON.stringify(replay.selftest(),null,2));process.exit(0)}const root=path.resolve(__dirname,'../..');const paths={"nba":"docs/verified_final_player_cache.json","nfl":"docs/nfl/data/boxscores/espn_verified_finals.json","schedule":"docs/nfl/data/schedule_2026.json"};const data=Object.fromEntries(Object.entries(paths).map(([k,p])=>[k,JSON.parse(fs.readFileSync(path.join(root,p),'utf8'))]));console.log(JSON.stringify({schema:'FORECAST_ARCHIVE_REPLAY_20261226_V1',production_approval:false,tests:replay.selftest(),nba:replay.nbaReplay(data.nba),nfl:replay.nflReplay(data.nfl,data.schedule)},null,2))}
