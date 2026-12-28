'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),zlib=require('node:zlib'),path=require('node:path');
const html=fs.readFileSync(path.join(__dirname,'../docs/dames-picks/classic.html'),'utf8');
const start=html.indexOf('async function getCSV(p)'),end=html.indexOf('// Retry only',start);
assert.ok(start>=0&&end>start);
const logical='captured_at,season,week,game_id,player\n2026-12-01,2026,12,g17,A\n';
const run=async(response)=>{let fallback=0;const ctx={AbortController,setTimeout,clearTimeout,Response,Blob,DecompressionStream,TextDecoder,Uint8Array,Date,m:{csv:t=>t},fetch:async(url)=>{assert.ok(url.includes('.csv.gz?'));return response},fetchData:async()=>{fallback++;return logical}};const get=vm.runInNewContext(html.slice(start,end)+';getCSV',ctx);return {get:()=>get('pp_graded_2026.csv'),fallback:()=>fallback}};
(async()=>{
 let a=await run(new Response(zlib.gzipSync(Buffer.from(logical))));assert.equal(await a.get(),logical);assert.equal(a.fallback(),0);
 let b=await run(new Response(logical));assert.equal(await b.get(),logical);assert.equal(b.fallback(),0);
 let c=await run(new Response('',{status:404}));assert.equal(await c.get(),logical);assert.equal(c.fallback(),1);
 let d=await run(new Response('',{status:503}));await assert.rejects(d.get(),/HTTP 503/);assert.equal(d.fallback(),0);
 let e=await run(new Response(zlib.gzipSync(Buffer.from('invalid'))));await assert.rejects(e.get(),/Invalid NFL grade ledger/);assert.equal(e.fallback(),0);
 console.log('PASS 5 browser API cases: gzip, auto-decoded, legacy 404, upstream 503, corrupt content');
})().catch(e=>{console.error(e);process.exitCode=1});
