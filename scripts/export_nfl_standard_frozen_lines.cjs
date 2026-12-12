#!/usr/bin/env node
"use strict";
// Read-only transformation of the existing public NFL settlement inputs. The
// only permitted output is stdout or the explicitly named compact derivative.
const fs = require("node:fs");
const {execFileSync}=require("node:child_process");
const {createHash}=require("node:crypto");
const path = require("node:path");
require("../docs/dames-picks/feeds.js");
const {csv, reconcileNFLSettlementCards} = globalThis.DamesPicksModel;
const schema = "NFL_STANDARD_FROZEN_LINES_V1";
const columns = ["game_id","player_id","player","team","opponent","stat","line","captured_at","pick"];
const time = s => typeof s === "string" && /(?:Z|[+-]\d{2}:\d{2})$/.test(s) ? Date.parse(s) : NaN;
const value = x => typeof x === "string" && x.trim() === x && !!x;
function build(schedule, graded, pending) {
  if (!Array.isArray(schedule?.games) || schedule.season !== 2026 || !schedule.games.length ||
      !Array.isArray(graded) || !Array.isArray(pending)) throw Error("Missing NFL settlement inputs");
  const games = new Map();
  for (const g of schedule.games) {
    if (!g || !/^2026_\d{2}_[A-Z]{2,3}_[A-Z]{2,3}$/.test(g.game_id) || !Number.isFinite(time(g.kickoff_utc)) ||
        !value(g.home) || !value(g.away) || g.home === g.away || games.has(g.game_id))
      throw Error("Ambiguous or invalid NFL schedule: " + g?.game_id);
    games.set(g.game_id, g);
  }
  // Do not publish unrelated legacy rows from the archive. Teams must match the
  // exact fixture. The public settlement adapter also checks final state and
  // exact provider game/training evidence where the public version requires it.
  const valid = r => {
    const g = games.get(r?.game_id);
    if (!g || r.odds_type !== "standard" ||
        !(time(r.captured_at) < time(g.kickoff_utc)) || !r.line?.trim() ||
        !Number.isFinite(Number(r.line)) || Number(r.line)<0 ||
        !value(r.player_id) || !value(r.player) || !value(r.stat)) return false;
    return (r.team===g.home && r.opponent===g.away) || (r.team===g.away && r.opponent===g.home);
  };
  const standard = reconcileNFLSettlementCards([], graded.filter(valid), pending.filter(valid), schedule);
  const rows = standard.map(r => [r.gameId,r.playerId,r.player,r.team,r.opponent,r.stat,
    r.line,new Date(time(r.captured)).toISOString(),r.direction === "MORE" ? "More" : "Less"]);
  rows.sort((a,b) => a[0].localeCompare(b[0]) || a[1].localeCompare(b[1]) ||
    a[3].localeCompare(b[3]) || a[5].localeCompare(b[5]) ||
    time(a[7])-time(b[7]) || a[6]-b[6] || a[8].localeCompare(b[8]));
  const gameStarts=Object.fromEntries([...new Set(rows.map(r=>r[0]))].map(id=>[id,games.get(id).kickoff_utc]));
  return {schema, season:2026, coverage:"PUBLICLY_VALIDATED_FROZEN_SETTLEMENT_SUBSET",
    opening_available:false, current_available:false, sequence_available:false,
    source_paths:["docs/nfl/data/pp_graded_2026.csv","docs/nfl/data/pp_grading_pending_2026.csv","docs/nfl/data/schedule_2026.json"],
    columns, game_starts:gameStarts, records:rows};
}
function csvSource(text){
  const header=text.split(/\r?\n/,1)[0].split(",");
  for(const k of ["game_id","player_id","player","team","opponent","stat","line","captured_at","pick","odds_type","grade_status","matchup_evidence"])
    if (!header.includes(k)) throw Error("Missing NFL settlement column: "+k);
  return csv(text);
}
function dated(date,commit) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)|| !/^[0-9a-f]{40}$/.test(commit))
    throw Error("Expected yyyy-mm-dd and exact Git commit");
  const sources=["schedule_2026.json","pp_graded_2026.csv","pp_grading_pending_2026.csv"];
  const bytes=sources.map(file=>execFileSync("git",["show",commit+":docs/nfl/data/"+file],{maxBuffer:64*1024*1024}));
  const out=build(JSON.parse(bytes[0].toString("utf8")),csvSource(bytes[1].toString("utf8")),csvSource(bytes[2].toString("utf8")));
  if (!out.records.length) throw Error("No validated NFL frozen rows for dated snapshot");
  return {snapshot_date:date,source_commit:commit,
    source_sha256:Object.fromEntries(sources.map((f,i)=>[f,createHash("sha256").update(bytes[i]).digest("hex")])),...out};
}
function main() {
  if (process.argv.length===5 && process.argv[2]==="--dated") {
    process.stdout.write(JSON.stringify(dated(process.argv[3],process.argv[4]))+"\n");
    return;
  }

  const directory=path.resolve(__dirname,"../docs/nfl/data");
  const filename=path.join(directory,"standard_frozen_line_history_2026.json");
  const read=(f)=>fs.readFileSync(path.join(directory,f),"utf8");
  const out=build(JSON.parse(read("schedule_2026.json")),
    csvSource(read("pp_graded_2026.csv")),csvSource(read("pp_grading_pending_2026.csv")));
  if (!out.records.length) throw Error("No validated NFL frozen rows; refusing empty replacement");
  const body=JSON.stringify(out)+"\n";
  if (process.argv.length===2) process.stdout.write(body);
  else if (process.argv.length===3 && process.argv[2]==="--write") fs.writeFileSync(filename,body);
  else throw Error("Usage: export_nfl_standard_frozen_lines.cjs [--write | --dated YYYY-MM-DD SOURCE_COMMIT]");
}
module.exports={build,csvSource};
if (require.main === module) main();
