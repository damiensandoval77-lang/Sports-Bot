/* Exact frozen comparisons for display only. This module never promotes picks or grades. */
((root)=>{
 "use strict";
 const method="CHRONOLOGICAL_VALIDATION_EMPIRICAL_RESIDUALS_UNCALIBRATED";
 const stats={player_points:"PTS",player_rebounds:"REB",player_assists:"AST",player_points_rebounds_assists:"PRA"};
 const t=x=>Date.parse(x||""),finite=x=>typeof x==="number"&&Number.isFinite(x);
 const norm=x=>String(x||"").normalize("NFKD").toLowerCase().replace(/[^a-z0-9]/g,"");
 const team=x=>norm(x)==="laclippers"?"losangelesclippers":norm(x);
 const pair=x=>typeof x==="string"?x.split(" @ ").map(team):[];
 const samePair=(a,b)=>{const aa=pair(a),bb=pair(b);return aa.length===2&&aa[0]&&aa[1]&&aa[0]!==aa[1]&&aa[0]===bb[0]&&aa[1]===bb[1];};
 const sha=x=>typeof x==="string"&&/^[a-f0-9]{64}$/.test(x);
 function identity(q,x){
  if(x.identity_method==="UNIQUE_EXACT_FULL_NAME_TEAM_FIXTURE_STAT")return norm(q.player)===norm(x.forecast_player);
  const a=x.identity_alias;
  return x.identity_method==="EXPLICIT_OFFICIAL_PLAYER_ALIAS"&&norm(q.player)==="derrickjones"&&
   norm(x.forecast_player)==="derrickjonesjr"&&x.player_id==="1627884"&&x.team==="LAC"&&
   a?.player_id===x.player_id&&a.team===x.team&&norm(a.player)==="derrickjonesjr"&&
   t(a.observed_at)===Date.parse("2026-12-14T00:16:31Z")&&t(a.observed_at)<=t(x.attached_at)&&
   Array.isArray(a.sources)&&a.sources.includes("https://www.nba.com/player/1627884/derrick-jones-jr")&&
   a.sources.includes("https://www.nba.com/clippers/player/1627884/derrick-jones-jr");
 }
 function lean(line,projection){
  if(!finite(line)||!finite(projection))return {text:"No projection",color:"neutral",side:null};
  if(Math.abs(projection-line)<=.25+1e-9)return {text:"Pass",color:"neutral",side:null};
  return projection>line?{text:"Over",color:"over",side:"MORE"}:{text:"Under",color:"under",side:"LESS"};
 }
 const note=(asOf,push)=>"Uncalibrated model estimate for the displayed side, conditional on the player playing. Frozen "+asOf+
  (push>0?"; "+(push*100).toFixed(1)+"% push chance is separate.":".");
 function nba(q,now=Date.now()){
  const x=q?.model_attachment,tip=t(q?.event_start),seen=t(q?.observed_at),received=t(q?.captured_at);
  if(!x||x.schema!=="NBA_EXACT_LINE_MODEL_COMPARISON_V1"||x.calibrated!==false||x.research_only!==true||
   x.eligible_for_top_picks!==false||q.league!=="NBA"||q.source!=="the_odds_api"||q.bookmaker!=="prizepicks"||
   q.is_standard!==true||!stats[q.market_key]||!finite(q.line)||q.line<0||q.line>=200||
   !/^[a-f0-9]{32}$/.test(q.event_id)||!/^\d+$/.test(x.player_id||"")||
   !["FROZEN_PRETIP_COMPARISON","ARCHIVED_PRETIP_COMPARISON"].includes(x.kind)||
   !identity(q,x)||
   !Number.isFinite(seen)||!Number.isFinite(received)||!Number.isFinite(tip)||!(seen<=received&&received<=now&&received<tip)||
   received-seen>30*60000||!Number.isFinite(t(x.attached_at))||!(received<=t(x.attached_at)&&t(x.attached_at)<=now)||
   !Number.isFinite(t(x.forecast_captured_at))||!(t(x.forecast_captured_at)<=received&&received-t(x.forecast_captured_at)<=12*3600000)||
   !(tip<=t(x.forecast_start)&&t(x.forecast_start)-tip<=15*60000)||!samePair(x.forecast_game,q.matchup)||
   ![x.away_team,x.home_team].every(v=>typeof v==="string"&&/^[A-Z]{2,3}$/.test(v))||
   x.away_team===x.home_team||![x.away_team,x.home_team].includes(x.team)||
   !finite(x.projection)||x.projection<0||x.projection>=200||x.availability?.status==="OUT")return null;
  for(const key of ["event_id","canonical_game_id","event_start","matchup","player","market_key","line"])
   if(x[key]!==q[key])return null;
  if(x.stat!==stats[q.market_key]||t(x.quote_observed_at)!==seen||t(x.quote_captured_at)!==received)return null;
  if(now<tip&&root.DS5OfficialAvailability?.out({player_id:x.player_id,team:x.team},
    {start:x.forecast_start,away_code:x.away_team,home_code:x.home_team},now))return null;
  const signal=lean(q.line,x.projection),p=x.probability,counts=p?.counts;
  const countOK=counts&&["more","less","push"].every(k=>Number.isInteger(counts[k])&&counts[k]>=0&&counts[k]<=p.sample_size&&
    finite(p[k])&&Math.abs(p[k]-counts[k]/p.sample_size)<1e-10)&&counts.more+counts.less+counts.push===p.sample_size;
  const probabilityOK=p&&x.kind==="FROZEN_PRETIP_COMPARISON"&&t(x.attached_at)<tip&&p.method===method&&p.calibrated===false&&
   p.reference_id===x.error_reference_id&&typeof p.reference_id==="string"&&p.reference_id.length>0&&
   sha(p.model_reference)&&p.model_reference===x.model_reference&&sha(p.reference_sha256)&&
   p.support==="nonnegative_integer"&&p.rounding==="nearest_integer_half_up"&&Number.isInteger(p.sample_size)&&p.sample_size>=1000&&countOK&&
   Number.isFinite(t(p.reference_generated_at))&&t(p.reference_generated_at)<=t(x.forecast_captured_at)&&
   (x.identity_method!=="EXPLICIT_OFFICIAL_PLAYER_ALIAS"||t(x.identity_alias.observed_at)<=received)&&
   Number.isFinite(t(p.calibration_train_before))&&t(p.calibration_train_before)<=t(p.calibration_from)&&
   t(p.calibration_from)<=t(p.calibration_through)&&t(p.calibration_through)<t(p.training_cutoff)&&t(p.training_cutoff)<=t(x.forecast_captured_at)&&
   ["not_listed","PROBABLE","AVAILABLE"].includes(x.availability?.status)&&
   t(x.availability.observed_at)<=received&&received-t(x.availability.observed_at)<=8*3600000;
  const estimate=probabilityOK&&signal.side?(signal.side==="MORE"?p.more:p.less):null;
  return {projection:x.projection,signal,estimate,estimateLabel:probabilityOK?"Model estimate":"Hit estimate",
   unknown:signal.side?"Unavailable":"No lean",estimateNote:probabilityOK?note(x.forecast_captured_at,p.push):"Projection captured "+x.forecast_captured_at+". No compatible pregame probability reference.",
   forecastCapturedAt:x.forecast_captured_at,attachedAt:x.attached_at,archived:now>=tip,playerId:x.player_id,team:x.team};
 }
 function nfl(p,model=root.DamesPicksModel){
  const signal=lean(p?.line,p?.projection),base={...signal,estimate:null,estimateLabel:"Hit estimate",estimateNote:""};
  if(!signal.side)return base;
  const h=model?.hitEstimate?.(p);
  if(p.direction===signal.side&&h?.calibrated===true&&finite(h.rate)&&h.rate>=0&&h.rate<=1)
   return {...base,estimate:h.rate,estimateNote:"Calibrated estimate for the displayed side."};
  const x=p.matchupPreview;
  if(x?.sport!=="NFL"||x.calibrated!==false||x.opponentAwareVerified!==true||
     !/^NFL_MATCHUP_(RESIDUAL|POISSON)_V2$/.test(x.method||"")||
     ![x.moreRate,x.lessRate,x.pushRate].every(v=>finite(v)&&v>=0&&v<=1)||
     Math.abs(x.moreRate+x.lessRate+x.pushRate-1)>1e-8||t(x.asOf)!==t(p.captured))return base;
  return {...base,estimate:signal.side==="MORE"?x.moreRate:x.lessRate,estimateLabel:"Model estimate",
   estimateNote:note(x.asOf,x.pushRate)};
 }
 const api={nba,nfl,lean};
 root.DS5ModelCards=api;
 if(typeof module==="object"&&module.exports)module.exports=api;
})(typeof window!=="undefined"?window:globalThis);
