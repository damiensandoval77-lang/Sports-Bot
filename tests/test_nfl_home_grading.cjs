"use strict";
const assert=require("node:assert/strict"),test=require("node:test"),fs=require("node:fs"),path=require("node:path");
const folder=path.join(__dirname,"../docs/dames-picks");
const ds=fs.readFileSync(path.join(folder,"ds5-v1.js"),"utf8");
const c=ds.slice(ds.indexOf(" function nflSeasonGrades("),ds.indexOf(" function renderGrades("));
const read=new Function(c+";return nflSeasonGrades")();
const SAMPLE={season:2026,official_grading_scope:"FROZEN_STANDARD_LINE_ONLY",source_snapshot_status:"verified",
 standard_wins:1189,standard_settled:2343,standard_graded_picks_including_pushes:2398,standard_pending_picks:479,standard_hit_rate:50.75};
test("NFL shows season decisions, never counts pending or pushes as losses",()=>{
 const a=read(SAMPLE);
 assert.equal(a.wins,1189);assert.equal(a.losses,1154);assert.equal(a.pushes,55);assert.equal(a.pending,479);
 assert.equal(a.percent.toFixed(2),"50.75");
});
test("NFL rejects missing, nonstandard or arithmetically inconsistent public health",()=>{
 for(const x of [null,{...SAMPLE,standard_hit_rate:99},{...SAMPLE,standard_settled:1000},
  {...SAMPLE,official_grading_scope:"MIXED"},{...SAMPLE,source_snapshot_status:"unverified"},
  {...SAMPLE,standard_graded_picks_including_pushes:2000}])assert.equal(read(x),null);
});
test("scope labels and cached league re-entry use separate state",()=>{
 assert.match(ds,/NFL grading \(2026 season\)/);assert.match(ds,/Grading \(Last 30 Days\)/);
 assert.match(ds,/Published NFL grading totals unavailable/);
 const source=fs.readFileSync(path.join(folder,"concept-3-connected.js"),"utf8");
 assert.match(source,/get\("nfl\/data\/grading_health_2026.json"/);
 assert.match(source,/if\(!force&&state\.nflReady&&Date\.now\(\)-lastNFLLoad<300000\)\{if\(state\.league==="NFL"\)\{changeNotice\(nflLoadedNotice\(\)\);render\(\);\}return\}/);
});