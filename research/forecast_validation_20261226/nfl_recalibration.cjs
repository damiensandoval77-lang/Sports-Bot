'use strict';
// Offline, read-only validation. Never publishes model changes.
function createNFLCalibration(){
  const DAY=864e5,mean=a=>a.length?a.reduce((s,v)=>s+v,0)/a.length:null;
  const valid=x=>typeof x==="number"&&Number.isFinite(x);
  const clip=(x,l=1e-6,h=1-1e-6)=>Math.max(l,Math.min(h,x));
  const group=(a,f)=>{const m=new Map;for(const x of a){const k=f(x);if(!m.has(k))m.set(k,[]);m.get(k).push(x)}return m};
  const uniq=a=>new Set(a).size;
  const quant=(a,p)=>{const s=[...a].sort((a,b)=>a-b);return s[Math.max(0,Math.min(s.length-1,Math.ceil(p*s.length)-1))]??null};
  function eligible(records){
    const rows=[],excluded={invalid:0,repeated:0,ambiguous_earliest:0};
    for(const r of records){
      if(!r.game||!r.player||!r.market||!r.cohort||!r.model||!valid(r.p)||r.p<0||r.p>1||![0,1].includes(r.y)||!valid(r.start)||!valid(r.capture)||r.capture>=r.start||!valid(r.line)||r.day!==new Date(r.start).toISOString().slice(0,10)||!(r.settled===null||valid(r.settled)&&r.settled>r.start)||![r.p_more,r.p_less,r.p_push].every(p=>valid(p)&&p>=0&&p<=1)||Math.abs(r.p_more+r.p_less+r.p_push-1)>1e-8||!["MORE","LESS"].includes(r.side)||Math.abs(r.p-(r.side==="MORE"?r.p_more:r.p_less))>1e-8||!valid(r.actual)||r.y!==+(r.side==="MORE"?r.actual>r.line:r.actual<r.line)||r.push!==+(r.actual===r.line)){excluded.invalid++;continue}
      rows.push({...r,pool:[r.model,r.cohort,Number.isInteger(r.line)?"integer":"non_integer"].join("|")});
    }
    const result=[];
    for(const g of group(rows,r=>[r.game,r.player,r.market].join("|")).values()){
      g.sort((a,b)=>a.capture-b.capture);
      const first=g.filter(r=>r.capture===g[0].capture);
      if(first.some(r=>JSON.stringify(r)!==JSON.stringify(first[0]))){excluded.ambiguous_earliest+=g.length;continue}
      result.push(first[0]);excluded.repeated+=g.length-1;
    }
    return {rows:result,excluded};
  }
  const sigmoid=z=>1/(1+Math.exp(-clip(z,-35,35)));
  const feat=(p,beta)=>{p=clip(p);return beta?[1,Math.log(p),-Math.log1p(-p)]:[1,Math.log(p/(1-p))]};
  function fit(rows,kind,cutoff){
    if(kind==="isotonic"){
      const blocks=[];
      for(const [p,g] of [...group(rows,r=>r.p)].sort((a,b)=>a[0]-b[0])){
        blocks.push({hi:p,n:g.length,y:g.reduce((s,r)=>s+r.y,0)});
        while(blocks.length>1){const a=blocks.at(-2),b=blocks.at(-1);if(a.y/a.n<=b.y/b.n)break;blocks.splice(-2,2,{hi:b.hi,n:a.n+b.n,y:a.y+b.y})}
      }
      return p=>{const b=blocks.find(b=>p<=b.hi)||blocks.at(-1);return clip(b.y/b.n,.01,.99)};
    }
    const beta=kind==="beta",adapt=kind==="adaptive",w=beta?[0,1,1]:[0,1];
    const inputs=rows.map(r=>({x:feat(r.p,beta),y:r.y,wt:adapt?Math.exp(-Math.LN2*(cutoff-r.start)/(14*DAY)):1}));
    const sw=inputs.reduce((s,r)=>s+r.wt,0);
    for(let t=0;t<400;t++){
      const grad=w.map(()=>0);
      for(const r of inputs){const e=(sigmoid(w.reduce((s,v,j)=>s+v*r.x[j],0))-r.y)*r.wt;for(let j=0;j<w.length;j++)grad[j]+=e*r.x[j]}
      for(let j=0;j<w.length;j++){w[j]-=.08*(grad[j]/sw+.005*(w[j]-(j?1:0)));if(j)w[j]=Math.max(0,w[j])}
    }
    return p=>clip(sigmoid(w.reduce((s,v,j)=>s+v*feat(p,beta)[j],0)),.01,.99);
  }
  const names=["raw","flat","empirical","logistic","beta","isotonic","adaptive","hierarchical"];
  const loss=(p,y)=>-y*Math.log(clip(p))-(1-y)*Math.log1p(-clip(p));
  function bootstrap(rows,delta){
    const g=[...group(rows,r=>r.day).values()].map(a=>[a.reduce((s,r)=>s+delta(r),0),a.length]);if(g.length<5)return null;
    let seed=12526;const rnd=()=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed/2**32};
    const out=[];for(let i=0;i<1000;i++){let s=0,n=0;for(let j=0;j<g.length;j++){const x=g[Math.floor(rnd()*g.length)];s+=x[0];n+=x[1]}out.push(s/n)}
    return [quant(out,.025),quant(out,.975)];
  }
  function metrics(rows,arm){
    if(!rows.length)return {n:0};
    const p=r=>r.pred[arm];
    const bins=Array.from({length:10},(_,i)=>{const a=rows.filter(r=>Math.min(9,Math.floor(p(r)*10))===i);return {lo:i/10,hi:(i+1)/10,n:a.length,predicted:mean(a.map(p)),observed:mean(a.map(r=>r.y))}});
    return {n:rows.length,games:uniq(rows.map(r=>r.game)),dates:uniq(rows.map(r=>r.day)),brier:mean(rows.map(r=>(p(r)-r.y)**2)),log_loss:mean(rows.map(r=>loss(p(r),r.y))),ece:bins.reduce((s,b)=>s+(b.n?b.n*Math.abs(b.predicted-b.observed):0),0)/rows.length,bins,delta_brier_ci95:arm==="raw"?null:bootstrap(rows,r=>(p(r)-r.y)**2-(r.p-r.y)**2)};
  }
  function aggregate(rows){
    const arms=Object.fromEntries(names.map(k=>[k,metrics(rows,k)])),base=arms.raw;
    for(const k of names.slice(3)){
      const a=arms[k];
      a.screen_pass=!!(a.n>=200&&a.games>=20&&a.brier<=base.brier*.97&&a.log_loss<=base.log_loss*.98&&a.brier<arms.flat.brier&&a.brier<arms.empirical.brier);
      a.acceptance_threshold_pass=!!(a.screen_pass&&a.n>=1000&&a.games>=100&&a.dates>=20&&a.ece<=.03&&a.delta_brier_ci95&&a.delta_brier_ci95[1]<0);
      a.production_approved=false;
    }
    return arms;
  }
  function runMode(records,strict){
    const out=[],folds=[],blocked=[];
    // Pooling never crosses model family, attestation cohort, or push/line type.
    // A separate local-market fit is shrunk toward the matched cohort fit.
    for(const [pool,rs] of group(records,r=>r.pool)){
      const targets=strict?rs.filter(r=>r.settled!==null):rs;
      for(const [day,hold] of [...group(targets,r=>r.day)].sort((a,b)=>a[0].localeCompare(b[0]))){
        const cutoff=Math.min(...hold.map(r=>r.capture));
        const train=rs.filter(r=>r.day<day&&r.start<cutoff&&(r.settled!==null?r.settled<cutoff:!strict&&r.start+3*DAY<cutoff));
        if(train.length<100||uniq(train.map(r=>r.day))<2||uniq(train.map(r=>r.y))<2){blocked.push({pool,day,test_n:hold.length,train_n:train.length});continue}
        const fitted=Object.fromEntries(["logistic","beta","isotonic","adaptive"].map(a=>[a,fit(train,a,cutoff)]));
        const baseRate=clip((train.reduce((s,r)=>s+r.y,0)+1)/(train.length+2));
        folds.push({pool,day,cutoff:new Date(cutoff).toISOString(),train_n:train.length,train_dates:uniq(train.map(r=>r.day)),train_receipt_n:train.filter(r=>r.settled!==null).length,test_n:hold.length,last_training_game:new Date(Math.max(...train.map(r=>r.start))).toISOString(),latest_training_receipt:train.some(r=>r.settled!==null)?new Date(Math.max(...train.filter(r=>r.settled!==null).map(r=>r.settled))).toISOString():null});
        for(const [market,subset] of group(hold,r=>r.market)){
          const local=train.filter(r=>r.market===market),supported=local.length>=50&&uniq(local.map(r=>r.day))>=2&&uniq(local.map(r=>r.y))>=2;
          const localFit=supported?fit(local,"logistic",cutoff):null,weight=supported?local.length/(local.length+150):0;
          for(const r of subset){
            const log=fitted.logistic(r.p);
            out.push({...r,pred:{raw:r.p,flat:.5,empirical:baseRate,logistic:log,beta:fitted.beta(r.p),isotonic:fitted.isotonic(r.p),adaptive:fitted.adaptive(r.p),hierarchical:localFit?weight*localFit(r.p)+(1-weight)*log:log}});
          }
        }
      }
    }
    return {status:out.length?(strict?"RECEIPT_MATCHED_CHRONOLOGICAL_REPLAY":"EMBARGOED_RETROSPECTIVE_REPLAY"):"INSUFFICIENT_TRAINING",strict_receipts:strict,eligible_targets:strict?records.filter(r=>r.settled!==null).length:records.length,scored:out.length,blocked_n:blocked.reduce((s,r)=>s+r.test_n,0),folds,blocked,overall:aggregate(out),by_market:Object.fromEntries([...group(out,r=>r.market)].map(([k,v])=>[k,aggregate(v)])),by_pool:Object.fromEntries([...group(out,r=>r.pool)].map(([k,v])=>[k,aggregate(v)]))};
  }
  function run(evidence){
    if(evidence.summary.audit_reconciled!==true||evidence.records.length!==evidence.summary.accepted)throw Error("archive audit not reconciled");
    const {rows,excluded}=eligible(evidence.records);
    return {schema:"NFL_CALIBRATION_FULL_ARCHIVE_V2",source:evidence.summary,unique_player_game_market:rows.length,strict_receipt_eligible:rows.filter(r=>r.settled!==null).length,additional_exclusions:excluded,strict:runMode(rows,true),retrospective:runMode(rows,false),production_approved:false,limitations:["Selected-side unconditional win; pushes are non-wins, not discarded. This binary calibration is not a certified joint over/under/push distribution.","Only independently matched ESPN final-stat receipt timestamps qualify for the strict mode; other outcomes appear only in the 72-hour embargoed mode.","Same historical cohort is used to compare candidate methods; selecting a winner still requires untouched prospective confirmation.","Earliest eligible player-game-market is retained; alternative line duplicates and simultaneous conflicts are not counted as independent outcomes.","UTC date blocking and exact receipt times prevent known outcome leakage but cannot reconstruct omitted original data access or prospective capture. All comparisons remain research only."]};
  }
  function selftest(){
    let n=0;const check=(v,label)=>{if(!v)throw Error(label);n++};
    const records=Array.from({length:300},(_,i)=>{const d=Date.UTC(2025,0,1+Math.floor(i/30)),actual=i%2;return {market:"REC",game:"g"+i,player:"p",model:"model",cohort:"attested",line:.5,actual,start:d+20*3600000,capture:d+5*3600000,settled:d+23*3600000,day:new Date(d).toISOString().slice(0,10),p:.8,y:actual,side:"MORE",push:0,p_more:.8,p_less:.2,p_push:0}});
    const e={summary:{audit_reconciled:true,accepted:records.length},records};
    const result=run(e);
    check(result.strict.scored>0,"strict replay");
    check(result.strict.overall.logistic.brier<result.strict.overall.raw.brier,"overconfidence correction");
    check(result.strict.folds.every(f=>Date.parse(f.latest_training_receipt)<Date.parse(f.cutoff)&&f.train_n===f.train_receipt_n),"no future settlements");
    check(run({...e,records:records.map(r=>({...r,settled:null}))}).strict.scored===0,"no assumed timestamps");
    check(run({...e,records:records.map(r=>({...r,settled:r.start+100*DAY}))}).strict.scored===0,"future receipts blocked");
    check(eligible([records[0],{...records[0],capture:records[0].capture+1}]).rows.length===1,"earliest outcome");
    check(eligible([records[0],{...records[0],line:1.5}]).rows.length===0,"conflicting same-time quote");
    check(eligible([{...records[0],p_push:.2}]).rows.length===0,"invalid distribution");
    check(!result.production_approved,"no promotion");
    return {passed:n,failed:0,synthetic_only:true};
  }
  return {run,selftest};
}
const lab=createNFLCalibration();module.exports=lab;
if(require.main===module){const fs=require('node:fs');if(process.argv.includes('--selftest'))console.log(JSON.stringify(lab.selftest(),null,2));else {const evidence=JSON.parse(fs.readFileSync(process.argv[2]||require('node:path').join(__dirname,'nfl_probability_evidence.json'),'utf8'));console.log(JSON.stringify({...lab.run(evidence),tests:lab.selftest()},null,2))}}
