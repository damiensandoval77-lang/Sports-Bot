/* Small, read-only D1 views for the Cloudflare staging market explorer.
 * Never retrieves provider odds on page visits. Missing data is unavailable,
 * not zero, "live", a model prediction, or a final settlement.
 */
import {catalogFor,apiCatalog} from "./odds-catalog.js";
import {creditBudget} from "./odds-collector.js";

export function noVigMarketOverProbability(overPrice,underPrice){
 const implied=p=>{
  if(typeof p!=="number"||!Number.isFinite(p)||Math.abs(p)<100)return null;
  return p<0?Math.abs(p)/(Math.abs(p)+100):100/(p+100);
 };
 const o=implied(overPrice),u=implied(underPrice);
 return o===null||u===null||o+u<=0?null:Number((o/(o+u)).toFixed(4));
}
export async function readMarketBoard(db,{league="NBA",limit=60,now=Date.now()}={}){
 const cat=catalogFor(league);
 if(!cat)return {status:"invalid_league",quotes:[],source:"the_odds_api"};
 if(typeof db?.prepare!=="function")
  return {status:"database_not_connected",quotes:[],source:"the_odds_api"};
 const max=Math.max(1,Math.min(100,Number.isSafeInteger(limit)?limit:60));
 const future=new Date(now).toISOString();
 // Historical odds quotes remain immutable; never label yesterday's line live.
 const earliest=new Date(now-90*60000).toISOString();
 const prizePicksEarliest=new Date(now-30*60000).toISOString();
 try{
  const result=await db.prepare(
   "SELECT league,event_id,event_start,home_team,away_team,bookmaker,market_key,player,standard_line,"+
   "over_price,under_price,price_type,market_observed_at,captured_at,previous_line FROM ("+
   " SELECT league,event_id,event_start,home_team,away_team,bookmaker,market_key,player,player_key,standard_line,"+
   " over_price,under_price,price_type,market_observed_at,captured_at,"+
   " ROW_NUMBER() OVER (PARTITION BY league,event_id,bookmaker,market_key,player_key ORDER BY market_observed_at DESC,captured_at DESC) AS rnk,"+
   " LAG(standard_line) OVER (PARTITION BY league,event_id,bookmaker,market_key,player_key ORDER BY market_observed_at ASC,captured_at ASC) AS previous_line"+
   " FROM odds_api_quotes WHERE league=? AND event_start>? AND market_observed_at>?)"+
   " WHERE rnk=1 AND (league<>'NBA' OR bookmaker<>'prizepicks' OR market_observed_at>?) ORDER BY event_start ASC, bookmaker ASC, player ASC LIMIT ?"
  ).bind(cat.league,future,earliest,prizePicksEarliest,max).all();
  const quotes=(result?.results||[]).map(p=>({
   league:p.league,event_id:p.event_id,event_start:p.event_start,
   matchup:p.away_team+" @ "+p.home_team,
   bookmaker:p.bookmaker,market_key:p.market_key,player:p.player,
   line:p.standard_line,
   over_price:p.price_type==="indicative_dfs"?null:p.over_price,
   under_price:p.price_type==="indicative_dfs"?null:p.under_price,
   sportsbook_no_vig_over:p.price_type==="indicative_dfs"?null:noVigMarketOverProbability(p.over_price,p.under_price),
   bookmaker_price_type:p.price_type,
   previous_line:p.previous_line,
   line_change:p.previous_line===null?null:Number((p.standard_line-p.previous_line).toFixed(2)),
   observed_at:p.market_observed_at,captured_at:p.captured_at,
   player_identity_verified:false,model_projection:null,hit_estimate:null,
   grade:null,is_standard:true
  }));
  return {status:quotes.length?"available":"no_recent_standard_lines",source:"the_odds_api",
    verified_data:"provider_market_quotes_only",limit:max,quotes,
    footnote:"No AI probabilities or player stats are inferred from bookmaker odds."};
 }catch(_){
  return {status:"market_schema_unavailable",quotes:[],source:"the_odds_api"};
 }
}
export async function readOddsBudget(db,env={},now=Date.now()){
 const config=creditBudget(env),month=new Date(now).toISOString().slice(0,7);
 if(typeof db?.prepare!=="function")
  return {status:"database_not_connected",config,usage:null};
 try{
  const row=await db.prepare(
   "SELECT month_utc,day_utc,used_credits,reserved_credits,daily_used,daily_reserved,provider_remaining,updated_at "+
   "FROM odds_api_budget WHERE month_utc=?"
  ).bind(month).first();
  return {status:"ok",config,usage:row||{
   month_utc:month,used_credits:0,reserved_credits:0,
   daily_used:0,daily_reserved:0,provider_remaining:null
  },independently_verified_provider_balance:Boolean(row&&row.provider_remaining!==null)};
 }catch(error){
  return {status:"market_schema_unavailable",config,usage:null,database_error:budgetDatabaseError(error)};
 }
}
function budgetDatabaseError(error){
 // Publish only fixed categories. D1 messages can contain SQL, bindings or data.
 // Include legacy cause.message internally; never return either raw message.
 const detail=[error?.message,error?.cause?.message].filter(x=>typeof x==="string")
  .join(" ").slice(0,6000).toLowerCase();
 const code=Number(error?.code??error?.cause?.code);
 if(/daily row read limit/.test(detail))return "daily_read_limit";
 if(/daily row write limit/.test(detail))return "daily_write_limit";
 if(/maximum account storage limit|exceeded maximum db size/.test(detail))return "storage_limit";
 if(/no such table/.test(detail))return "missing_table";
 if(/no such column|d1_column_notfound/.test(detail))return "missing_column";
 if(code===7404||/database not found|no d1 database|database .* does not exist/.test(detail))return "database_not_found";
 if(code===7403||code===10000||/service authorization failure/.test(detail))return "database_authorization_failed";
 if(/d1_type_error/.test(detail))return "query_type_error";
 if(code===7429||/network connection lost|replica disconnected|cannot resolve d1 db|d1 db is overloaded|caused object to be reset|d1 db reset/.test(detail))
  return "database_unavailable";
 return "unknown_database_error";
}
export function readOddsCatalog(){
 return {...apiCatalog(),
  limits:{default_paid_api_enabled:false,archived_alternates_supported:false,
   automatic_grading:false,player_stats_included:false,
   multi_bookmaker_group_max:4,
   markets_requested_per_event_max:7}};
}
