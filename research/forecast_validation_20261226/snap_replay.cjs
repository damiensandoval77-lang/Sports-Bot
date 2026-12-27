'use strict';
// Offline PFR snap-count research; no network calls or production writes.
function createSnapReplay(){
  const valid=x=>typeof x==="number"&&Number.isFinite(x),mean=a=>a.length?a.reduce((s,v)=>s+v,0)/a.length:null,clip=(x,l,h)=>Math.max(l,Math.min(h,x));
  const group=(a,f)=>{const m=new Map;for(const r of a){const k=f(r);if(!m.has(k))m.set(k,[]);m.get(k).push(r)}return m};
  const count=a=>new Set(a).size;
  const number=v=>v===null||v===undefined||String(v).trim()===""||!Number.isFinite(Number(v))?null:Number(v);
  const team=x=>({LAR:"LA",STL:"LA",SD:"LAC",OAK:"LV",JAC:"JAX",WSH:"WAS"}[String(x).toUpperCase()]||String(x).toUpperCase());
  function parseCSV(text){
    const rows=[];let row=[],field="",quoted=false;
    for(let i=0;i<text.length;i++){
      const c=text[i];if(quoted){if(c==='"'){if(text[i+1]==='"'){field+='"';i++}else quoted=false}else field+=c}
      else if(c==='"'&&field==="")quoted=true;
      else if(c===","){row.push(field);field=""}
      else if(c==="\n"){row.push(field.replace(/\r$/,""));if(row.some(v=>v!==""))rows.push(row);row=[];field=""}
      else field+=c;
    }
    if(quoted)throw Error("unterminated CSV field");
    if(row.length||field!==""){row.push(field.replace(/\r$/,""));rows.push(row)}
    if(!rows.length)throw Error("empty CSV");
    const header=rows.shift().map(v=>v.replace(/^\uFEFF/,"").trim());
    if(count(header)!==header.length)throw Error("duplicate CSV column");
    return rows.map(r=>{if(r.length!==header.length)throw Error("CSV column mismatch");return Object.fromEntries(header.map((k,i)=>[k,r[i]]))});
  }
  function normalize(raw,schedule){
    if(!Array.isArray(raw)||!Array.isArray(schedule.games))throw Error("invalid source format");
    const required=["game_id","pfr_player_id","season","game_type","week","team","opponent","position","offense_snaps","offense_pct"];
    if(!raw.length||!required.every(k=>Object.hasOwn(raw[0],k)))throw Error("missing PFR snap fields");
    const scheduleGroups=group(schedule.games,g=>String(g.game_id)),out=[],excluded={};
    const skip=k=>excluded[k]=(excluded[k]||0)+1;
    for(const r of raw){
      if(number(r.season)!==2026||r.game_type!=="REG"||!["QB","RB","WR","TE"].includes(r.position)){skip("outside_2026_regular_skill_positions");continue}
      const gs=scheduleGroups.get(String(r.game_id))||[];
      if(gs.length!==1||gs[0].status!=="final"){skip("not_verified_final_fixture");continue}
      const g=gs[0],t=team(r.team),o=team(r.opponent),home=team(g.home),away=team(g.away),wk=number(r.week),start=Date.parse(g.kickoff_utc),snaps=number(r.offense_snaps),pct=number(r.offense_pct);
      if(!r.pfr_player_id||!Number.isInteger(wk)||wk!==number(g.week)||!Number.isFinite(start)||!((t===home&&o===away)||(t===away&&o===home))){skip("identity_or_week_mismatch");continue}
      if(!Number.isInteger(snaps)||snaps<0||snaps>150||pct===null||pct<0||pct>1||(snaps===0&&pct!==0)||(snaps>0&&pct===0)){skip("invalid_offensive_observation");continue}
      out.push({game:r.game_id,id:r.pfr_player_id,team:t,position:r.position,week:wk,start,day:new Date(start).toISOString().slice(0,10),snaps,pct});
    }
    const rows=[];
    for(const a of group(out,r=>r.game+"|"+r.id).values()){
      if(a.some(r=>JSON.stringify(r)!==JSON.stringify(a[0]))){excluded.conflicting_duplicate=(excluded.conflicting_duplicate||0)+a.length;continue}
      rows.push(a[0]);excluded.identical_duplicate=(excluded.identical_duplicate||0)+a.length-1;
    }
    return {rows,excluded};
  }
  function bootstrap(a,loss){
    const groups=[...group(a,r=>r.week).values()].map(rs=>[rs.reduce((s,r)=>s+loss(r),0),rs.length]);
    if(groups.length<5)return null;
    let seed=261226;const rnd=()=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed/2**32};
    const draws=[];for(let i=0;i<1000;i++){let s=0,n=0;for(let j=0;j<groups.length;j++){const g=groups[Math.floor(rnd()*groups.length)];s+=g[0];n+=g[1]}draws.push(s/n)}draws.sort((a,b)=>a-b);return [draws[24],draws[974]];
  }
  function replay(raw,schedule,provenance){
    const {rows,excluded}=normalize(raw,schedule),predictions=[];
    for(const a of group(rows,r=>r.id+"|"+r.team).values()){
      a.sort((x,y)=>x.start-y.start);
      for(const target of a){
        const history=a.filter(r=>r.week<target.week&&r.start<target.start);
        if(history.length<5)continue;
        const h=history.slice(-10),last5=h.slice(-5),last3=h.slice(-3);
        const p={};
        for(const k of ["snaps","pct"]){
          const b=mean(last5.map(r=>r[k])),recent=mean(last3.map(r=>r[k])),long=mean(h.map(r=>r[k]));
          p[k]={baseline:b,weighted:.5*recent+.3*b+.2*long,shrunk:.65*b+.35*long};
        }
        const play=history.map(r=>+(r.snaps>0)),recent=play.slice(-5);
        p.play={baseline:mean(recent),weighted:(recent.reduce((s,v)=>s+v,0)+1)/(recent.length+2),shrunk:(play.slice(-10).reduce((s,v)=>s+v,0)+1)/(Math.min(10,play.length)+2)};
        predictions.push({...target,p,play:+(target.snaps>0),prior_games:history.length,max_prior_week:Math.max(...history.map(r=>r.week))});
      }
    }
    const arms=["baseline","weighted","shrunk"];
    function metrics(a){
      const result={n:a.length,games:count(a.map(r=>r.game)),weeks:count(a.map(r=>r.week)),metrics:{}};
      for(const k of ["snaps","pct","play"]){
        result.metrics[k]={};
        for(const arm of arms){
          if(!a.length){result.metrics[k][arm]={n:0};continue}
          if(k==="play"){
            const brier=mean(a.map(r=>(r.p.play[arm]-r.play)**2)),logloss=mean(a.map(r=>{const p=clip(r.p.play[arm],1e-6,1-1e-6);return -r.play*Math.log(p)-(1-r.play)*Math.log(1-p)}));
            result.metrics[k][arm]={brier,log_loss:logloss,delta_brier_ci95:arm==="baseline"?null:bootstrap(a,r=>(r.p.play[arm]-r.play)**2-(r.p.play.baseline-r.play)**2)};
          }else{
            const mae=mean(a.map(r=>Math.abs(r.p[k][arm]-r[k]))),rmse=Math.sqrt(mean(a.map(r=>(r.p[k][arm]-r[k])**2)));
            result.metrics[k][arm]={mae,rmse,delta_mae_ci95:arm==="baseline"?null:bootstrap(a,r=>Math.abs(r.p[k][arm]-r[k])-Math.abs(r.p[k].baseline-r[k]))};
          }
        }
      }
      return result;
    }
    return {schema:"PFR_NFL_SNAP_REPLAY_V1",status:predictions.length?"RETROSPECTIVE_SNAP_REPLAY":"INSUFFICIENT_VERIFIED_HISTORY",source:provenance,raw_rows:raw.length,eligible_rows:rows.length,excluded,paired_forecasts:predictions.length,unique_games:count(predictions.map(r=>r.game)),weeks:count(predictions.map(r=>r.week)),overall:metrics(predictions),by_position:Object.fromEntries([...group(predictions,r=>r.position)].map(([k,v])=>[k,metrics(v)])),leakage_check:predictions.every(r=>r.max_prior_week<r.week),route_status:"BLOCKED_NO_AUTHORIZED_PLAYER_ROUTE_COUNT_SNAPSHOT",production_approved:false,limitations:["Public nflverse PFR offensive-snap counts and percentages only; no routes inferred from snaps.","Same-team prior completed calendar weeks only. Explicit zero snaps are retained; missing/unlisted players are not treated as zero.","Player identity is PFR ID, not an inferred cross-provider identity.","The replay cohort is conditional on an observed provider player-game row, not a prediction of who will be rostered.","Current archive snapshot lacks original availability timestamps. Results are retrospective and do not certify live forecasts.","No live data or production changes; no new paid source."]};
  }
  function selftest(){
    let n=0;const check=(v,m)=>{if(!v)throw Error(m);n++};
    const schedule={games:Array.from({length:9},(_,i)=>({game_id:"g"+i,status:"final",week:i+1,home:"A",away:"B",kickoff_utc:new Date(Date.UTC(2026,8,1+i*7,20)).toISOString()}))};
    const records=schedule.games.map((g,i)=>({game_id:g.game_id,pfr_player_id:"P001",season:"2026",game_type:"REG",week:String(i+1),team:"A",opponent:"B",position:"WR",offense_snaps:i===2?"0":"40",offense_pct:i===2?"0":".8"}));
    const r=replay(records,schedule,{synthetic:true});check(r.paired_forecasts===4,"prior five only");check(r.leakage_check,"no same week history");
    check(normalize(records,schedule).rows.some(r=>r.snaps===0),"explicit zero preserved");
    check(normalize([...records,{...records[0],offense_snaps:"41"}],schedule).excluded.conflicting_duplicate===2,"conflicting duplicate excluded");
    check(normalize([{...records[0],team:"C"}],schedule).rows.length===0,"identity guard");
    check(normalize([{...records[0],offense_pct:"80"}],schedule).rows.length===0,"percentage scale guard");
    check(parseCSV('a,b\n1,"x,y"\n2,"z""q"\n')[1].b==='z"q',"CSV quoting");
    check(replay(records.slice(0,5),schedule,{}).paired_forecasts===0,"insufficient history");
    check(r.production_approved===false&&r.route_status.startsWith("BLOCKED"),"no route or production claims");
    return {passed:n,failed:0,synthetic_only:true};
  }
  return {parseCSV,replay,selftest};
}
const lab=createSnapReplay();module.exports=lab;
if(require.main===module){const fs=require('node:fs'),crypto=require('node:crypto');if(process.argv.includes('--selftest')){console.log(JSON.stringify(lab.selftest(),null,2));process.exit(0)}if(process.argv.length!==4)throw Error('Usage: snap_replay.cjs <snap_csv> <schedule_json>');const raw=fs.readFileSync(process.argv[2]),schedule=fs.readFileSync(process.argv[3]);const sha=b=>crypto.createHash('sha256').update(b).digest('hex');const report=lab.replay(lab.parseCSV(raw.toString('utf8')),JSON.parse(schedule.toString('utf8')),{source:'nflverse PFR snap-count release / authorized local CSV',source_url:'https://github.com/nflverse/nflverse-data/releases/download/snap_counts/snap_counts_2026.csv',observed_at:new Date().toISOString(),snap_sha256:sha(raw),schedule_sha256:sha(schedule)});console.log(JSON.stringify({...report,tests:lab.selftest()},null,2))}
