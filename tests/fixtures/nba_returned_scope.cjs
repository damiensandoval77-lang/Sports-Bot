"use strict";
const clone=x=>JSON.parse(JSON.stringify(x));
const rawStats={player_points:"Points",player_rebounds:"Rebounds",player_assists:"Assists",player_points_rebounds_assists:"Pts+Rebs+Asts"};
function partner(original,overrides={}){
 const q={...clone(original),source:"prizepicks_partner",event_id:"pp:205012",provider_projection_id:"12345",provider_player_id:"222",
  provider_team:"NOP",provider_opponent:"SAC",provider_start_time:original.event_start,
  provider_updated_at:original.observed_at,observed_at:original.captured_at,odds_type:"standard",allowed_wager_types:"under_or_over",
  duration:"Full",is_promo:false,player_identity_verified:false,model_projection:null,hit_estimate:null,grade:null,...overrides};
 if(q.model_attachment)Object.assign(q.model_attachment,{event_id:q.event_id,canonical_game_id:q.canonical_game_id,
  event_start:q.event_start,forecast_start:q.event_start,quote_observed_at:q.observed_at,quote_captured_at:q.captured_at,
  attached_at:q.captured_at});
 return q;
}
function returnedFeed(saved,observedAt,returned=saved){
 const fresh=returned.map(q=>{
  const copy=clone(q);delete copy.model_attachment;
  return {...copy,observed_at:observedAt,captured_at:observedAt,raw_stat_type:rawStats[q.market_key],quote_only:false};
 });
 const receipt={schema:"NBA_PARTNER_RETURNED_SCOPE_V1",
  source_scope:"NBA league 7, single_stat=true, standard full-game single-player two-sided offers",
  checked_at:observedAt,declared_pages:1,declared_total_count:null,page_counts:[fresh.length],returned_rows:fresh.length,
  nonstandard_rows:0,unclassified_rows:0,standard_rows:fresh.map(q=>({provider_projection_id:q.provider_projection_id,quote:q})),
  page_observations:[{current_page:1,total_pages:1,declared_total_count:null,observed_at:observedAt,
   returned_projection_ids:fresh.map(q=>q.provider_projection_id)}]};
 return {status:"available",quotes:saved,partnerCoverage:{status:"observed",checked_at:observedAt,last_success:observedAt,
  pages:1,raw:fresh.length,accepted:fresh.length,raw_scope_receipt:receipt}};
}
module.exports={partner,returnedFeed};
