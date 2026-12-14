import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import worker,{normalizeSource,cronHeartbeat,ensureStagingSchema,bootstrapStatements} from "../src/worker.js";
import {BOOTSTRAP_0001_SQL} from "../src/bootstrap-0001.js";

const request=(path,method="GET")=>new Request("https://dames-picks-staging.example"+path,{method});
const statusRow={source_id:"nba_scores",league:"NBA",status:"ok",last_observed_at:"2026-11-17T10:00:00.000Z",
 last_success_at:"2026-11-17T10:00:00.000Z",last_attempt_at:null,max_age_minutes:10,records:12,note:"verified"};
function fakeDb({empty=false,broken=false,failHandoffWrite=false}={}){
 const runs=[];
 let seeded=!empty,bootstraps=0;
 const db={
  prepare(sql) {
   const stmt={sql,bind(...args){stmt.args=args;return stmt},
    async all(){
     if(!seeded)throw Error("no such table: source_health");
     if(/FROM odds_api_(?:budget|quotes|attempts)\b/.test(sql))return {results:[]};
     if(sql.includes("FROM scheduler_runs"))return {results:runs
       .filter(row=>row[0]===stmt.args[0]).slice(-2).reverse()
       .map(row=>({completed_at:row[2],detail:row[4]}))};
     assert.match(sql,/FROM source_health/);
     return {results:[statusRow]};
    },
    async first(){
     if(!seeded)throw Error("no such table");
     if(sql.includes("COUNT(*) AS count FROM source_health"))return {count:7};
     if(sql.includes("COUNT(*) AS count FROM scheduler_runs"))return {count:runs.length};
     assert.match(sql,/FROM scheduler_runs/);
     return runs.length?{job:"staging-heartbeat",outcome:"success",scheduled_at:runs.at(-1)[1]}:null;
    },
    async run(){
     if(!seeded)throw Error("no such table");
     assert.match(sql,/INSERT INTO scheduler_runs/);
     if(failHandoffWrite&&stmt.args[0]==="odds-api-github-handoff")
       throw Error("simulated handoff receipt write failure");
     runs.push(stmt.args);
     return {success:true};
    }
   };
   return stmt;
  },
  async batch(statements){
   if(broken)throw Error("simulated D1 failure");
   assert.equal(statements.length,4,"0001 schema must send four complete statements");
   const sqls=statements.map(stmt=>stmt.sql);
   assert.ok(!sqls.some(sql=>sql.includes("PRAGMA foreign_keys = ON;")));
   assert.ok(sqls.some(sql=>/CREATE TABLE IF NOT EXISTS source_health/.test(sql)));
   assert.ok(sqls.some(sql=>/CREATE TABLE IF NOT EXISTS scheduler_runs/.test(sql)));
   assert.ok(sqls.some(sql=>/INSERT OR IGNORE INTO source_health/.test(sql)));
   assert.ok(!sqls.some(sql=>/^\s*(?:note|status|records)\s+TEXT/i.test(sql)),
     "Multiline column definitions cannot become standalone D1 statements");
   seeded=true;bootstraps++;
   return statements.map(()=>({success:true,meta:{changes:1}}));
  }
 };
 return {db,runs,bootstraps:()=>bootstraps};
}
test("staging Worker reachable without D1 but cannot claim automatic data collection",async()=>{
 const r=await worker.fetch(request("/healthz"),{});
 assert.equal(r.status,200);
 const x=await r.json();
 assert.equal(x.stage,"staging");
 assert.equal(x.provider_collection_active,false);
 assert.equal(x.database_binding_present,false);
 assert.equal(x.paid_provider_calls,"disabled");
 assert.equal(x.schema_bootstrap_version,"0001 + 0002 odds");
 assert.equal(x.scheduler_mode,"cloudflare_cron_d1_heartbeat");
});
test("readiness returns 503 without D1 and all sources disclosed as not connected",async()=>{
 const r=await worker.fetch(request("/api/v1/status"),{});
 assert.equal(r.status,503);
 const x=await r.json();
 assert.equal(x.status,"setup_required");
 assert.equal(x.expected_sources.length,7);
 assert.equal(x.automatic_collectors,"not_connected");
});
test("D1 readiness stays unavailable until the actual schema exists; public GET never initializes it",async()=>{
 const {db,bootstraps}=fakeDb({empty:true});
 const r=await worker.fetch(request("/api/v1/status"),{DB:db});
 assert.equal(r.status,503);
 assert.equal((await r.json()).status,"database_unavailable");
 assert.equal(bootstraps(),0);
});
test("D1 status never claims connected collectors just because cron or partial data exists",async()=>{
 const {db}=fakeDb();
 const r=await worker.fetch(request("/api/v1/status"),{DB:db});
 assert.equal(r.status,200);
 const x=await r.json();
 assert.equal(x.database,"connected");
 assert.equal(x.status,"collectors_not_ready");
 assert.equal(x.automatic_collectors,"not_connected");
 assert.ok(x.missing_source_rows.includes("postgame_grades"));
});
test("freshness timestamps compare actual observed time, not build/deploy time",()=>{
 const now=Date.parse("2026-11-17T10:20:00Z");
 const x=normalizeSource(statusRow,now);
 assert.equal(x.status,"stale");
 assert.equal(x.age_minutes,20);
 const y=normalizeSource({...statusRow,last_observed_at:"2026-11-17 10:15:00"},now);
 assert.equal(y.status,"ok");
 assert.equal(y.age_minutes,5);
});
test("the Cron bootstraps an empty D1 database once and persists heartbeats on subsequent runs",async()=>{
 const {db,runs,bootstraps}=fakeDb({empty:true});
 const first=await cronHeartbeat({scheduledTime:Date.parse("2026-11-17T10:15:00Z")},{DB:db,PAID_PROVIDER_REQUESTS:"disabled"});
 assert.equal(first.status,"success");
 assert.equal(bootstraps(),1);
 const second=await cronHeartbeat({scheduledTime:Date.parse("2026-11-17T10:30:00Z")},{DB:db,PAID_PROVIDER_REQUESTS:"disabled"});
 assert.equal(second.status,"success");
 assert.equal(bootstraps(),1,"Already-created schema cannot be rewritten on every Cron");
 assert.equal(runs.length,2);
 assert.deepEqual(runs.map(r=>r[0]),["staging-heartbeat","staging-heartbeat"]);
 assert.match(runs[0][4],/No external/);
});
test("one-time bootstrap SQL matches versioned migration bytes precisely",()=>{
 const sql=readFileSync(new URL("../migrations/0001_bootstrap.sql",import.meta.url),"utf8");
 assert.equal(BOOTSTRAP_0001_SQL,sql);
 assert.match(sql,/postgame_grades/);
 assert.match(sql,/prizepicks_standard_lines/);
});
test("bootstrap splits multiline D1 SQL into complete prepared statements, not individual lines",()=>{
 const one=bootstrapStatements(BOOTSTRAP_0001_SQL);
 assert.equal(one.length,4);
 assert.ok(one[0].includes("note TEXT NOT NULL DEFAULT"));
 assert.ok(one[0].includes("max_age_minutes INTEGER"));
 assert.ok(one[0].includes(");")===false);
 assert.ok(one.every(sql=>!sql.trim().startsWith("--")));
 assert.throws(()=>bootstrapStatements("DROP TABLE scheduler_runs;"),/Non-idempotent/);
 assert.throws(()=>bootstrapStatements("CREATE TABLE IF NOT EXISTS incomplete (id TEXT"),/Unterminated/);
 const snippet="CREATE TABLE IF NOT EXISTS tricky (label TEXT DEFAULT 'an embedded ; separator');";
 assert.equal(bootstrapStatements(snippet).length,1,"Quoted semicolons must not split SQL");
});
test("D1 initialization failures do not write heartbeat or claim success",async()=>{
 const {db,runs}=fakeDb({empty:true,broken:true});
 const result=await cronHeartbeat({scheduledTime:Date.now()},{DB:db,PAID_PROVIDER_REQUESTS:"disabled"});
 assert.equal(result.status,"failure");
 assert.equal(result.reason,"d1_bootstrap_failed");
 assert.equal(runs.length,0);
});
test("cron fails closed with unbound database or a misconfigured paid mode",async()=>{
 assert.equal((await cronHeartbeat({scheduledTime:0},{})).status,"skipped");
 const {db,runs,bootstraps}=fakeDb({empty:true});
 const r=await cronHeartbeat({scheduledTime:0},{DB:db,PAID_PROVIDER_REQUESTS:"invalid"});
 assert.equal(r.status,"skipped");
 assert.equal(runs.length,0);
 assert.equal(bootstraps(),0);
});
test("unknown API and non-GET writes are unavailable; root redirects to internal staging site",async()=>{
 const r=await worker.fetch(request("/api/internal/ingest","POST"),{});
 assert.equal(r.status,405);
 const unknown=await worker.fetch(request("/api/internal/ingest"),{});
 assert.equal(unknown.status,404);
 const root=await worker.fetch(request("/"),{});
 assert.equal(root.status,302);
 assert.equal(new URL(root.headers.get("location")).pathname,"/dames-picks/");
});
test("all other assets use the provided public site asset binding",async()=>{
 const assets={async fetch(req){assert.match(req.url,/dames-picks\/index.html/);return new Response("existing sports homepage")}};
 const r=await worker.fetch(request("/dames-picks/index.html"),{ASSETS:assets});
 assert.equal(await r.text(),"existing sports homepage");
});
test("preview configuration has no data bindings, secrets or automatic spending/wakes",()=>{
 const config=JSON.parse(readFileSync(new URL("../wrangler.jsonc",import.meta.url),"utf8"));
 const p=config.previews;
 assert.equal(p.vars.APP_STAGE,"preview");
 for(const key of ["PAID_PROVIDER_REQUESTS","ODDS_API_COLLECTION","ODDS_API_NBA_PRIZEPICKS_STARTER_ONLY",
  "ODDS_API_GITHUB_HANDOFF","GITHUB_ACTIONS_WAKE"])assert.equal(p.vars[key],"disabled");
 assert.equal(p.vars.ODDS_API_MONTHLY_CREDIT_CAP,"0");
 assert.equal(p.vars.ODDS_API_DAILY_CREDIT_CAP,"0");
 assert.deepEqual(p.d1_databases,[]);
 assert.deepEqual(p.secrets_store_secrets,[]);
 for(const key of ["services","kv_namespaces","r2_buckets","triggers","routes"])assert.equal(p[key],undefined);
 const pkg=JSON.parse(readFileSync(new URL("../package.json",import.meta.url),"utf8"));
 assert.equal(pkg.devDependencies.wrangler,"4.173.1");
 assert.equal(pkg.scripts.preview,"wrangler preview --ignore-base-config");
});
test("read-only preview serves snapshots without reading an accidentally injected D1 or secrets",async(t)=>{
 let external=0,assets=0;
 t.mock.method(globalThis,"fetch",async()=>{external++;throw Error("No external requests in preview")});
 const env={APP_STAGE:"preview",PAID_PROVIDER_REQUESTS:"enabled",ODDS_API_COLLECTION:"enabled",
  GITHUB_ACTIONS_WAKE:"enabled",ASSETS:{fetch:async req=>{
   assets++;return new Response(req.method==="HEAD"?null:"published snapshot");
  }}};
 for(const key of ["DB","ODDS_API_KEY","GITHUB_ACTIONS_WAKE_TOKEN"])
  Object.defineProperty(env,key,{get(){throw Error("Preview must not access "+key)}});
 for(const path of ["/healthz","/api/v1/health"]){
  const r=await worker.fetch(request(path),env),body=await r.json();
  assert.equal(r.status,200);assert.equal(body.stage,"preview");
  assert.equal(body.status,"static_snapshot_only");assert.equal(body.provider_collection_active,false);
  assert.equal(body.github_actions_wake.enabled,false);assert.equal(body.database_access,"disabled");
 }
 for(const path of ["/api/v1/status","/api/v1/odds/catalog","/api/v1/odds/connection",
  "/api/v1/odds/diagnostics","/api/v1/odds/budget","/api/v1/odds/board","/api/internal/ingest"]){
  const r=await worker.fetch(request(path),env);
  assert.equal(r.status,503);assert.equal((await r.json()).status,"preview_api_disabled");
  assert.equal((await worker.fetch(request(path,"POST"),env)).status,405);
 }
 assert.equal((await worker.fetch(request("/"),env)).status,302);
 assert.equal(await(await worker.fetch(request("/dames-picks/index.html"),env)).text(),"published snapshot");
 assert.equal((await worker.fetch(request("/nba_odds_github_board.json","HEAD"),env)).status,200);
 assert.equal((await worker.fetch(request("/dames-picks/index.html","POST"),env)).status,405);
 assert.equal(assets,2);assert.equal(external,0);
 await cronHeartbeat({scheduledTime:Date.now()},env);
 worker.scheduled({scheduledTime:Date.now()},env,{waitUntil(){throw Error("Preview must not schedule work")}});
 assert.equal(external,0);
});
test("only owner staging D1 is bound and GitHub handoff disables Worker collection without resetting caps",()=>{
 const config=JSON.parse(readFileSync(new URL("../wrangler.jsonc",import.meta.url),"utf8"));
 assert.equal(config.name,"dames-picks-staging");
 assert.notEqual(config.name,"federal-briefing-mvp");
 assert.equal(config.vars.PAID_PROVIDER_REQUESTS,"disabled");
 assert.equal(config.vars.ODDS_API_COLLECTION,"disabled");
 assert.equal(config.vars.ODDS_API_GITHUB_HANDOFF,"enabled");
 assert.equal(config.vars.ODDS_API_MONTHLY_CREDIT_CAP,"450");
 assert.equal(config.vars.ODDS_API_DAILY_CREDIT_CAP,"12");
 assert.deepEqual(config.triggers.crons,["*/15 * * * *"]);
 assert.deepEqual(config.d1_databases,[{
  binding:"DB",
  database_name:"dames-picks-staging-db",
  database_id:"7ccf157d-aab6-4efd-afb8-d9dfb69d8af8",
  migrations_dir:"migrations"
 }]);
 assert.ok(!JSON.stringify(config).includes("api_key"));
});

const handoffEnv=(db,version="current-worker-version")=>({
 DB:db,APP_STAGE:"staging",PAID_PROVIDER_REQUESTS:"disabled",ODDS_API_COLLECTION:"disabled",
 ODDS_API_GITHUB_HANDOFF:"enabled",ODDS_API_KEY:"valid_test_only_secret_123",
 ODDS_API_MONTHLY_CREDIT_CAP:"450",ODDS_API_DAILY_CREDIT_CAP:"12",
 CF_VERSION_METADATA:version?{id:version}:undefined
});
async function runScheduled(env,scheduledTime=Date.now()){
 const pending=[];
 worker.scheduled({scheduledTime},env,{waitUntil:promise=>pending.push(promise)});
 await Promise.all(pending);
}
test("handoff Cron writes actual completion receipts and never contacts a provider even with a configured key",async(t)=>{
 let providerRequests=0;
 t.mock.method(globalThis,"fetch",async()=>{providerRequests++;throw Error("provider must not be called")});
 const {db,runs}=fakeDb();
 const env=handoffEnv(db);
 const before=Date.now();
 const historicalScheduledAt="2026-11-17T10:15:00.000Z";
 await runScheduled(env,Date.parse(historicalScheduledAt));
 const after=Date.now();
 assert.equal(providerRequests,0);
 assert.deepEqual(runs.map(row=>row[0]),["staging-heartbeat","odds-api-github-handoff"]);
 const receipt=runs[1];
 assert.equal(receipt[1],historicalScheduledAt);
 assert.ok(Date.parse(receipt[2])>=before&&Date.parse(receipt[2])<=after,
  "Handoff completion must use the actual execution time, not a supplied historical schedule");
 assert.equal(receipt[3],"success");
 assert.deepEqual(JSON.parse(receipt[4]),{mode:"github-shared-nba-v1",worker_version:"current-worker-version"});
 const health=await(await worker.fetch(request("/healthz"),env)).json();
 assert.equal(health.provider_collection_configured,false);
 assert.equal(health.provider_collection_active,false);
 assert.equal(health.github_handoff.enabled,true);
 assert.equal(health.github_handoff.worker_version,"current-worker-version");
 assert.equal(health.github_handoff.receipt_mode,"github-shared-nba-v1");
 assert.deepEqual(health.github_handoff.cron_disabled_receipts,[receipt[2]]);
 assert.deepEqual(health.github_handoff.cron_worker_versions,["current-worker-version"]);
 assert.equal(runs.length,2,"Reading public health must not manufacture Cron receipts");
});
test("handoff health accepts the latest two disabled Cron receipts across asset-only Worker deployments",async()=>{
 const {db,runs}=fakeDb();
 const env=handoffEnv(db);
 const add=(completedAt,version)=>runs.push([
  "odds-api-github-handoff",completedAt,completedAt,"success",
  JSON.stringify({mode:"github-shared-nba-v1",worker_version:version})
 ]);
 add("2026-12-13T15:15:00.000Z","oldest-assets-version");
 add("2026-12-13T15:30:00.000Z","previous-assets-version");
 add("2026-12-13T15:45:00.000Z","newer-assets-version");
 const health=await(await worker.fetch(request("/healthz"),env)).json();
 assert.equal(health.github_handoff.worker_version,"current-worker-version");
 assert.equal(health.github_handoff.receipt_mode,"github-shared-nba-v1");
 assert.deepEqual(health.github_handoff.cron_disabled_receipts,
  ["2026-12-13T15:45:00.000Z","2026-12-13T15:30:00.000Z"]);
 assert.deepEqual(health.github_handoff.cron_worker_versions,
  ["newer-assets-version","previous-assets-version"]);
});
test("handoff rejects malformed, legacy or wrong-mode receipts without reaching further back in history",async()=>{
 const valid=JSON.stringify({mode:"github-shared-nba-v1",worker_version:"receipt-worker"});
 for(const invalid of ["legacy-worker-version","{bad json","null","[]",
   JSON.stringify({mode:"github-shared-nba-v0",worker_version:"receipt-worker"}),
   JSON.stringify({mode:"github-shared-nba-v1"}),
   JSON.stringify({mode:"github-shared-nba-v1",worker_version:" "})]){
  const {db,runs}=fakeDb();
  for(const [at,detail] of [["2026-12-13T15:15:00.000Z",valid],
    ["2026-12-13T15:30:00.000Z",invalid],["2026-12-13T15:45:00.000Z",valid]])
   runs.push(["odds-api-github-handoff",at,at,"success",detail]);
  const health=await(await worker.fetch(request("/healthz"),handoffEnv(db))).json();
  assert.deepEqual(health.github_handoff.cron_disabled_receipts,["2026-12-13T15:45:00.000Z"],
   "Invalid recent receipt must not be replaced by an older valid receipt");
  assert.deepEqual(health.github_handoff.cron_worker_versions,["receipt-worker"]);
 }
});
test("handoff receipts cannot authorize collection while current Worker disable flags are absent",async()=>{
 const {db,runs}=fakeDb();
 const at="2026-12-13T15:45:00.000Z";
 runs.push(["odds-api-github-handoff",at,at,"success",
  JSON.stringify({mode:"github-shared-nba-v1",worker_version:"old-assets-version"})]);
 for(const override of [{ODDS_API_GITHUB_HANDOFF:"disabled"},
   {PAID_PROVIDER_REQUESTS:"enabled"},{ODDS_API_COLLECTION:"enabled"}]){
  const health=await(await worker.fetch(request("/healthz"),{...handoffEnv(db),...override})).json();
  assert.equal(health.github_handoff.enabled,false);
  assert.deepEqual(health.github_handoff.cron_disabled_receipts,[]);
  assert.deepEqual(health.github_handoff.cron_worker_versions,[]);
 }
});
test("handoff without deployment metadata stops provider calls but cannot claim a verified receipt",async(t)=>{
 let providerRequests=0;
 t.mock.method(globalThis,"fetch",async()=>{providerRequests++;throw Error("provider must not be called")});
 const {db,runs}=fakeDb();
 const env=handoffEnv(db,null);
 await runScheduled(env);
 assert.equal(providerRequests,0);
 assert.deepEqual(runs.map(row=>row[0]),["staging-heartbeat"]);
 const health=await(await worker.fetch(request("/healthz"),env)).json();
 assert.equal(health.github_handoff.worker_version,null);
 assert.deepEqual(health.github_handoff.cron_disabled_receipts,[]);
});
test("failed handoff persistence rejects the scheduled run without a false success receipt or provider calls",async(t)=>{
 let providerRequests=0;
 t.mock.method(globalThis,"fetch",async()=>{providerRequests++;throw Error("provider must not be called")});
 const {db,runs}=fakeDb({failHandoffWrite:true});
 const env=handoffEnv(db);
 await assert.rejects(runScheduled(env),/handoff receipt write failure/);
 assert.equal(providerRequests,0);
 assert.deepEqual(runs.map(row=>row[0]),["staging-heartbeat"]);
 const health=await(await worker.fetch(request("/healthz"),env)).json();
 assert.deepEqual(health.github_handoff.cron_disabled_receipts,[]);
});

test("configured collector is reported as configured, not falsely marked active without a real receipt",async()=>{
 const {db}=fakeDb();
 const env={DB:db,APP_STAGE:"staging",PAID_PROVIDER_REQUESTS:"enabled",
  ODDS_API_COLLECTION:"enabled",ODDS_API_KEY:"valid_test_only_secret_123",
  ODDS_API_MONTHLY_CREDIT_CAP:"100",ODDS_API_DAILY_CREDIT_CAP:"12"};
 const h=await worker.fetch(request("/healthz"),env);
 assert.equal(h.status,200);
 const x=await h.json();
 assert.equal(x.provider_collection_configured,true);
 assert.equal(x.provider_collection_active,false);
 assert.equal(x.paid_provider_calls,"enabled");
 assert.equal(x.odds_collector_last_run,null);
 const st=await worker.fetch(request("/api/v1/status"),env);
 assert.equal(st.status,200);
 assert.equal((await st.json()).odds_collector_configured,true);
});


test("disabled collection configuration remains readable when D1 daily reads are exhausted",async()=>{
 const env={DB:{prepare(){throw Error("D1 daily read limit reached")}},
  PAID_PROVIDER_REQUESTS:"disabled",ODDS_API_COLLECTION:"disabled",ODDS_API_GITHUB_HANDOFF:"enabled",
  ODDS_API_MONTHLY_CREDIT_CAP:"450",ODDS_API_DAILY_CREDIT_CAP:"12",CF_VERSION_METADATA:{id:"actual-deployment"}};
 const response=await worker.fetch(request("/healthz"),env);
 assert.equal(response.status,200);
 const body=await response.json();
 assert.equal(body.provider_collection_configured,false);
 assert.equal(body.paid_provider_calls,"disabled");
 assert.equal(body.github_handoff.enabled,true);
 assert.deepEqual(body.github_handoff.credit_caps,{monthly:450,daily:12});
 assert.deepEqual(body.github_handoff.cron_disabled_receipts,[]);
 assert.equal(body.github_handoff.worker_version,"actual-deployment");
});
