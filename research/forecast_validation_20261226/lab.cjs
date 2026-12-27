// Offline research only. No network calls, live model imports, or writes to production.
'use strict';
function createLab(){
  const DAY=86400000,EPS=.000001;
  const mean=a=>a.length?a.reduce((s,x)=>s+x,0)/a.length:null;
  const clip=(x,l=EPS,h=1-EPS)=>Math.max(l,Math.min(h,x));
  const valid=x=>typeof x==="number"&&Number.isFinite(x);
  const ts=x=>typeof x==="string"&&/(Z|[+-]\d\d:\d\d)$/.test(x)&&Number.isFinite(Date.parse(x))?Date.parse(x):null;
  const day=x=>new Date(x).toISOString().slice(0,10);
  const uniq=a=>new Set(a).size;
  const group=(a,f)=>{const m=new Map;for(const x of a){const k=f(x);if(!m.has(k))m.set(k,[]);m.get(k).push(x)}return m};
  const quant=(a,p)=>{const s=[...a].sort((a,b)=>a-b);return s[Math.min(s.length-1,Math.max(0,Math.ceil(p*s.length)-1))]??null};
  function earliest(rows,key,reject={}){
    const out=[];
    for(const g of group(rows,key).values()){
      g.sort((a,b)=>a.capture-b.capture);
      const first=g.filter(x=>x.capture===g[0].capture);
      if(first.some(x=>JSON.stringify(x)!==JSON.stringify(first[0]))){reject.conflicting_earliest=(reject.conflicting_earliest||0)+g.length;continue}
      out.push(first[0]);reject.repeated=(reject.repeated||0)+g.length-1;
    }
    return out;
  }
  function nbaRows(ledger){
    if(ledger.status!=="FROZEN_NEW_AI_ALL_MARKET")throw Error("wrong NBA ledger");
    const rows=[],excluded={};
    const skip=k=>excluded[k]=(excluded[k]||0)+1;
    for(const x of ledger.records){
      const c=x.estimated_hit_chance||{},s=ts(x.start),t=ts(x.captured_at),q=ts(x.market_updated);
      if(x.grade!=="GRADED"||!["NBA_CDN_FINAL","ESPN_FINAL"].includes(x.final_source)){skip("not_verified_graded");continue}
      if(x.pickem_tier!=="standard"||x.standard_line_two_sided_verified!==true||!valid(x.line)||x.line%1!==.5){skip("not_verified_half_point_standard");continue}
      if([s,t,q].some(v=>v===null)||!(q<=t&&t<s)||!x.player_id||!x.source_game_id||!x.team||!x.opponent){skip("unsafe_identity_or_timestamp");continue}
      if(!["PTS","REB","AST","PRA"].includes(x.stat)||c.market!==x.stat||c.method!=="JOINT_2024_25_VALIDATION_RESIDUALS_20K_UNCALIBRATED"||c.calibrated!==false||!valid(x.projection)||!valid(x.actual)){skip("unsupported_market_or_model");continue}
      const p=c.modeled_more_probability,l=c.modeled_less_probability,pu=c.modeled_push_probability,side=String(c.modeled_direction).toUpperCase(),y=+(x.actual>x.line);
      if(![p,l,pu,c.modeled_selected_probability].every(v=>valid(v)&&v>=0&&v<=1)||Math.abs(p+l+pu-1)>.0002||pu!==0||!["MORE","LESS"].includes(side)||Math.abs((side==="MORE"?p:l)-c.modeled_selected_probability)>.0002||typeof x.direction_hit!=="boolean"||x.actual===x.line||x.direction_hit!==(side==="MORE"?y===1:y===0)){skip("invalid_distribution_or_grade");continue}
      rows.push({market:x.stat,game:String(x.source_game_id),player:String(x.player_id),team:x.team,start:s,capture:t,settled:ts(x.settled_at),day:day(s),p,y,side,line:x.line,actual:x.actual,base:x.projection,components:x.components||null});
    }
    return {rows:earliest(rows,x=>[x.game,x.player,x.market].join("|"),excluded),excluded};
  }
  const features=(p,beta)=>{p=clip(p);return beta?[1,Math.log(p),-Math.log(1-p)]:[1,Math.log(p/(1-p))]};
  const sig=z=>1/(1+Math.exp(-clip(z,-35,35)));
  function fit(rows,method,cutoff){
    if(method==="isotonic"){
      const blocks=[];
      for(const [p,g] of [...group(rows,x=>x.p)].sort((a,b)=>a[0]-b[0])){
        blocks.push({lo:p,hi:p,n:g.length,sum:g.reduce((s,x)=>s+x.y,0)});
        while(blocks.length>1){
          const a=blocks[blocks.length-2],b=blocks[blocks.length-1];
          if(a.sum/a.n<=b.sum/b.n)break;
          blocks.splice(-2,2,{lo:a.lo,hi:b.hi,n:a.n+b.n,sum:a.sum+b.sum});
        }
      }
      return p=>clip((blocks.find(b=>p<=b.hi)||blocks[blocks.length-1]).sum/(blocks.find(b=>p<=b.hi)||blocks[blocks.length-1]).n,.01,.99);
    }
    const beta=method==="beta",adaptive=method==="adaptive_logistic";
    const w=beta?[0,1,1]:[0,1];
    const inputs=rows.map(r=>({x:features(r.p,beta),y:r.y,w:adaptive?Math.exp(-Math.LN2*(cutoff-r.start)/(7*DAY)):1}));
    const sw=inputs.reduce((s,r)=>s+r.w,0);
    for(let i=0;i<350;i++){
      const g=w.map(()=>0);
      for(const r of inputs){const e=(sig(w.reduce((s,v,j)=>s+v*r.x[j],0))-r.y)*r.w;for(let j=0;j<w.length;j++)g[j]+=e*r.x[j]}
      for(let j=0;j<w.length;j++){w[j]-=.08*(g[j]/sw+.005*(w[j]-(j?1:0)));if(j)w[j]=Math.max(0,w[j])}
    }
    return p=>clip(sig(w.reduce((s,v,j)=>s+v*features(p,beta)[j],0)),.01,.99);
  }
  function prior(r,cutoff,targetDay,strict){
    return r.start<cutoff&&r.day<targetDay&&(r.settled!==null&&r.settled!==undefined?r.settled>r.start&&r.settled<cutoff:!strict&&r.start+3*DAY<cutoff);
  }
  const probLoss=(p,y)=>-y*Math.log(clip(p))-(1-y)*Math.log(1-clip(p));
  function probMetrics(rows,name){
    const p=x=>x.probs[name],y=x=>x.win;
    if(!rows.length)return {n:0};
    const bins=Array.from({length:10},(_,i)=>{const a=rows.filter(x=>Math.min(9,Math.floor(p(x)*10))===i);return {lower:i/10,upper:(i+1)/10,n:a.length,predicted:mean(a.map(p)),observed:mean(a.map(y))}});
    return {n:rows.length,games:uniq(rows.map(x=>x.game)),dates:uniq(rows.map(x=>x.day)),brier:mean(rows.map(x=>(p(x)-y(x))**2)),log_loss:mean(rows.map(x=>probLoss(p(x),y(x)))),ece:bins.reduce((s,b)=>s+(b.n?b.n*Math.abs(b.predicted-b.observed):0),0)/rows.length,bins};
  }
  function boot(rows,loss,iterations=1000){
    const g=[...group(rows,x=>x.day).values()].map(a=>[a.reduce((s,x)=>s+loss(x),0),a.length]);
    if(g.length<5)return null;
    let seed=12345;const rng=()=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed/4294967296};
    const samples=[];for(let i=0;i<iterations;i++){let s=0,n=0;for(let j=0;j<g.length;j++){const a=g[Math.floor(rng()*g.length)];s+=a[0];n+=a[1]}samples.push(s/n)}
    return [quant(samples,.025),quant(samples,.975)];
  }
  function calibration(rows,{strict=true,minTrain=100,minDates=2}={}){
    const arms=["logistic","beta","isotonic","adaptive_logistic"],all={},test=[];
    for(const [market,cohort] of group(rows,r=>r.market)){
      const evals=[];const folds=[];
      for(const [d,hold] of [...group(cohort,r=>r.day)].sort((a,b)=>a[0].localeCompare(b[0]))){
        const cutoff=Math.min(...hold.map(r=>r.capture));
        const train=cohort.filter(r=>prior(r,cutoff,d,strict));
        if(train.length<minTrain||uniq(train.map(r=>r.day))<minDates||uniq(train.map(r=>r.y))<2)continue;
        const models=Object.fromEntries(arms.map(a=>[a,fit(train,a,cutoff)]));
        folds.push({date:d,cutoff:new Date(cutoff).toISOString(),train_n:train.length,train_dates:uniq(train.map(r=>r.day)),test_n:hold.length,last_training_game:new Date(Math.max(...train.map(r=>r.start))).toISOString()});
        for(const r of hold){
          const orient=p=>r.side==="LESS"?1-p:p;
          const probs={raw:orient(r.p),flat:.5,...Object.fromEntries(arms.map(a=>[a,orient(models[a](r.p))]))};
          evals.push({...r,probs,win:r.side==="LESS"?1-r.y:r.y});
        }
      }
      const metrics=Object.fromEntries(["raw","flat",...arms].map(a=>[a,probMetrics(evals,a)]));
      for(const a of arms){const m=metrics[a],b=metrics.raw;
        m.delta_brier_ci95=boot(evals,x=>(x.probs[a]-x.win)**2-(x.probs.raw-x.win)**2);
        m.screen_pass=!!(m.n>=200&&m.games>=20&&m.brier<=.97*b.brier&&m.log_loss<=.98*b.log_loss);
        m.promotion_gate=!!(strict&&m.n>=1000&&m.games>=100&&m.dates>=20&&m.screen_pass&&m.ece<=.03&&m.delta_brier_ci95&&m.delta_brier_ci95[1]<0&&m.brier<metrics.flat.brier);
      }
      all[market]={available:cohort.length,folds,metrics,unscored:cohort.length-evals.length};test.push(...evals);
    }
    return {status:test.length?"WALK_FORWARD_RESEARCH":"INSUFFICIENT_TIMESTAMPED_TRAINING_DATA",strict_settlement_receipts:strict,retrospective_embargo_hours:strict?null:72,markets:all,pooled_descriptive: Object.fromEntries(["raw","flat",...arms].map(a=>[a,probMetrics(test,a)])),promotion_authorized:false};
  }
  function injuryRows(ledger){
    const rows=[],excluded={};const skip=k=>excluded[k]=(excluded[k]||0)+1;
    for(const r of ledger.records){
      const s=ts(r.event_start),t=ts(r.captured_at),i=ts(r.injury_report_issued_at),e=ts(r.settled_at);
      if(r.status!=="SETTLED"||r.research_only!==true||r.live_model_unchanged!==true){skip("not_settled_research");continue}
      if([s,t,i,e].some(v=>v===null)||!(i<=t&&t<s&&s<e)||!r.injury_source_pdf||!r.verified_out_teammate_id||!r.player_id||!r.game||!r.team){skip("missing_provenance");continue}
      if(![r.baseline_minutes,r.scenario_minutes,r.actual_minutes].every(v=>valid(v)&&v>=0&&v<=60)){skip("invalid_minutes");continue}
      const b=r.baseline_minutes,c=r.scenario_minutes;
      rows.push({game:r.game+"|"+r.event_start,player:r.player_id,market:"MIN",team:r.team,start:s,capture:t,settled:e,day:day(s),actual:r.actual_minutes,base:b,arms:{scenario:c,shrink25:b+.25*(c-b),shrink50:b+.5*(c-b)}});
    }
    return {rows:earliest(rows,x=>x.game+"|"+x.player,excluded),excluded};
  }
  function nflPaired(ledger,schedule){
    const games=new Map(schedule.games.map(g=>[g.game_id,g])),rows=[],excluded={};const skip=k=>excluded[k]=(excluded[k]||0)+1;
    for(const r of ledger.records){
      const g=games.get(r.game_id),s=ts(g?.kickoff_utc),t=ts(r.captured_at);
      if(r.status!=="graded"||g?.status!=="final"){skip("not_final");continue}
      if(s===null||t===null||t>=s||!r.player_id||!r.team||!r.opponent||r.team===r.opponent||![g.home,g.away].includes(r.team)||![g.home,g.away].includes(r.opponent)||!/^[0-9a-f]{64}$/.test(r.frozen_receipt_sha256||"")){skip("invalid_receipt");continue}
      const a=r.arms||{},b=a.baseline?.projection,l=a.long?.projection,c=a.recent?.projection;
      if(![r.actual,b,l,c].every(v=>valid(v)&&v>=0)||r.target!=="REC_YDS"){skip("invalid_market_values");continue}
      rows.push({game:r.game_id,player:r.player_id,team:r.team,market:r.target,start:s,capture:t,settled:ts(r.settled_at),day:day(s),actual:r.actual,base:b,arms:{long:l,recent:c,shrink50:.5*(b+c)}});
    }
    return {rows:earliest(rows,x=>x.game+"|"+x.player+"|"+x.market,excluded),excluded};
  }
  function points(rows){
    if(!rows.length)return {n:0};
    const report={n:rows.length,games:uniq(rows.map(r=>r.game)),dates:uniq(rows.map(r=>r.day)),arms:{}};
    const pred=(r,a)=>a==="baseline"?r.base:r.arms[a];
    const e=(r,a)=>pred(r,a)-r.actual;
    for(const a of ["baseline",...Object.keys(rows[0].arms)]){
      const mae=mean(rows.map(r=>Math.abs(e(r,a)))),rmse=Math.sqrt(mean(rows.map(r=>e(r,a)**2)));
      const ci=a==="baseline"?null:boot(rows,r=>Math.abs(e(r,a))-Math.abs(e(r,"baseline")));
      const b=report.arms.baseline;
      const paired=rows.filter(r=>valid(pred(r,a)));
      if(paired.length!==rows.length)throw Error("nonpaired prediction");
      const interval=[];
      for(const [d,hold] of group(rows,r=>r.day)){
        const cutoff=Math.min(...hold.map(r=>r.capture));
        const train=rows.filter(r=>prior(r,cutoff,d,true));
        if(train.length<100||uniq(train.map(r=>r.day))<5)continue;
        const rad=quant(train.map(r=>Math.abs(e(r,a))),Math.min(1,Math.ceil((train.length+1)*.9)/train.length));
        for(const r of hold)interval.push({hit:Math.abs(e(r,a))<=rad,width:2*rad});
      }
      report.arms[a]={mae,rmse,mae_delta_ci95:ci,interval90:{n:interval.length,coverage:mean(interval.map(x=>+x.hit)),mean_width:mean(interval.map(x=>x.width))},screen_pass:a!=="baseline"&&rows.length>=200&&report.games>=20&&mae<=b.mae*(rows[0].market==="MIN"?.95:.97)&&rmse<=b.rmse,promotion_gate:false};
    }
    return report;
  }
  // Optional verified historical player-game data. A source name alone is not permission.
  function knownHistory(history,cutoff){
    return history.filter(r=>r.authorized===true&&r.final_verified===true&&typeof r.source==="string"&&r.source&&ts(r.game_start)!==null&&ts(r.settled_at)!==null&&ts(r.game_start)<ts(r.settled_at)&&ts(r.settled_at)<cutoff);
  }
  function nbaRotation(roster,history,request){
    const cutoff=ts(request.forecast_at),start=ts(request.game_start),issued=ts(request.roster_observed_at);
    if([cutoff,start,issued].some(v=>v===null)||!(issued<=cutoff&&cutoff<start)||request.roster_complete!==true||request.authorized!==true||!request.source||!request.team||!Array.isArray(roster)||uniq(roster.map(x=>x.player_id))!==roster.length)return {status:"BLOCKED_UNVERIFIED_ROSTER"};
    if(roster.some(r=>!r.player_id||!["ACTIVE","OUT"].includes(r.scenario_status)||r.availability_verified!==true))return {status:"BLOCKED_UNRESOLVED_AVAILABILITY"};
    const h=knownHistory(history,cutoff).filter(r=>r.team===request.team);
    const active=roster.filter(r=>r.scenario_status==="ACTIVE"),out=roster.filter(r=>r.scenario_status==="OUT").map(r=>r.player_id);
    if(active.length<5)return {status:"BLOCKED_TOO_FEW_PLAYERS"};
    const players=[];
    for(const p of active){
      const priorRows=earliest(h.filter(r=>r.player_id===p.player_id&&valid(r.minutes)&&r.minutes>0&&r.minutes<=60).map(r=>({...r,capture:ts(r.settled_at)})),r=>r.game_id).sort((a,b)=>ts(a.game_start)-ts(b.game_start));
      if(priorRows.length<8)return {status:"BLOCKED_INSUFFICIENT_PLAYER_HISTORY",player:p.player_id};
      const last=n=>priorRows.slice(-n),m=n=>mean(last(n).map(r=>r.minutes)),raw=.5*m(3)+.3*m(5)+.2*m(10);
      let adjustment=0,support=0;const rates={};
      // Use one predeclared OUT player only when historical active/out labels were verified.
      const teammate=out.slice().sort()[0],withT=priorRows.filter(r=>r.lineup_labels_verified===true&&r.verified_active_teammates?.includes(teammate)),withoutT=priorRows.filter(r=>r.lineup_labels_verified===true&&r.verified_out_teammates?.includes(teammate));
      if(teammate&&withT.length>=5&&withoutT.length>=5){adjustment=clip(.25*(mean(withoutT.map(r=>r.minutes))-mean(withT.map(r=>r.minutes))),-1.5,1.5);support=1}
      for(const stat of ["PTS","REB","AST"]){
        const g=last(10).filter(r=>valid(r[stat])&&r[stat]>=0);
        if(g.length<8)continue;
        let rate=g.reduce((s,r)=>s+r[stat],0)/g.reduce((s,r)=>s+r.minutes,0);
        const w=withT.filter(r=>valid(r[stat])),wo=withoutT.filter(r=>valid(r[stat]));
        if(support&&w.length>=5&&wo.length>=5){const rateOf=a=>a.reduce((s,r)=>s+r[stat],0)/a.reduce((s,r)=>s+r.minutes,0);rate=Math.max(0,rate+clip(.25*(rateOf(wo)-rateOf(w)),-.08*rate,.08*rate))}
        rates[stat]=rate;
      }
      players.push({player:p.player_id,minutes:clip(raw+adjustment,0,48),historical_label_support:support,rates});
    }
    // Allocate exactly 240 regulation minutes, respecting 48-minute caps. No observed target-game minutes used.
    let lo=0,hi=1;const total=f=>players.reduce((s,p)=>s+Math.min(48,p.minutes*f),0);
    while(total(hi)<240&&hi<1e6)hi*=2;
    if(total(hi)<240-1e-7)return {status:"BLOCKED_INFEASIBLE_MINUTES"};
    for(let k=0;k<70;k++){const m=(lo+hi)/2;if(total(m)<240)lo=m;else hi=m}
    for(const p of players){p.minutes=Math.min(48,p.minutes*hi);p.projections=Object.fromEntries(Object.entries(p.rates).map(([k,v])=>[k,p.minutes*v]));if(["PTS","REB","AST"].every(k=>valid(p.projections[k])))p.projections.PRA=p.projections.PTS+p.projections.REB+p.projections.AST}
    return {status:"RESEARCH_ONLY",team_minutes:players.reduce((s,p)=>s+p.minutes,0),players,excluded_out:out,production_approved:false};
  }
  function nflOpportunity(history,request){
    const cutoff=ts(request.forecast_at),start=ts(request.game_start);
    if(cutoff===null||start===null||cutoff>=start||!request.player_id||!request.team)return {status:"BLOCKED_UNVERIFIED_REQUEST"};
    const h=knownHistory(history,cutoff).filter(r=>r.team===request.team&&r.player_id===request.player_id&&r.participation_verified===true&&r.game_id&&valid(r.snaps)&&valid(r.team_snaps)&&r.team_snaps>0&&r.snaps>=0&&r.snaps<=r.team_snaps&&valid(r.team_dropbacks)&&r.team_dropbacks>=0&&r.team_dropbacks<=r.team_snaps&&valid(r.targets)&&r.targets>=0&&r.targets<=r.team_dropbacks&&valid(r.receptions)&&r.receptions>=0&&r.receptions<=r.targets&&valid(r.receiving_yards)).map(r=>({...r,capture:ts(r.settled_at)}));
    const a=earliest(h,r=>r.game_id).sort((x,y)=>ts(x.game_start)-ts(y.game_start)).slice(-10);
    if(a.length<5)return {status:"BLOCKED_INSUFFICIENT_VERIFIED_PARTICIPATION",games:a.length};
    const sum=k=>a.reduce((s,r)=>s+r[k],0),avg=k=>sum(k)/a.length,ratio=(n,d)=>d>0?n/d:null;
    const teamSnaps=avg("team_snaps"),dropbacks=avg("team_dropbacks"),snaps=teamSnaps*ratio(sum("snaps"),sum("team_snaps")),targetShare=ratio(sum("targets"),sum("team_dropbacks"));
    if(targetShare===null)return {status:"BLOCKED_ZERO_PASSING_VOLUME"};
    let targets=dropbacks*targetShare,routes=null,routeMethod="NO_VERIFIED_ROUTES_USE_TARGET_SHARE_PROXY";
    const tracked=a.filter(r=>r.routes_verified===true&&valid(r.routes)&&r.routes>=r.targets&&r.routes<=r.snaps&&r.routes<=r.team_dropbacks);
    if(tracked.length>=5){
      const agg=k=>tracked.reduce((s,r)=>s+r[k],0),rs=ratio(agg("routes"),agg("team_dropbacks")),tr=ratio(agg("targets"),agg("routes"));
      if(rs!==null&&tr!==null){routes=Math.min(snaps,dropbacks*rs);targets=.5*targets+.5*routes*tr;routeMethod="VERIFIED_PAST_ROUTES"}
    }
    const catchRate=(sum("receptions")+1)/(sum("targets")+2),ypr=ratio(sum("receiving_yards"),sum("receptions"));
    return {status:"RESEARCH_ONLY",games:a.length,snaps,routes,route_method:routeMethod,verified_route_games:tracked.length,targets,receptions:targets*catchRate,receiving_yards:ypr===null?null:Math.max(0,targets*catchRate*ypr),baseline_yards:mean(a.slice(-5).map(r=>r.receiving_yards)),production_approved:false};
  }
  // Draw entire residual vectors, never mix individual components across the paired candidate.
  function jointResiduals(records,request){
    const cutoff=ts(request.forecast_at),start=ts(request.game_start),dims=request.dimensions;
    if(cutoff===null||start===null||cutoff>=start||!Array.isArray(dims)||!dims.length||uniq(dims)!==dims.length||!dims.every(k=>valid(request.projections?.[k])))return {status:"BLOCKED_INVALID_REQUEST"};
    const raw=knownHistory(records,cutoff).filter(r=>r.forecast_frozen_verified===true&&ts(r.forecast_at)!==null&&ts(r.forecast_at)<ts(r.game_start)&&r.game_id&&dims.every(k=>valid(r.residuals?.[k]))).map(r=>({...r,capture:ts(r.forecast_at)}));
    const a=earliest(raw,r=>r.game_id+"|"+(r.vector_id||""));
    if(a.length<100||uniq(a.map(r=>r.game_id))<20)return {status:"BLOCKED_INSUFFICIENT_PAIRED_RESIDUALS",n:a.length};
    const draws=a.map(r=>dims.map(k=>Math.max(0,request.projections[k]+r.residuals[k])));
    const total=draws.map(v=>v.reduce((s,x)=>s+x,0));
    // Continuous residual draws are rounded to integer counts only for explicitly discrete stats.
    const values=request.integer_counts===true?draws.map(v=>v.reduce((s,x)=>s+Math.round(x),0)):total;
    const lines=(request.lines||[]).filter(valid).map(line=>({line,more:mean(values.map(v=>+(v>line))),less:mean(values.map(v=>+(v<line))),push:mean(values.map(v=>+(v===line)))}));
    return {status:"RESEARCH_ONLY",n:a.length,games:uniq(a.map(r=>r.game_id)),mean:mean(values),interval90:[quant(values,.05),quant(values,.95)],lines,production_approved:false};
  }
  function opportunityReplay(history){
    const out={};const rows=history.filter(r=>r.final_verified===true&&r.authorized===true&&r.participation_verified===true&&r.game_id&&r.player_id&&ts(r.forecast_at)!==null&&ts(r.game_start)!==null&&ts(r.forecast_at)<ts(r.game_start)&&ts(r.settled_at)>ts(r.game_start));
    const unique=earliest(rows.map(r=>({...r,capture:ts(r.forecast_at)})),r=>r.game_id+"|"+r.player_id);
    for(const r of unique){
      const pred=nflOpportunity(history,{team:r.team,player_id:r.player_id,forecast_at:r.forecast_at,game_start:r.game_start});
      if(pred.status!=="RESEARCH_ONLY")continue;
      const h=knownHistory(history,r.capture).filter(x=>x.team===r.team&&x.player_id===r.player_id&&x.participation_verified===true).map(x=>({...x,capture:ts(x.settled_at)}));
      const past=earliest(h,x=>x.game_id).sort((a,b)=>ts(a.game_start)-ts(b.game_start)).slice(-5);
      for(const k of ["snaps","routes","targets","receptions","receiving_yards"]){
        const vals=past.filter(x=>k!=="routes"||x.routes_verified===true).map(x=>x[k]);
        if(!valid(r[k])||!valid(pred[k])||vals.length<5||!vals.every(valid)||(k==="routes"&&r.routes_verified!==true))continue;
        (out[k]??=[]).push({game:r.game_id,market:k,day:day(ts(r.game_start)),capture:r.capture,start:ts(r.game_start),settled:ts(r.settled_at),actual:r[k],base:mean(vals),arms:{opportunity:pred[k]}});
      }
    }
    return Object.fromEntries(Object.entries(out).map(([k,a])=>[k,points(a)]));
  }
  function run(data){
    const nba=nbaRows(data.nba),injury=injuryRows(data.injury),nfl=nflPaired(data.nflPaired,data.schedule);
    const nc=data.nflProb||[];
    return {schema:"FORECAST_VALIDATION_20261226_V1",production_changed:false,production_approval:false,source_note:"Archived research baseline, not confirmed live production predictions. UTC date-blocked evaluation; missing settlement timestamps permit embargoed retrospective analysis only.",nba_calibration:{eligible:nba.rows.length,excluded:nba.excluded,strict:calibration(nba.rows),retrospective:calibration(nba.rows,{strict:false})},nba_injury_minutes:{excluded:injury.excluded,comparison:points(injury.rows)},nfl_receiving_yards:{excluded:nfl.excluded,comparison:points(nfl.rows)},nfl_probability_existing_audit:{summary:data.nflAudit.summary,bins:data.nflAudit.bins,source:"docs/nfl/data/prospective_calibration_2026.json",refit: nc.length?calibration(nc,{strict:false}):null,refit_blocker:nc.length?null:"Raw 104 MB graded CSV not supplied to this execution; aggregate bins cannot be used for chronological model fitting."},nfl_opportunity_replay:data.opportunities?opportunityReplay(data.opportunities):null,remaining_blockers:["No independently timestamped historical NBA lineup availability or complete verified pretip roster supplied for rotation replay.","No normalized, authorized full player route/snap history supplied for opportunity replay.","No independently frozen matched residual vectors supplied for joint simulation replay.","Standard-only archived observations: no verified comparable Goblin thresholds in this evaluation.","No untouched prospective confirmation after experimental model selection."]};
  }
  function selftest(){
    let n=0;const check=(ok,label)=>{if(!ok)throw Error("FAIL "+label);n++};
    const rows=Array.from({length:600},(_,i)=>{const d=Date.UTC(2025,0,1+Math.floor(i/30));return {market:"PTS",game:"g"+Math.floor(i/3),day:day(d),start:d+20*3600000,capture:d+10*3600000,settled:d+23*3600000,p:.8,y:i%2,side:"MORE"}});
    const c=calibration(rows,{strict:true});check(c.markets.PTS.metrics.logistic.n>0,"walk forward");
    check(c.markets.PTS.metrics.logistic.brier<c.markets.PTS.metrics.raw.brier,"synthetic overconfidence correction");
    check(c.markets.PTS.folds.every(f=>Date.parse(f.last_training_game)<Date.parse(f.cutoff)),"strict time order");
    check(calibration(rows.map(r=>({...r,settled:null}))).pooled_descriptive.raw.n===0,"missing grade timestamps fail closed");
    check(calibration(rows.map(r=>({...r,settled:r.start+100*DAY}))).pooled_descriptive.raw.n===0,"future grade rejected");
    check(calibration(rows.map(r=>({...r,settled:null})),{strict:false}).markets.PTS.metrics.logistic.promotion_gate===false,"retrospective gate closed");
    check(earliest([{capture:1,v:1},{capture:1,v:2}],()=>1).length===0,"conflicting duplicate");
    check(earliest([{capture:1,v:1},{capture:2,v:2}],()=>1)[0].v===1,"earliest not best");
    check(nbaRows({status:"FROZEN_NEW_AI_ALL_MARKET",records:[{grade:"EXCLUDED_VERIFIED_DNP"}]}).rows.length===0,"DNP excluded");
    check(nflOpportunity([],{forecast_at:"2026-01-01T01:00:00Z",game_start:"2026-01-01T00:00:00Z"}).status.startsWith("BLOCKED"),"postgame request blocked");
    const history=[],roster=Array.from({length:8},(_,i)=>({player_id:String(i),scenario_status:i===7?"OUT":"ACTIVE",availability_verified:true}));
    for(let d=1;d<=10;d++)for(let p=0;p<8;p++)history.push({authorized:true,final_verified:true,source:"synthetic",game_id:"g"+d,game_start:new Date(Date.UTC(2025,0,d,12)).toISOString(),settled_at:new Date(Date.UTC(2025,0,d,18)).toISOString(),team:"A",player_id:String(p),minutes:30,PTS:12,REB:5,AST:4});
    const request={authorized:true,source:"synthetic",team:"A",roster_complete:true,roster_observed_at:"2025-01-12T00:00:00Z",forecast_at:"2025-01-12T01:00:00Z",game_start:"2025-01-12T02:00:00Z"};
    const rot=nbaRotation(roster,history,request);check(rot.status==="RESEARCH_ONLY"&&Math.abs(rot.team_minutes-240)<1e-6&&rot.players.every(p=>p.minutes<=48)&&!rot.players.some(p=>p.player==="7"),"regulation minute constraint");
    check(nbaRotation(roster,history,{...request,roster_complete:false}).status.startsWith("BLOCKED"),"incomplete roster");
    const nfl=history.filter(r=>r.player_id==="0").map(r=>({...r,participation_verified:true,snaps:40,team_snaps:65,team_dropbacks:35,targets:6,receptions:4,receiving_yards:50}));
    const opp=nflOpportunity(nfl,{...request,player_id:"0"});check(opp.status==="RESEARCH_ONLY"&&opp.routes===null&&opp.targets===6,"no invented routes");
    const tracked=nfl.map(r=>({...r,routes:25,routes_verified:true}));
    check(nflOpportunity(tracked,{...request,player_id:"0"}).routes===25,"verified routes accepted");
    check(nflOpportunity(tracked.map(r=>({...r,authorized:false})),{...request,player_id:"0"}).status.startsWith("BLOCKED"),"authorization enforced");
    const residuals=Array.from({length:120},(_,i)=>({...history[0],game_id:"j"+i,forecast_frozen_verified:true,forecast_at:"2025-01-01T01:00:00Z",residuals:{PTS:i%2?5:-5,REB:i%2?2:-2}}));
    const j=jointResiduals(residuals,{...request,dimensions:["PTS","REB"],projections:{PTS:15,REB:5},integer_counts:true,lines:[15,20,25]});
    check(j.status==="RESEARCH_ONLY"&&j.lines[0].more>=j.lines[1].more&&j.lines[1].more>=j.lines[2].more,"coherent thresholds");
    check(j.lines.every(x=>Math.abs(x.more+x.less+x.push-1)<1e-9),"probabilities sum");
    check(j.interval90[0]===13&&j.interval90[1]===27,"paired residual dependence");
    check(jointResiduals(residuals.slice(0,10),{...request,dimensions:["PTS","REB"],projections:{PTS:15,REB:5}}).status.startsWith("BLOCKED"),"minimum residual sample");
    return {passed:n,failed:0,fixture_type:"synthetic guardrail checks; not live accuracy"};
  }
  return {run,selftest,nbaRows,calibration,injuryRows,nflPaired,nbaRotation,nflOpportunity,jointResiduals,opportunityReplay};
}
const lab=createLab();
module.exports=lab;
if(require.main===module){
 const fs=require('node:fs'),path=require('node:path');
 if(process.argv.includes('--selftest')){console.log(JSON.stringify(lab.selftest(),null,2));process.exit(0)}
 const root=path.resolve(__dirname,'../..');
 const paths={"nba":"docs/lagged_matchup_all_market_ledger.json","injury":"docs/injury_minutes_ledger.json","nflPaired":"docs/nfl/data/recent_catch_rate_paired_2026.json","schedule":"docs/nfl/data/schedule_2026.json","nflAudit":"docs/nfl/data/prospective_calibration_2026.json"};
 const data=Object.fromEntries(Object.entries(paths).map(([k,p])=>[k,JSON.parse(fs.readFileSync(path.join(root,p),'utf8'))]));
 for(const [arg,key] of [['--nfl-prob-json','nflProb'],['--opportunity-json','opportunities']]){const i=process.argv.indexOf(arg);if(i>=0)data[key]=JSON.parse(fs.readFileSync(process.argv[i+1],'utf8'))}
 const result=lab.run(data);result.guardrail_tests=lab.selftest();console.log(JSON.stringify(result,null,2));
}
