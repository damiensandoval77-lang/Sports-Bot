/** Exercise the real scheduled handler and native workerd fetch, with all
 * outbound traffic intercepted locally. Only a fixed dummy token is used. */
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {resolve} from "node:path";
import {build} from "esbuild";
import {Miniflare,Log,LogLevel,convertV4MiniflareOptions} from "miniflare";

const root=resolve(import.meta.dirname,"..");
const TOKEN="github_pat_runtime_test_only_123456789";
const SCHEDULE_URL="https://raw.githubusercontent.com/damiensandoval77-lang/Sports-Bot/main/docs/nfl/data/schedule_2026.json";
const MINUTE=60_000,HOUR=60*MINUTE;
const iso=value=>new Date(value).toISOString();

export async function verifyGithubClockRuntime(){
 const config=JSON.parse(readFileSync(resolve(root,"wrangler.jsonc"),"utf8"));
 const bundled=await build({absWorkingDir:root,bundle:true,write:false,format:"esm",platform:"browser",
  stdin:{resolveDir:root,contents:`
   import worker from "./src/worker.js";
   let receipt;
   // Capture only the existing safe receipt; never replace native fetch.
   console.info=message=>{
    const prefix="GitHub clock receipt: ";
    if(typeof message==="string"&&message.startsWith(prefix))receipt=JSON.parse(message.slice(prefix.length));
   };
   export default {async scheduled(controller,env){
    const pending=[];
    worker.scheduled(controller,env,{waitUntil:promise=>pending.push(promise)});
    await Promise.all(pending);
   },async fetch(request,env){
    // Invoke the production scheduled handler inside workerd, using the
    // controller's documented epoch-millisecond timestamp shape.
    const scheduledTime=Number(new URL(request.url).searchParams.get("time"));
    await env.CLOCK_RUNTIME.scheduled({cron:"*/15 * * * *",scheduledTime});
    return Response.json(receipt??null);
   }};
  `}});
 const cases=[...[null,301,302,303,307,308].map(redirectStatus=>({redirectStatus})),
  {redirectStatus:null,scheduleStatus:403},{redirectStatus:null,scheduleStatus:302},{redirectStatus:null,invalidSchedule:true}];
 for(const {redirectStatus,scheduleStatus,invalidSchedule} of cases){
  const now=Date.now(),scheduled=now-1000,calls=[];
  const schedule={season:2026,game_count:272,generated_at:iso(now-HOUR),
   games:Array.from({length:272},(_,i)=>({
    game_id:`2026_${String(Math.floor(i/16)+1).padStart(2,"0")}_${String.fromCharCode(65+i%26)}${String.fromCharCode(65+Math.floor(i/26))}_ZZ`,
    kickoff_utc:iso(now-24*HOUR)
   }))};
  const mf=new Miniflare(convertV4MiniflareOptions({name:"clock-runtime-test",modules:true,script:bundled.outputFiles[0].text,
   compatibilityDate:config.compatibility_date,compatibilityFlags:config.compatibility_flags||[],
   cf:false,log:new Log(LogLevel.ERROR),
   bindings:{...config.vars,GITHUB_ACTIONS_WAKE_TOKEN:TOKEN},serviceBindings:{CLOCK_RUNTIME:"clock-runtime-test"},
   outboundService:async request=>{
    const url=new URL(request.url);
    calls.push({url:request.url,method:request.method});
    assert.ok(request.url===SCHEDULE_URL||url.origin==="https://api.github.com","No other public path, redirect or provider destination may be contacted");
    if(request.url===SCHEDULE_URL){
     assert.equal(request.headers.get("Authorization"),null);
     assert.equal(request.method,"GET");
     if(scheduleStatus)return new Response(TOKEN,{status:scheduleStatus,headers:{Location:"https://redirect.invalid/never-contact"}});
     return Response.json(invalidSchedule?{}:schedule);
    }
    assert.equal(request.headers.get("Authorization"),"Bearer "+TOKEN);
    if(request.method==="POST"){
     assert.ok(url.pathname.endsWith("/nba-odds-github-collector.yml/dispatches"));
     const body=await request.json();
     assert.deepEqual(body,{ref:"main",inputs:{wake_slot:"cloudflare-cron:"+iso(Math.floor(scheduled/(15*MINUTE))*15*MINUTE)}});
     return redirectStatus===null?new Response(null,{status:204}):
      new Response(TOKEN,{status:redirectStatus,headers:{Location:"https://redirect.invalid/never-contact"}});
    }
    const active=/\/(nfl-prizepicks-line-logger|nfl-schedule-publish)\.yml\//.test(url.pathname)?[{
     id:1,head_branch:"main",event:"workflow_dispatch",status:"in_progress",conclusion:null,
     created_at:iso(now-40*MINUTE),run_started_at:iso(now-39*MINUTE),updated_at:iso(now-30*MINUTE)
    }]:[];
    return Response.json({workflow_runs:active});
   }}));
  try{
   const response=await mf.dispatchFetch("http://runtime.test/receipt?time="+scheduled);
   assert.equal(response.status,200);
   const receipt=await response.json();
   const refresh=(scheduleStatus||invalidSchedule)&&[0,1,8,9,10,11].includes(new Date(now).getUTCMonth());
   const expectedCalls=refresh?6:5;
   if(calls.length!==expectedCalls)console.log("Runtime test safe receipt:",receipt);
   assert.equal(calls.length,expectedCalls,"Only existing reads, NBA dispatch and optional schedule recovery may run");
   assert.equal(calls.filter(call=>call.method==="POST").length,1);
   assert.equal(calls.filter(call=>call.url===SCHEDULE_URL).length,1);
   assert.ok(calls.every(call=>call.url===SCHEDULE_URL||new URL(call.url).origin==="https://api.github.com"));
   assert.equal(JSON.stringify(receipt).includes(TOKEN),false);
   assert.deepEqual(receipt.schedule_read,scheduleStatus?{status:"blocked",reason:`github_http_${scheduleStatus}`}:
    invalidSchedule?{status:"blocked",reason:"schedule_validation_failed"}:{status:"verified"});
   if(redirectStatus===null){
    assert.equal(receipt.status,"checked");
    assert.equal(receipt.workflows.nba.status,"dispatch_accepted");
   }else{
    assert.equal(receipt.status,"partial_failure");
    assert.deepEqual(receipt.workflows.nba,{status:"blocked",reason:`github_http_${redirectStatus}`});
   }
  }finally{await mf.dispose();}
 }
 console.log("PASS REAL WORKERD CLOCK: native fetch, redirect rejection and safe schedule diagnostics; zero external requests");
}
