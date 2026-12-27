'use strict';
// Read-only freeze/grade. No deployment, picks, API calls or production writes.
function createShadow(){
  const DAY=864e5,markets=["PTS","REB","AST","PRA"],valid=x=>typeof x==="number"&&Number.isFinite(x),mean=a=>a.length?a.reduce((s,v)=>s+v,0)/a.length:null;
  const clip=(x,l,h)=>Math.max(l,Math.min(h,x));
  const ts=x=>typeof x==="string"&&/(Z|[+-]\d\d:\d\d)$/.test(x)&&Number.isFinite(Date.parse(x))?Date.parse(x):null;
  const date=x=>typeof x==="string"&&/^\d{4}-\d{2}-\d{2}$/.test(x)&&Number.isFinite(Date.parse(x+"T00:00:00Z"))?Date.parse(x+"T00:00:00Z"):null;
  const eastern=x=>new Intl.DateTimeFormat("en-CA",{timeZone:"America/New_York",year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date(x));
  const dayET=x=>{const p=Object.fromEntries(new Intl.DateTimeFormat("en-US",{timeZone:"America/New_York",year:"numeric",month:"2-digit",day:"2-digit"}).formatToParts(new Date(x)).map(v=>[v.type,v.value]));return `${p.year}-${p.month}-${p.day}`};
  const group=(a,f)=>{const m=new Map;for(const x of a){const k=f(x);if(!m.has(k))m.set(k,[]);m.get(k).push(x)}return m};
  const uniq=a=>new Set(a).size;
  const quant=(a,p)=>{const s=[...a].sort((a,b)=>a-b);return s[Math.max(0,Math.min(s.length-1,Math.ceil(s.length*p)-1))]??null};
  function normalized(cache){
    if(cache.version!==1)throw Error("wrong final cache");
    const a=cache.rows.filter(r=>r.final_confirmed===true&&["NBA_CDN_FINAL","ESPN_FINAL"].includes(r.source)&&r.nba_person_id&&r.source_game_id&&r.team&&r.opponent&&date(r.date)!==null).map(r=>({player:String(r.nba_person_id),game:String(r.source_game_id),team:r.team,opp:r.opponent,day:r.date,source:r.source,dnp:r.dnp_final_verified===true,MIN:r.MIN??null,PTS:r.PTS??null,REB:r.REB??null,AST:r.AST??null,PRA:r.PRA??null}));
    const out=[],conflicts=[];
    for(const [k,g] of group(a,r=>[r.game,r.player,r.team].join("|"))){
      if(g.some(r=>JSON.stringify(r)!==JSON.stringify(g[0]))){conflicts.push(k);continue}out.push(g[0]);
    }
    return {rows:out,conflicts};
  }
  const played=r=>!r.dnp&&valid(r.MIN)&&r.MIN>0&&r.MIN<=60&&markets.every(k=>valid(r[k])&&r[k]>=0)&&r.PTS+r.REB+r.AST===r.PRA;
  function rates(h){
    const last=n=>h.slice(-n),m=n=>mean(last(n).map(x=>x.MIN)),l10=last(10),v=Math.sqrt(mean(last(5).map(r=>(r.MIN-m(5))**2))),med=[...l10.map(r=>r.MIN)].sort((a,b)=>a-b),mid=(med.length-1)/2,median=(med[Math.floor(mid)]+med[Math.ceil(mid)])/2;
    const w=clip((v-4)/20,0,.4),minutes=Math.round(clip((1-w)*(.5*m(3)+.3*m(5)+.2*m(10))+w*median,0,48)*100)/100;
    const statRate=Object.fromEntries(markets.slice(0,3).map(k=>[k,l10.reduce((s,r)=>s+r[k],0)/l10.reduce((s,r)=>s+r.MIN,0)]));
    const point=Object.fromEntries(markets.slice(0,3).map(k=>[k,minutes*statRate[k]])),baseline=Object.fromEntries(markets.slice(0,3).map(k=>[k,mean(last(5).map(r=>r[k]))]));
    point.PRA=point.PTS+point.REB+point.AST;baseline.PRA=baseline.PTS+baseline.REB+baseline.AST;
    return {minutes,statRate,point,baseline};
  }
  function historicalVectors(byPlayer,cutoff){
    const pool=[];
    for(const h of byPlayer.values()){
      for(const r of h){
        if(r.day>cutoff)continue;
        const p=h.filter(x=>date(x.day)+3*DAY<=date(r.day));
        if(p.length<8)continue;
        const f=rates(p).baseline;
        pool.push({game:r.game,day:r.day,vector:["PTS","REB","AST"].map(k=>r[k]-f[k])});
      }
    }
    return pool;
  }
  function intervals(base,pool,seed){
    if(pool.length<100||uniq(pool.map(r=>r.game))<20)return null;
    let state=seed>>>0;const rnd=()=>{state=(Math.imul(state,1664525)+1013904223)>>>0;return state/2**32};
    const p=["PTS","REB","AST"].map(k=>base[k]),joint=[],independent=[];
    for(let i=0;i<500;i++){const ids=p.map(()=>Math.floor(rnd()*pool.length));joint.push(p.reduce((s,x,k)=>s+Math.max(0,Math.round(x+pool[ids[0]].vector[k])),0));independent.push(p.reduce((s,x,k)=>s+Math.max(0,Math.round(x+pool[ids[k]].vector[k])),0))}
    return {independent:[quant(independent,.05),quant(independent,.95)],joint:[quant(joint,.05),quant(joint,.95)],pool_n:pool.length,pool_games:uniq(pool.map(r=>r.game)),draws:500,center:"LAST5_COMPONENT_AVERAGES",coverage_target:.9};
  }
  function freeze(data,source,observedAt){
    const now=ts(observedAt),published=ts(source.commit_at),boardAt=ts(data.board.generated_at),scheduleAt=ts(data.schedule.generated_at);
    if(now===null||published===null||boardAt===null||scheduleAt===null||published>now||boardAt>published||scheduleAt>published||! /^[a-f0-9]{40}$/.test(source.commit||"")||!Object.keys(source.paths).every(k=>/^[a-f0-9]{40}$/.test(source.blobs[k]||"")))throw Error("unverified source snapshot chronology");
    if(data.board.status!=="PREGAME_PROJECTIONS_NO_LINES"||data.board.research_only!==true||data.board.has_actual_prop_lines!==false)throw Error("unexpected board schema");
    if(now-boardAt>90*60000)throw Error("stale published baseline; wait for refreshed board");
    const pastDay=new Date(date(dayET(now))-DAY).toISOString().slice(0,10),final=normalized(data.cache);
    const byPlayer=group(final.rows.filter(played),r=>r.player+"|"+r.team);
    for(const h of byPlayer.values())h.sort((a,b)=>a.day.localeCompare(b.day));
    const byGamePlayer=group(final.rows,r=>[r.game,r.player,r.team].join("|"));
    const injury=data.injury,issued=ts(injury.report_issued_at),generated=ts(injury.generated_at);
    const injuryOk=injury.status==="OFFICIAL_NBA_REPORT_VERIFIED"&&injury.injury_data_verified===true&&issued!==null&&generated!==null&&issued<=generated&&generated<=published&&injury.source_pdf&&now-issued<=24*3600000;
    const sched=group(data.schedule.games,g=>g.game+"|"+ts(g.start)),pairs=group(data.board.predictions,p=>[p.player_id,p.team,p.game,ts(p.start)].join("|")),rows=[],excluded={},poolCache=new Map;
    const skip=(k,n=1)=>excluded[k]=(excluded[k]||0)+n;
    for(const ps of pairs.values()){
      const first=ps[0],start=ts(first.start),gameMatches=sched.get(first.game+"|"+start)||[];
      if(start===null||start<=now+30*60000){skip("started_or_less_than_30_minutes",ps.length);continue}
      if(gameMatches.length!==1){skip("unverified_fixture",ps.length);continue}
      const g=gameMatches[0],team=first.team,opp=team===g.home_abbreviation?g.away_abbreviation:team===g.away_abbreviation?g.home_abbreviation:null;
      if(!opp||!g.id||g.date_eastern!==dayET(start)||!first.player_id){skip("fixture_identity_mismatch",ps.length);continue}
      const supported=ps.filter(p=>markets.includes(p.stat)&&p.is_pregame_prediction===true&&p.line===null&&p.direction===null&&p.calibrated_probability===null&&valid(p.projection)&&p.projection>=0&&ts(p.captured_at)===boardAt&&boardAt<start&&date(p.latest_prior_game)!==null);
      if(!supported.length||uniq(supported.map(p=>p.stat))!==supported.length){skip("ambiguous_or_invalid_baseline",ps.length);continue}
      const statusRows=injuryOk?injury.players.filter(x=>x.player_id===first.player_id&&x.team===team&&x.game_date===g.date_eastern):[];
      if(statusRows.length>1){skip("conflicting_target_status",ps.length);continue}
      if(statusRows[0]?.status==="Out"){skip("verified_target_out",ps.length);continue}
      // Candidate is based on days no later than the baseline's stated latest history,
      // and strictly before capture day. Current revisions are disclosed; no claim of
      // identical feature receipt times for the older published baseline.
      const cutoff=[pastDay,...supported.map(p=>p.latest_prior_game)].sort()[0];
      const h=(byPlayer.get(String(first.player_id)+"|"+team)||[]).filter(x=>x.day<=cutoff&&x.day<g.date_eastern);
      if(h.length<8){skip("insufficient_verified_same_team_minutes",supported.length);continue}
      if(uniq(h.map(x=>x.day))!==h.length){skip("ambiguous_player_history_date",supported.length);continue}
      const pred=rates(h),outCandidates=injuryOk?injury.players.filter(x=>x.team===team&&x.game_date===g.date_eastern&&x.status==="Out"&&x.player_id&&x.player_id!==first.player_id):[];
      const splits=[];
      for(const t of outCandidates){
        const withT=[],withoutT=[];
        for(const r of h){
          const a=byGamePlayer.get([r.game,String(t.player_id),team].join("|"))||[];
          if(a.length!==1||a[0].day!==r.day)continue;
          if(played(a[0]))withT.push(r);else if(a[0].dnp)withoutT.push(r);
        }
        if(withT.length>=5&&withoutT.length>=5)splits.push({teammate:t.player_id,withT,withoutT,support:Math.min(withT.length,withoutT.length)});
      }
      // One explicitly reported OUT teammate, ranked only by sample support and ID.
      splits.sort((a,b)=>b.support-a.support||String(a.teammate).localeCompare(String(b.teammate)));
      let adjusted=null,injuryEvidence=null;
      if(splits.length){
        const t=splits[0],rate=(a,k)=>a.reduce((s,r)=>s+r[k],0)/a.reduce((s,r)=>s+r.MIN,0),m=clip(pred.minutes+clip(.25*(mean(t.withoutT.map(r=>r.MIN))-mean(t.withT.map(r=>r.MIN))),-1.5,1.5),0,48);
        adjusted=Object.fromEntries(["PTS","REB","AST"].map(k=>[k,m*Math.max(0,pred.statRate[k]+clip(.25*(rate(t.withoutT,k)-rate(t.withT,k)),-.08*pred.statRate[k],.08*pred.statRate[k]))]));
        adjusted.PRA=adjusted.PTS+adjusted.REB+adjusted.AST;
        injuryEvidence={teammate:t.teammate,with_games:t.withT.length,explicit_verified_dnp_games:t.withoutT.length,report_issued_at:injury.report_issued_at,source_pdf:injury.source_pdf,minutes:m,causal_claim:false};
      }
      if(!poolCache.has(cutoff))poolCache.set(cutoff,historicalVectors(byPlayer,cutoff));
      for(const p of supported){
        const seed=String(first.player_id+g.id).split("").reduce((s,c)=>(Math.imul(s,31)+c.charCodeAt(0))>>>0,1);
        const optional=p.nba_standard_candidate;
        const priorCandidate=optional?.model==="NBA_STANDARD_MINUTES_ONLY_V1"&&valid(optional.projection)&&optional.projection>=0&&optional.latest_history_date<=cutoff?optional.projection:null;
        rows.push({game_id:String(g.id),game:g.game,start:g.start,date_eastern:g.date_eastern,player_id:String(first.player_id),team,opponent:opp,market:p.stat,baseline_published:p.projection,baseline_captured_at:p.captured_at,baseline_model_reference:p.model_reference||null,baseline_feature_schema:p.model_context?.feature_schema||null,baseline_existing_minutes_candidate:priorCandidate,baseline_last5:pred.baseline[p.stat],candidate_minutes_rate:pred.point[p.stat],candidate_injury_shrunk:adjusted?.[p.stat]??null,expected_minutes:pred.minutes,history_count:h.length,history_last_date:h.at(-1).day,history_cutoff_date:cutoff,history_game_ids:h.map(x=>x.game),target_availability:statusRows[0]?.status||"NOT_LISTED_NOT_CONFIRMED_ACTIVE",injury_evidence:injuryEvidence,intervals:p.stat==="PRA"?intervals(pred.baseline,poolCache.get(cutoff),seed):null});
      }
    }
    return {schema:"PROSPECTIVE_NBA_SHADOW_RECEIPT_V1",source,source_observed_at:observedAt,registered_at:observedAt,model:"FIXED_V2_MINUTES_X_TRAILING10_RATE",research_only:true,production_changed:false,rows,excluded,source_conflicts:final.conflicts.length,limitations:["No-line published trained forecasts are the comparator, not independently verified live betting selections.","Candidate uses same-team positive-minute final box scores from the pinned pregame source, with day cutoff no later than the published baseline's stated history. The comparator was generated earlier and identical feature timing is not claimed.","The injury arm requires a dated official OUT report plus explicit historical played/DNP labels on the same team; no unlisted player is assumed active and no absence is treated as causal.","Complete pregame active roster unavailable; 240-minute rotation normalization is not applied to this subset. No fabricated props or hit probabilities.","A freeze must be committed before each game's start; subsequent grading requires the original snapshot commit receipt."]};
  }
  function grade(snapshot,finalCache,proof,nowAt){
    const now=ts(nowAt),frozen=ts(proof.freeze_commit_at),source=ts(snapshot.source_observed_at),finalAt=ts(proof.final_commit_at);
    if(snapshot.schema!=="PROSPECTIVE_NBA_SHADOW_RECEIPT_V1"||now===null||frozen===null||source===null||finalAt===null||source>frozen||frozen>now||finalAt>now||!proof.freeze_verified||!proof.final_verified)throw Error("missing immutable pregame or final commit receipt");
    const finals=normalized(finalCache),by=group(finals.rows,r=>[r.day,r.team,r.opp,r.player].join("|")),games=group(finals.rows,r=>[r.day,...[r.team,r.opp].sort()].join("|"));
    const rows=[],pending={},voids={};const inc=(o,k)=>o[k]=(o[k]||0)+1;
    for(const r of snapshot.rows){
      const start=ts(r.start);
      if(start===null||frozen>=start||source>=start){inc(pending,"late_or_unverified_freeze");continue}
      if(now<=start||finalAt<=start){inc(pending,"not_yet_final");continue}
      const match=by.get([r.date_eastern,r.team,r.opponent,r.player_id].join("|"))||[],gameRows=games.get([r.date_eastern,...[r.team,r.opponent].sort()].join("|"))||[];
      if(match.length!==1||uniq(gameRows.map(x=>x.game))!==1||uniq(gameRows.map(x=>x.team))!==2){inc(pending,"missing_or_ambiguous_final_identity");continue}
      const a=match[0];
      if(a.dnp){inc(voids,"verified_dnp");continue}
      if(!played(a)||!valid(a[r.market])){inc(pending,"missing_verified_final_stat");continue}
      rows.push({...r,actual:a[r.market],actual_source:a.source,actual_game_id:a.game});
    }
    const out={};
    for(const [k,a] of group(rows,r=>r.market)){
      const report={n:a.length,games:uniq(a.map(r=>r.game_id)),dates:uniq(a.map(r=>r.date_eastern)),arms:{}};
      for(const name of ["baseline_published","baseline_existing_minutes_candidate","baseline_last5","candidate_minutes_rate","candidate_injury_shrunk"]){
        const paired=a.filter(r=>valid(r[name])),n=paired.length;
        report.arms[name]={n,games:uniq(paired.map(r=>r.game_id)),mae:mean(paired.map(r=>Math.abs(r[name]-r.actual))),rmse:n?Math.sqrt(mean(paired.map(r=>(r[name]-r.actual)**2))):null,paired_published_mae:mean(paired.map(r=>Math.abs(r.baseline_published-r.actual))),paired_minutes_rate_mae:mean(paired.map(r=>Math.abs(r.candidate_minutes_rate-r.actual))),production_approved:false};
      }
      if(k==="PRA"){
        const paired=a.filter(r=>r.intervals);
        report.intervals={n:paired.length};
        for(const name of ["independent","joint"]){const score=r=>{const [l,u]=r.intervals[name];return u-l+20*Math.max(0,l-r.actual)+20*Math.max(0,r.actual-u)};report.intervals[name]={coverage:mean(paired.map(r=>+(r.actual>=r.intervals[name][0]&&r.actual<=r.intervals[name][1]))),mean_width:mean(paired.map(r=>r.intervals[name][1]-r.intervals[name][0])),interval_score:mean(paired.map(score))}}
      }
      out[k]=report;
    }
    return {schema:"PROSPECTIVE_NBA_SHADOW_GRADES_V1",frozen:snapshot.rows.length,graded:rows.length,pending,voids,accounted:rows.length+Object.values(voids).reduce((s,x)=>s+x,0)+Object.values(pending).reduce((s,x)=>s+x,0),metrics:out,production_approved:false,proof};
  }
  function selftest(){
    let n=0;const check=(x,m)=>{if(!x)throw Error(m);n++};
    const h=Array.from({length:10},(_,i)=>({nba_person_id:"1",team:"A",opponent:"C",date:`2025-01-${String(i+1).padStart(2,"0")}`,source_game_id:"past"+i,final_confirmed:true,source:"NBA_CDN_FINAL",MIN:30,PTS:12,REB:5,AST:3,PRA:20}));
    const g={id:"future",game:"B @ A",start:"2025-01-13T23:00:00Z",date_eastern:"2025-01-13",home_abbreviation:"A",away_abbreviation:"B"};
    const at="2025-01-13T20:00:00Z",bAt="2025-01-13T19:30:00Z",source={commit:"a".repeat(40),commit_at:"2025-01-13T19:45:00Z",paths:{cache:"x"},blobs:{cache:"b".repeat(40)}};
    const data={cache:{version:1,rows:h},schedule:{generated_at:bAt,games:[g]},board:{status:"PREGAME_PROJECTIONS_NO_LINES",research_only:true,has_actual_prop_lines:false,generated_at:bAt,predictions:markets.map(stat=>({player_id:"1",team:"A",game:g.game,start:g.start,stat,projection:stat==="PTS"?12:5,latest_prior_game:"2025-01-10",is_pregame_prediction:true,line:null,direction:null,calibrated_probability:null,captured_at:bAt}))},injury:{}};
    const f=freeze(data,source,at);check(f.rows.length===4,"freeze all supported markets");check(f.rows.every(x=>x.history_last_date==="2025-01-10"&&x.candidate_injury_shrunk===null),"prior history and no invented injury");
    check(f.rows.find(x=>x.market==="PRA").candidate_minutes_rate===20,"PRA coherent");
    check(freeze({...data,schedule:{...data.schedule,games:[]}},source,at).rows.length===0,"fixture required");
    let rejected=false;try{freeze(data,{...source,commit_at:"2025-01-14T00:00:00Z"},at)}catch{rejected=true}check(rejected,"future source blocked");
    check(freeze({...data,cache:{...data.cache,rows:[...h,{...h[0],source_game_id:"future_box",date:"2025-01-13",MIN:48,PTS:99,PRA:107}]}},source,at).rows[0].expected_minutes===30,"target date excluded");
    const final={version:1,rows:[{...h[0],source_game_id:"final",date:"2025-01-13",opponent:"B"},{...h[0],source_game_id:"final",nba_person_id:"2",team:"B",opponent:"A",date:"2025-01-13"}]},proof={freeze_commit_at:"2025-01-13T20:01:00Z",final_commit_at:"2025-01-14T04:00:00Z",freeze_verified:true,final_verified:true};
    check(grade(f,final,proof,"2025-01-14T05:00:00Z").graded===4,"grade verified final");
    check(grade(f,final,{...proof,freeze_commit_at:"2025-01-14T00:00:00Z"},"2025-01-14T05:00:00Z").graded===0,"late freeze cannot grade");
    check(grade(f,{version:1,rows:[{...final.rows[0],dnp_final_verified:true},final.rows[1]]},proof,"2025-01-14T05:00:00Z").voids.verified_dnp===4,"verified DNP void");
    check(grade(f,{version:1,rows:[]},proof,"2025-01-14T05:00:00Z").accounted===4,"missing final pending");
    return {passed:n,failed:0,synthetic_only:true};
  }
  return {freeze,grade,selftest};
}
const lab=createShadow();module.exports=lab;
if(require.main===module){const fs=require('node:fs'),cp=require('node:child_process'),path=require('node:path');const git=(...args)=>cp.execFileSync('git',args,{encoding:'utf8',maxBuffer:50*1024*1024}).trim();const args=process.argv.slice(2);if(args[0]==='--selftest'){console.log(JSON.stringify(lab.selftest(),null,2));process.exit(0)}const paths={"board":"docs/ai_projection_fallback.json","cache":"docs/verified_final_player_cache.json","schedule":"docs/nba_schedule.json","injury":"docs/injury_context.json"};const read=(ref,p)=>JSON.parse(git('show',ref+':'+p));const commit=ref=>({sha:git('rev-parse',ref),at:git('show','-s','--format=%cI',ref)});if(args[0]==='freeze'){const r=commit(args[1]||'origin/main');const source={commit:r.sha,commit_at:r.at,paths,blobs:Object.fromEntries(Object.entries(paths).map(([k,p])=>[k,git('rev-parse',r.sha+':'+p)]))};const data=Object.fromEntries(Object.entries(paths).map(([k,p])=>[k,read(r.sha,p)]));console.log(JSON.stringify(lab.freeze(data,source,new Date().toISOString()),null,2))}else if(args[0]==='grade'){if(args.length!==4)throw Error('grade <freeze_commit> <snapshot_repo_path> <final_source_commit>');const f=commit(args[1]),g=commit(args[3]);const snapshot=read(f.sha,args[2]),final=read(g.sha,paths.cache);console.log(JSON.stringify(lab.grade(snapshot,final,{freeze_commit:f.sha,freeze_commit_at:f.at,freeze_verified:true,final_commit:g.sha,final_commit_at:g.at,final_verified:true},new Date().toISOString()),null,2))}else throw Error('Use --selftest, freeze <source_commit>, or grade <freeze_commit> <snapshot_repo_path> <final_source_commit>')}
