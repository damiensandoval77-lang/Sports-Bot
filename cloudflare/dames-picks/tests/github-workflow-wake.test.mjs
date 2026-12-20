import test from "node:test";
import assert from "node:assert/strict";
import worker from "../src/worker.js";
import {githubWakeConfiguration,nflWindow,wakeGithubWorkflows} from "../src/github-workflow-wake.js";

const MINUTE=60_000, HOUR=60*MINUTE;
const NOW=Date.parse("2026-12-13T21:00:00.000Z");
const TOKEN="github_pat_test_only_do_not_use_123456789";
const SCHEDULE_URL="https://raw.githubusercontent.com/damiensandoval77-lang/Sports-Bot/main/docs/nfl/data/schedule_2026.json";
const CRON="*/15 * * * *";
const env={GITHUB_ACTIONS_WAKE:"enabled",GITHUB_ACTIONS_WAKE_TOKEN:TOKEN,
 PAID_PROVIDER_REQUESTS:"disabled",ODDS_API_COLLECTION:"disabled",ODDS_API_GITHUB_HANDOFF:"enabled",
 ODDS_API_MONTHLY_CREDIT_CAP:"450",ODDS_API_DAILY_CREDIT_CAP:"12"};
const files={nba:"nba-odds-github-collector.yml",nfl:"nfl-prizepicks-line-logger.yml",
 relay:"nfl-private-sync.yml",schedule:"nfl-schedule-publish.yml"};
const iso=n=>new Date(n).toISOString();
function fixture(now=NOW,remaining=HOUR){
 return {season:2026,game_count:272,generated_at:iso(now-HOUR),games:Array.from({length:272},(_,i)=>({
  game_id:`2026_${String(Math.floor(i/16)+1).padStart(2,"0")}_${String.fromCharCode(65+i%26)}${String.fromCharCode(65+Math.floor(i/26))}_ZZ`,
  kickoff_utc:iso(i===0?now+remaining:now-24*HOUR)
 }))};
}
function run(overrides={},now=NOW){return {id:1,head_branch:"main",event:"schedule",status:"completed",
 conclusion:"success",created_at:iso(now-40*MINUTE),run_started_at:iso(now-39*MINUTE),
 updated_at:iso(now-30*MINUTE),...overrides};}
function fake({schedule=fixture(),scheduleStatus=200,runs={},status={},postStatus=204,fail}={}){
 const calls=[];
 const fetchImpl=async(url,options)=>{
  calls.push({url,options});
  assert.ok(url===SCHEDULE_URL||new URL(url).origin==="https://api.github.com","Only the exact public schedule URL and GitHub Actions API are allowed");
  assert.equal(options.redirect,"manual");
  assert.ok(options.signal instanceof AbortSignal);
  if(fail)throw Error("unsafe transport details "+TOKEN);
  if(url===SCHEDULE_URL){
   assert.equal(options.headers.Authorization,undefined,"Public schedule must not need Contents token access");
   assert.equal(options.method,"GET");
   return new Response(scheduleStatus===200?JSON.stringify(schedule):TOKEN,{status:scheduleStatus});
  }
  assert.equal(options.headers.Authorization,"Bearer "+TOKEN);
  const target=Object.keys(files).find(key=>url.includes(files[key]));
  assert.ok(target,"Only fixed workflows may receive the secret");
  if(status[target])return new Response(TOKEN,{status:status[target]});
  if(options.method==="POST"){
   const payload=JSON.parse(options.body);
   assert.equal(payload.ref,"main");
   assert.match(payload.inputs.wake_slot,/^cloudflare-cron:\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:00\.000Z$/);
   return new Response(postStatus===204?null:TOKEN,{status:postStatus});
  }
  return new Response(JSON.stringify({workflow_runs:runs[target]||[]}),{status:200});
 };
 const posts=()=>calls.filter(call=>call.options.method==="POST").map(call=>({
  target:Object.keys(files).find(key=>call.url.includes(files[key])),...JSON.parse(call.options.body)
 }));
 return {fetchImpl,calls,posts};
}
const wake=(f,now=NOW,config=env)=>wakeGithubWorkflows({cron:CRON,scheduledTime:now},config,{fetchImpl:f.fetchImpl,now});

test("a first pregame tick starts the same NBA runner and guarded NFL auto mode without inventing a completed source",async()=>{
 const f=fake();const receipt=await wake(f);
 assert.deepEqual(f.posts().map(p=>[p.target,p.inputs.mode]),[["nba",undefined],["nfl","auto"]]);
 assert.equal(receipt.workflows.relay.reason,"no_successful_private_run");
 assert.equal(receipt.wake_slot,"cloudflare-cron:2026-12-13T21:00:00.000Z");
 assert.equal(receipt.requests,6);
 assert.deepEqual(receipt.schedule_read,{status:"verified"});
});
test("credential format is a value-free classification and does not change configuration gates",()=>{
 for(const [token,format,configured] of [
  [TOKEN,"fine_grained",true],["ghp_"+"a".repeat(40),"classic",true],
  ['"'+TOKEN+'"',"unrecognized",true],["x".repeat(30),"unrecognized",true],
  ["github_pat_x","fine_grained",false],[TOKEN+"\n","unrecognized",false],[undefined,"unrecognized",false]
 ]){
  const health=githubWakeConfiguration({...env,GITHUB_ACTIONS_WAKE_TOKEN:token});
  assert.equal(health.credential_format,format);
  assert.equal(health.configured,configured);
  if(typeof token==="string")assert.equal(JSON.stringify(health).includes(token),false);
 }
});
test("second and millisecond precision timestamps dispatch with one canonical slot and safe timing evidence",async()=>{
 for(const offset of [46_000,1]){
  const scheduled=NOW+offset,actual=scheduled+2_000;
  const f=fake();
  const receipt=await wakeGithubWorkflows({cron:CRON,scheduledTime:scheduled},env,{fetchImpl:f.fetchImpl,now:actual});
  assert.deepEqual(f.posts().map(p=>[p.target,p.inputs.mode]),[["nba",undefined],["nfl","auto"]]);
  assert.equal(receipt.wake_slot,"cloudflare-cron:"+iso(NOW));
  assert.ok(f.posts().every(p=>p.inputs.wake_slot===receipt.wake_slot));
  assert.equal(receipt.scheduled_time_ms,scheduled);
  assert.equal(receipt.observed_time_ms,actual);
  assert.equal(JSON.stringify(receipt).includes(TOKEN),false);
 }
});
test("outside the NFL window only NBA wakes and its unchanged collector decides eligibility without odds calls here",async()=>{
 const f=fake({schedule:fixture(NOW,3*HOUR)});const r=await wake(f);
 assert.deepEqual(f.posts().map(p=>p.target),["nba"]);
 assert.equal(r.workflows.nfl.reason,"outside_nfl_window");
 assert.equal(f.calls.filter(c=>c.url===SCHEDULE_URL).length,1);
 assert.ok(f.calls.every(c=>c.url===SCHEDULE_URL||new URL(c.url).hostname==="api.github.com"));
});
test("all four grade slots wake existing grade mode only in the first fifteen minutes outside pregame",async()=>{
 for(const hour of [5,11,17,23]){
  const now=Date.parse(`2026-12-13T${String(hour).padStart(2,"0")}:00:00Z`);
  const f=fake({schedule:fixture(now,3*HOUR)});await wake(f,now);
  assert.equal(f.posts().find(p=>p.target==="nfl").inputs.mode,"grade");
  const later=fake({schedule:fixture(now+15*MINUTE,3*HOUR)});await wake(later,now+15*MINUTE);
  assert.equal(later.posts().some(p=>p.target==="nfl"),false);
 }
 const now=Date.parse("2026-12-13T17:00:00Z"),f=fake({schedule:fixture(now)});
 await wake(f,now);assert.equal(f.posts().find(p=>p.target==="nfl").inputs.mode,"auto");
});
test("NFL automatic capture, grade and schedule recovery retain the existing season-month limits",async()=>{
 for(const month of [3,4,5,6,7,8]){
  const now=Date.parse(`2026-${String(month).padStart(2,"0")}-13T17:00:00Z`);
  for(const schedule of [fixture(now),fixture(now,3*HOUR),{}]){
   const f=fake({schedule});await wake(f,now);
   assert.deepEqual(f.posts().map(p=>p.target),["nba"]);
  }
 }
});
test("active and recently created main runs suppress duplicate clocks; PRs do not suppress production",async()=>{
 const f=fake({runs:{nba:[run({status:"in_progress",conclusion:null})],
  nfl:[run({created_at:iso(NOW-5*MINUTE),updated_at:iso(NOW-3*MINUTE)})]}});
 const r=await wake(f);assert.equal(f.posts().some(p=>p.target==="nba"||p.target==="nfl"),false);
 assert.equal(r.workflows.nba.reason,"workflow_active");assert.equal(r.workflows.nfl.reason,"workflow_recent");
 const pr=fake({runs:{nba:[run({event:"pull_request",status:"in_progress",conclusion:null})]}});
 await wake(pr);assert.ok(pr.posts().some(p=>p.target==="nba"));
});
test("an old-created rerun or delayed job that just completed still suppresses a new wake",async()=>{
 const f=fake({runs:{nba:[run({created_at:iso(NOW-24*HOUR),
  run_started_at:iso(NOW-5*MINUTE),updated_at:iso(NOW-MINUTE)})]}});
 const r=await wake(f);assert.equal(r.workflows.nba.reason,"workflow_recent");
 assert.equal(f.posts().some(p=>p.target==="nba"),false);
});
test("a redelivered canonical Cron slot is suppressed after cooldown using only its exact run-title marker",async()=>{
 const actual=NOW+HOUR,marker="cloudflare-cron:"+iso(NOW);
 const completed=run({created_at:iso(NOW),run_started_at:iso(NOW),updated_at:iso(NOW+MINUTE),
  display_title:"Collector — "+marker});
 const f=fake({schedule:fixture(actual),runs:{nba:[completed],nfl:[completed],relay:[completed]}});
 for(const offset of [0,1,46_000]){
  const r=await wakeGithubWorkflows({cron:CRON,scheduledTime:NOW+offset},env,{fetchImpl:f.fetchImpl,now:actual});
  assert.equal(r.workflows.nba.reason,"wake_slot_already_seen");
  assert.equal(r.workflows.nfl.reason,"wake_slot_already_seen");
  assert.equal(r.workflows.relay.reason,"wake_slot_already_seen");
  assert.equal(r.wake_slot,marker);
  assert.equal(f.posts().length,0);
 }
});
test("consecutive pregame ticks relay a capture completed between ticks while the next capture starts",async()=>{
 const first=fake();await wake(first);
 assert.deepEqual(first.posts().map(p=>p.target),["nba","nfl"]);
 const next=NOW+15*MINUTE;
 const second=fake({schedule:fixture(next),runs:{nfl:[run({created_at:iso(NOW),
  run_started_at:iso(NOW),updated_at:iso(NOW+MINUTE)})]}});
 const r=await wake(second,next);
 assert.deepEqual(second.posts().map(p=>p.target),["nba","nfl","relay"]);
 assert.equal(r.workflows.relay.status,"dispatch_accepted");
});
test("new private completion wakes relay once, including after pregame ends, and a later successful relay suppresses it",async()=>{
 const input={schedule:fixture(NOW,-MINUTE),runs:{nfl:[run()],relay:[]}};
 const f=fake(input);await wake(f);assert.ok(f.posts().some(p=>p.target==="relay"));
 const covered=fake({...input,runs:{...input.runs,relay:[run({id:2,created_at:iso(NOW-25*MINUTE),
  run_started_at:iso(NOW-24*MINUTE),updated_at:iso(NOW-20*MINUTE)})]}});
 const r=await wake(covered);assert.equal(covered.posts().some(p=>p.target==="relay"),false);
 assert.equal(r.workflows.relay.reason,"private_completion_already_relayed");
 const early=fake({...input,runs:{...input.runs,relay:[run({id:2,updated_at:iso(NOW-20*MINUTE)})]}});
 await wake(early);assert.ok(early.posts().some(p=>p.target==="relay"),"A relay started before source completion must not count as current");
});
test("pending private work blocks relay, and recent relay failures wait until a later tick",async()=>{
 const active=fake({schedule:fixture(NOW,3*HOUR),runs:{nfl:[run(),run({id:2,status:"queued",conclusion:null})]}});
 const a=await wake(active);assert.equal(a.workflows.relay.reason,"private_workflow_active");
 const recent=fake({schedule:fixture(NOW,3*HOUR),runs:{nfl:[run()],relay:[run({
  created_at:iso(NOW-5*MINUTE),updated_at:iso(NOW-MINUTE),conclusion:"failure"})]}});
 const r=await wake(recent);assert.equal(r.workflows.relay.reason,"workflow_recent");
});
test("a recent older relay does not hold an uncovered completed source past the last pregame slot",async()=>{
 const source=run({id:1,updated_at:iso(NOW-2*MINUTE)});
 const earlier=run({id:2,created_at:iso(NOW-10*MINUTE),run_started_at:iso(NOW-9*MINUTE),
  updated_at:iso(NOW-7*MINUTE)});
 const cases=[
  [15*MINUTE,earlier,"dispatch_accepted"],
  [31*MINUTE,earlier,"workflow_recent"],
  [0,earlier,"workflow_recent"],
  [15*MINUTE,{...earlier,updated_at:iso(NOW-3*MINUTE)},"workflow_recent"],
  [15*MINUTE,{...earlier,conclusion:"failure"},"workflow_recent"],
  [15*MINUTE,{...earlier,status:"in_progress",conclusion:null},"workflow_active"],
  [15*MINUTE,{...earlier,run_started_at:iso(NOW-MINUTE),updated_at:iso(NOW)},"private_completion_already_relayed"],
  [15*MINUTE,{...earlier,display_title:"Relay — cloudflare-cron:"+iso(NOW)},"wake_slot_already_seen"]
 ];
 for(const [remaining,previous,expected] of cases){
  const f=fake({schedule:fixture(NOW,remaining),runs:{nfl:[source],relay:[previous]}});
  const r=await wake(f);
  assert.equal(r.workflows.relay.reason||r.workflows.relay.status,expected);
  assert.equal(f.posts().filter(p=>p.target==="relay").length,expected==="dispatch_accepted"?1:0);
  assert.equal(f.posts().some(p=>p.target==="nfl"),false);
 }
});
test("missing token, disabled switch, altered budgets or provider configuration fail closed before any request",async()=>{
 for(const change of [{GITHUB_ACTIONS_WAKE_TOKEN:undefined},{GITHUB_ACTIONS_WAKE:"disabled"},
  {ODDS_API_MONTHLY_CREDIT_CAP:"500"},{ODDS_API_DAILY_CREDIT_CAP:"13"},
  {PAID_PROVIDER_REQUESTS:"enabled"},{ODDS_API_COLLECTION:"enabled"}]){
  const f=fake();await wake(f,NOW,{...env,...change});assert.equal(f.calls.length,0);
 }
 assert.equal(githubWakeConfiguration({...env,GITHUB_ACTIONS_WAKE_TOKEN:undefined}).configured,false);
});
test("stale, future, incomplete or duplicate schedules block NFL capture and request at most one free schedule refresh",async()=>{
 const stale=fixture();stale.generated_at=iso(NOW-37*HOUR);
 const future=fixture();future.generated_at=iso(NOW+MINUTE);
 const partial=fixture();partial.games.pop();
 const duplicate=fixture();duplicate.games[1]=duplicate.games[0];
 for(const schedule of [stale,future,partial,duplicate]){
  const f=fake({schedule});const r=await wake(f);
  assert.equal(f.posts().some(p=>p.target==="nfl"),false);
  assert.equal(f.posts().filter(p=>p.target==="schedule").length,1);
  assert.equal(r.workflows.nfl.reason,"schedule_unverified");
  assert.deepEqual(r.schedule_read,{status:"blocked",reason:"schedule_validation_failed"});
  assert.ok(r.requests<=9);
 }
 const f=fake({schedule:stale,runs:{schedule:[run()]}});await wake(f);
 assert.equal(f.posts().some(p=>p.target==="schedule"),false,"A recent refresh cannot loop every fifteen minutes");
});
test("public schedule HTTP failures keep their safe reason separate from validation and never expose the response body",async()=>{
 for(const scheduleStatus of [301,302,303,307,308,401,403,429,503]){
  const f=fake({scheduleStatus});const r=await wake(f);
  assert.deepEqual(r.schedule_read,{status:"blocked",reason:`github_http_${scheduleStatus}`});
  assert.equal(r.workflows.nfl.reason,"schedule_unverified");
  assert.equal(f.posts().some(p=>p.target==="nfl"),false);
  assert.equal(JSON.stringify(r).includes(TOKEN),false);
 }
});
test("strict kickoff boundaries remain unchanged",()=>{
 assert.equal(nflWindow(fixture(NOW,0),NOW).pregame,false);
 assert.equal(nflWindow(fixture(NOW,2*HOUR),NOW).pregame,true);
 assert.equal(nflWindow(fixture(NOW,2*HOUR+1),NOW).pregame,false);
});
test("wrong Cron expressions and malformed, negative or future timestamps fail closed without echoing input",async()=>{
 const controllers=[
  ...["* * * * *","0 * * * *",undefined,TOKEN].map(cron=>({cron,scheduledTime:NOW})),
  ...[NOW+15*MINUTE,NOW+1,undefined,null,String(NOW),NaN,Infinity,-1,NOW+0.5,Number.MAX_SAFE_INTEGER+1]
   .map(scheduledTime=>({cron:CRON,scheduledTime}))
 ];
 for(const controller of controllers){
  const f=fake();const r=await wakeGithubWorkflows(controller,env,{fetchImpl:f.fetchImpl,now:NOW});
  assert.deepEqual(r,{status:"blocked",reason:"invalid_cron_slot",requests:0});
  assert.equal(f.calls.length,0);assert.equal(JSON.stringify(r).includes(TOKEN),false);
 }
});
test("a delayed Cron uses actual current time, never the scheduled time, for pregame eligibility",async()=>{
 const actual=NOW+30*MINUTE;
 const f=fake({schedule:fixture(NOW,5*MINUTE)});
 const r=await wakeGithubWorkflows({cron:CRON,scheduledTime:NOW+46_000},env,{fetchImpl:f.fetchImpl,now:actual});
 assert.equal(f.posts().some(p=>p.target==="nfl"),false);
 assert.equal(r.workflows.nfl.reason,"outside_nfl_window");
 assert.equal(r.wake_slot,"cloudflare-cron:2026-12-13T21:00:00.000Z");
});
test("supported 200 and 204 dispatch receipts are accepted without exposing response bodies",async()=>{
 for(const postStatus of [200,204]){
  const f=fake({postStatus});const r=await wake(f);
  assert.equal(r.workflows.nba.status,"dispatch_accepted");
  assert.equal(JSON.stringify(r).includes(TOKEN),false);
 }
});
test("HTTP errors, redirects and transport exceptions return bounded safe codes without credentials or error bodies",async()=>{
 for(const status of [401,403,302,429,500]){
  const f=fake({status:{nba:status,nfl:status,relay:status}});const r=await wake(f);
  assert.equal(f.posts().length,0);assert.equal(r.workflows.nba.reason,`github_http_${status}`);
  assert.equal(JSON.stringify(r).includes(TOKEN),false);
 }
 const f=fake({fail:true});const r=await wake(f);
 assert.equal(JSON.stringify(r).includes(TOKEN),false);assert.equal(r.status,"partial_failure");
 assert.deepEqual(r.schedule_read,{status:"blocked",reason:"request_failed"});
});
test("malformed workflow history fails closed for that target",async()=>{
 const f=fake({runs:{nba:[run({created_at:"not-a-date"})]}});const r=await wake(f);
 assert.equal(r.workflows.nba.reason,"invalid_run_history");
 assert.equal(f.posts().some(p=>p.target==="nba"),false);
});
test("the real scheduled entry reaches GitHub with an unusable D1 binding and never touches D1 or a provider",async(t)=>{
 let dbCalls=0;const f=fake({schedule:fixture(NOW,3*HOUR)});
 t.mock.method(globalThis,"fetch",f.fetchImpl);t.mock.method(Date,"now",()=>NOW);
 const logs=[];t.mock.method(console,"info",value=>logs.push(value));
 const pending=[];
 worker.scheduled({cron:CRON,scheduledTime:NOW},{...env,DB:{prepare(){dbCalls++;throw Error("daily D1 read limit")}}},
  {waitUntil:value=>pending.push(value)});
 await Promise.all(pending);
 assert.equal(dbCalls,0);assert.ok(f.posts().some(p=>p.target==="nba"));
 assert.equal(logs.join("\n").includes(TOKEN),false);
 assert.ok(logs.join("\n").includes("cloudflare-cron:2026-12-13T21:00:00.000Z"));
});
test("public health is configuration evidence only and neither starts work nor exposes the token",async(t)=>{
 const f=fake();t.mock.method(globalThis,"fetch",f.fetchImpl);
 const response=await worker.fetch(new Request("https://example.test/healthz"),env);
 const health=await response.json();
 assert.equal(health.scheduler_mode,"cloudflare_cron_github_actions");
 assert.equal(health.github_actions_wake.configured,true);
 assert.equal(health.github_actions_wake.credential_format,"fine_grained");
 assert.match(health.github_actions_wake.verification,/completed GitHub run/);
 assert.equal(JSON.stringify(health).includes(TOKEN),false);assert.equal(f.calls.length,0);
 const post=await worker.fetch(new Request("https://example.test/api/internal/wake",{method:"POST"}),env);
 assert.equal(post.status,405);assert.equal(f.calls.length,0);
});
