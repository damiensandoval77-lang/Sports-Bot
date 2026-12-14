/* Shared source receipt for point-only receiving-yard rows, not confidence. */
const PIN="86b136d57abbb1c357552a11d3e99ac5b8205055",METHOD="NFL_RECENT_CATCH_RATE_ONLY_V1";
const SOURCE_NAMES=["players.csv","snap_counts_2026.csv","stats_player_week_2026.csv","stats_team_week_2026.csv"];
const n=x=>x===null||x===undefined||x===""||!Number.isFinite(Number(x))?null:Number(x);
const close=(a,b)=>n(a)!==null&&n(b)!==null&&Math.abs(n(a)-n(b))<=Math.max(1e-8,1e-10*Math.max(Math.abs(n(a)),Math.abs(n(b))));
const stamp=x=>typeof x==="string"&&/(Z|[+-]\d{2}:\d{2})$/.test(x)?Date.parse(x):NaN;
const side=(p,l,b)=>p>l?"More":p<l?"Less":b;
const sha=x=>typeof x==="string"&&/^[0-9a-f]{64}$/.test(x);
function pointOnly(r,start){
 try{
  const e=JSON.parse(r.matchup_evidence),q=e.recent_catch_rate_only,p=q.long;
  if(e.method!==METHOD||e.model_id!==METHOD||e.schema!=="NFL_OPPONENT_FEATURES_V2"||
   e.calibrated!==false||e.research_only!==true||e.probability_method!=="WITHHELD_POINT_ONLY"||
   q.pin!==PIN||q.status!=="applied"||r.target!=="REC_YDS"||r.odds_type!=="standard"||String(r.season)!=="2026")return false;
  if(["game_id","player_id","team","opponent","target"].some(k=>!r[k]||e[k]!==r[k])||
    !e.provider_game_id||e.provider_team!==r.team||r.team===r.opponent||
    !sha(e.artifact_sha256))return false;
  const cap=stamp(r.captured_at),kick=stamp(e.provider_start_time),obs=stamp(e.observed_at),received=stamp(q.source_received_at);
  if(![cap,kick,obs,received].every(Number.isFinite)||stamp(start)!==kick||stamp(e.captured_at)!==cap||
    obs>cap||received>cap||cap-received>7200000||kick-cap<=300000||kick-cap>129600000)return false;
  if(Object.keys(q.source_sha256).length!==SOURCE_NAMES.length||SOURCE_NAMES.some(k=>!sha(q.source_sha256[k])))return false;
  if(["p_more","p_less","p_push","model_pct"].some(k=>r[k]!==undefined&&r[k]!==null&&r[k]!=="")||
    ["modeled_more_probability","modeled_less_probability","modeled_push_probability","selected_probability","predictive_distribution"].some(k=>Object.hasOwn(e,k)))return false;
  const a=n(p.pass_volume),t=n(p.target_share),c=n(p.catch_rate),y=n(p.yards_per_catch),short=n(q.recent_catch_rate),base=n(q.baseline_projection),line=n(r.line);
  if([a,t,c,y,short,base,line].some(x=>x===null)||!(a>0&&a<=100&&t>=0&&t<=1&&c>=0&&c<=1&&short>=0&&short<=1&&Math.min(y,base,line)>=0))return false;
  const long=a*t*c*y,recent=a*t*short*y;
  return ["More","Less"].includes(q.baseline_pick)&&close(q.line,line)&&close(e.original_line,line)&&
    close(q.long_projection,long)&&close(q.recent_projection,recent)&&close(r.proj,recent)&&
    q.long_pick===side(long,line,q.baseline_pick)&&q.recent_pick===side(recent,line,q.baseline_pick)&&
    q.recent_pick===r.pick&&e.direction===r.pick.toUpperCase();
 }catch(_){return false;}
}
module.exports={pointOnly,METHOD};
