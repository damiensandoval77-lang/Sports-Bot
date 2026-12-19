"use strict";
const {test}=require("node:test"),assert=require("node:assert/strict");
const fs=require("node:fs"),vm=require("node:vm"),api=require("../docs/dames-picks/game-predictions.js");
const now=Date.parse("2026-12-18T22:30:00Z"),start="2026-12-19T00:30:00Z",iso=t=>new Date(t).toISOString();
const game={id:"401000001",sport:"NBA",start,home_code:"BOS",away_code:"NYK",state:"pre"};
function forecast(change={}){return {sport:"NBA",game_id:"401000001",start,home:"BOS",away:"NYK",status:"ready",model:"NBA_GAME_V1",
 captured_at:iso(now-300000),forecast_kind:"current",projection:{home_score:115.2,away_score:108.7,total:223.9,home_margin:6.5},
 probabilities:{home_win:.69,away_win:.31,tie:0},ranges:{home_score_80:[100,130],away_score_80:[94,124],total_80:[201,247],home_margin_80:[-10,22]},
 training:{games:399},features:{},calibrated:false,research_only:true,comparisons:[],...change};}
function evidence(change={}){return {schema:api.EVIDENCE_SCHEMA,generated:iso(now),counts:{frozen_forecasts:0,settled:0,pending_final:0},
 projection_accuracy:{},markets:{},validation:{requirements:{train_games:200,train_dates:20,future_games:60,future_scoreable_games:50,future_dates:10},cohorts:{}},...change};}
function report(change={}){return {schema:api.SCHEMA,generated_at:iso(now),games:[forecast()],evidence:evidence(),...change};}
function resolve(change={},g=game,at=now){return api.resolve(report({games:[forecast(change)]}),g,g.sport,at);}
function proof(change={}){return {sport:"NBA",market:"moneyline",model:"NBA_GAME_V1",active:true,validated:true,promotion_authorized:true,status:"passed",...change};}
test("unique ordered teams and exact start bind forecasts across provider ID namespaces",()=>{
 assert.equal(resolve().projection.home_margin,6.5);
 assert.equal(resolve({game_id:"002260001"}).home,"BOS");
 assert.equal(resolve({away:"NY"}).away,"NYK");
 for(const change of [{home:"NYK",away:"BOS"},{sport:"NFL"},{start:"2026-12-19T00:30:01Z"},{home:"UNKNOWN"},{game_id:null}])assert.equal(resolve(change),null);
 for(const g of [{...game,home_code:"NYK",away_code:"BOS"},{...game,start:"2026-12-20T00:30:00Z"},{...game,id:null},{...game,sport:"NFL"}])assert.equal(resolve({},g),null);
 const nflGame={id:"ESPN-1",sport:"NFL",start,home_code:"LAR",away_code:"JAC",state:"pre"};
 const nfl=resolve({sport:"NFL",game_id:"2026_15_JAX_LA",home:"LA",away:"JAX",model:"NFL_GAME_V1"},nflGame);
 assert.equal(nfl.home,"LA");assert.equal(nfl.away,"JAX");
});
test("same fixture duplicates and contradictions are withheld even with one matching ID",()=>{
 for(const second of [forecast(),forecast({game_id:"other"}),forecast({game_id:"other",projection:{home_score:110,away_score:100,total:210,home_margin:10}})]){
  const value=report({games:[forecast(),second]});assert.equal(api.resolve(value,game,"NBA",now),null);
  value.games.reverse();assert.equal(api.resolve(value,game,"NBA",now),null);
 }
 assert.ok(api.resolve(report({games:[forecast(),forecast({start:"2026-12-20T00:30:00Z"})]}),game,"NBA",now));
});
test("report, capture, and source clocks must exist and precede the game",()=>{
 for(const change of [{schema:"wrong"},{generated_at:iso(now+1)},{generated_at:"2026-12-18T22:30:00"},{generated_at:null},{games:null}])
  assert.equal(api.resolve(report(change),game,"NBA",now),null);
 for(const change of [{captured_at:iso(now+1)},{captured_at:null},{captured_at:start},{captured_at:"2026-12-18T22:29:00"},{forecast_kind:null}])assert.equal(resolve(change),null);
 assert.equal(api.resolve(report({generated_at:iso(now-600000)}),game,"NBA",now),null,"capture cannot be after publication");
 const later=now+api.FRESH_MS+1;
 assert.equal(api.resolve(report(),{...game,start:"2026-12-20T00:30:00Z"},"NBA",later),null);
 const lateStart="2026-12-20T00:30:00Z";
 assert.equal(api.resolve(report({games:[forecast({start:lateStart})]}),{...game,start:lateStart},"NBA",later),null,"stale forecasts do not look current");
});
test("started games show only the original saved pregame forecast",()=>{
 const after=Date.parse(start)+600000;
 assert.equal(resolve({},game,after),null);
 assert.equal(resolve({},{...game,state:"live"}),null,"a live state takes precedence over its scheduled start");
 const saved=resolve({forecast_kind:"saved_pregame"},game,after);
 assert.ok(saved);assert.equal(saved.started,true);assert.match(api.compactView(saved).text,/^Pregame/);
 assert.equal(saved.projection.home_score,115.2);
 assert.equal(resolve({forecast_kind:"saved_pregame",captured_at:start},game,after),null);
});
test("a clock transition between publications switches to the exact original and never relabels latest scores",()=>{
 const original=forecast({forecast_kind:"saved_pregame",captured_at:iso(now-600000)});
 const latest={projection:{home_score:130,away_score:100,total:230,home_margin:30},original_forecast:original};
 assert.equal(resolve(latest).projection.home_score,130);
 const frozen=resolve(latest,game,Date.parse(start));
 assert.equal(frozen.projection.home_score,115.2);assert.equal(frozen.kind,"saved_pregame");assert.equal(frozen.captured_at,original.captured_at);
 assert.match(api.compactView(frozen).text,/^Pregame/);
 for(const change of [{game_id:"other"},{sport:"NFL"},{home:"NYK",away:"BOS"},{start:"2026-12-19T00:31:00Z"},
  {forecast_kind:"current"},{captured_at:iso(now-100000)},{captured_at:start},{projection:{home_score:100,away_score:100,total:220,home_margin:0}}])
  assert.equal(resolve({...latest,original_forecast:{...original,...change}},game,Date.parse(start)),null,JSON.stringify(change));
 assert.equal(resolve({...latest,captured_at:iso(now+1)},game,Date.parse(start)),null,"a future-dated parent cannot authorize a nested receipt");
});
test("coherent finite scores are independent of missing probabilities and preserve real zero",()=>{
 for(const projection of [{home_score:115,away_score:108,total:230,home_margin:7},{home_score:null,away_score:0,total:0,home_margin:0},
  {home_score:Infinity,away_score:0,total:Infinity,home_margin:Infinity},{home_score:-1,away_score:0,total:-1,home_margin:-1}])assert.equal(resolve({projection}),null);
 const zero=resolve({projection:{home_score:0,away_score:0,total:0,home_margin:0}});assert.equal(zero.projection.total,0);
 for(const probabilities of [null,{home_win:.8,away_win:.4,tie:0},{home_win:".6",away_win:.4,tie:0},{home_win:NaN,away_win:.4,tie:0}])
  assert.equal(resolve({probabilities}).probabilities,null);
 assert.equal(resolve({probabilities:{home_win:1,away_win:0,tie:0}}).probabilities.away_win,0);
 assert.equal(resolve({status:"unavailable",projection:null}).status,"unavailable");
 assert.equal(api.compactView(resolve({status:"unavailable",projection:null})),null);
});
test("each market needs its own current active promotion authority and stays uncalibrated",()=>{
 const data={validation:{moneyline:proof()}};
 const one=resolve(data);assert.equal(one.validation.moneyline,true);assert.equal(one.validation.spread,false);assert.equal(one.label,"Research estimate");
 for(const change of [{active:false},{validated:false},{promotion_authorized:false},{promotion_authorized:1},{status:"failed"},{model:"NBA_GAME_V2"},{sport:"NFL"},{market:"spread"}])
  assert.equal(resolve({validation:{moneyline:proof(change)}}).validation.moneyline,false);
 const all=resolve({validation:Object.fromEntries(["moneyline","spread","total"].map(m=>[m,proof({market:m})]))});assert.equal(all.label,"Future tests passed");
 assert.equal(resolve({...data,availability_hold:true}).validation.moneyline,false);
 const after=Date.parse(start)+10000;
 const expired=resolve({...data,forecast_kind:"saved_pregame"},game,after);assert.equal(expired.validation.moneyline,false);
});
function comparison(change={}){const side={win_probability:.55,push_probability:.02,loss_probability:.43,conditional_win_probability:.55/.98,
 decimal_odds:1.91,market_no_vig_probability:.5,expected_profit_per_unit:.0705};return {market:"spread",line:-4.5,book:"Book A",observed_at:iso(now-600000),
 captured_at:iso(now-300000),paired_prices:true,outcomes:{home:{...side},away:{...side,win_probability:.43,loss_probability:.55,conditional_win_probability:.43/.98}},...change};}
test("sportsbook comparison preserves home spread orientation and missing prices",()=>{
 const value=resolve();const c=api.comparisonView(comparison(),value,now);assert.equal(c.outcomes[0].label,"NYK +4.5");assert.equal(c.outcomes[1].label,"BOS -4.5");
 const unpriced=api.comparisonView(comparison({paired_prices:false}),value,now);assert.equal(unpriced.outcomes[0].market,null);assert.equal(unpriced.outcomes[0].ev,null);
 const zero=comparison();zero.outcomes.home.expected_profit_per_unit=0;assert.equal(api.comparisonView(zero,value,now).outcomes[1].ev,0);
 for(const change of [{observed_at:iso(now+1)},{captured_at:start},{observed_at:null},{market:"player_points"},{line:null}])assert.equal(api.comparisonView(comparison(change),value,now),null);
});
test("results require the matched evidence report and never infer zero-sample accuracy",()=>{
 assert.equal(api.evidenceView(report({evidence:evidence({schema:"old"})}),now),null);
 assert.equal(api.evidenceView(report({evidence:evidence({generated:iso(now-1)})}),now),null);
 const stats={games:0,score_mae:0,margin_mae:0,total_mae:0,winner_wins:0,winner_losses:0,winner_pushes:0,winner_hit_rate:1};
 const v=api.evidenceView(report({evidence:evidence({projection_accuracy:{"NBA|NBA_GAME_V1":stats}})}),now);
 assert.equal(v.performance[0].games,0);assert.equal(v.performance[0].score_mae,null);assert.equal(v.performance[0].winner.hit_rate,null);
 stats.games=4;stats.winner_wins=2;stats.winner_losses=1;stats.winner_pushes=1;stats.score_mae=10.5;
 const settled=api.evidenceView(report({evidence:evidence({projection_accuracy:{"NBA|NBA_GAME_V1":stats}})}),now).performance[0];
 assert.equal(settled.score_mae,10.5);assert.equal(settled.winner.hit_rate,2/3,"hit rate is computed from supplied counts, not trusted display text");
 const market={games:4,wins:2,losses:1,pushes:1,hit_rate:1};
 const grades=api.evidenceView(report({evidence:evidence({markets:{"NBA|spread|NBA_GAME_V1":market}})}),now).markets;
 assert.equal(grades[0].hit_rate,2/3);market.pushes=2;
 assert.equal(api.evidenceView(report({evidence:evidence({markets:{"NBA|spread|NBA_GAME_V1":market}})}),now).markets.length,0);
});
test("current validation progress excludes inactive revisions while historical performance remains separate",()=>{
 const validation={cohorts:{"NFL|moneyline|NFL_GAME_V1":proof({sport:"NFL",model:"NFL_GAME_V1",active:false}),
  "NFL|moneyline|NFL_GAME_V2":proof({sport:"NFL",model:"NFL_GAME_V2"}),
  "NBA|moneyline|NBA_GAME_V1":proof({active:null})}};
 const data=report({evidence:evidence({validation,projection_accuracy:{"NFL|NFL_GAME_V1":{games:3,score_mae:8,margin_mae:10,total_mae:11}}})});
 const view=api.evidenceView(data,now);assert.deepEqual(view.cohorts.map(row=>row.model),["NFL_GAME_V2"]);
 assert.equal(view.performance[0].model,"NFL_GAME_V1");assert.equal(view.performance[0].games,3);
});
class Node {
 constructor(tag){this.tagName=tag.toUpperCase();this.children=[];this.attributes={};this._text="";this.id="";this.className="";this.open=false;}
 set textContent(value){this._text=String(value);this.children=[];}
 get textContent(){return this._text+this.children.map(x=>x.textContent).join("");}
 set innerHTML(_){throw new Error("Unsafe HTML insertion");}
 append(...nodes){for(const node of nodes){if(node.parentNode)node.parentNode.children=node.parentNode.children.filter(x=>x!==node);node.parentNode=this;this.children.push(node);}}
 replaceChildren(...nodes){this.children=[];this._text="";this.append(...nodes);}
 setAttribute(key,value){this.attributes[key]=String(value);}
}
function documentMock(){
 const body=new Node("body"),host=new Node("div");host.id="app-results-research";body.append(host);
 const all=node=>[node,...node.children.flatMap(all)],listeners=new Map(),events=[];
 return {body,hidden:false,readyState:"complete",events,createElement:tag=>new Node(tag),querySelector:selector=>all(body).find(n=>"#"+n.id===selector)||null,
  addEventListener:(type,fn)=>{if(!listeners.has(type))listeners.set(type,[]);listeners.get(type).push(fn);},
  dispatchEvent:event=>{events.push(event.type);for(const fn of listeners.get(event.type)||[])fn(event);return true;},all:()=>all(body)};
}
test("detail shows score, moneyline, correctly signed home handicap, total, research and missing lineup context",()=>{
 const doc=documentMock(),detail=api.renderDetail(doc,resolve(),now),text=detail.textContent;
 for(const expected of ["Research estimate","115.2","108.7","Model win probability","NYK 31.0%","BOS 69.0%","BOS -6.5","223.9","uncalibrated","Starting lineups are unconfirmed.","399 prior completed games"])
  assert.ok(text.includes(expected),expected);
 const nflGame={...game,sport:"NFL",home_code:"BUF",away_code:"NE"};
 const nfl=resolve({sport:"NFL",home:"BUF",away:"NE",model:"NFL_GAME_V1",probabilities:{home_win:.6,away_win:.39,tie:.01}},nflGame);
 assert.match(api.renderDetail(doc,nfl,now).textContent,/Tie 1\.0%/);assert.match(api.renderDetail(doc,nfl,now).textContent,/Starting quarterbacks are unconfirmed/);
 assert.match(api.renderDetail(doc,{started:true},now).textContent,/No saved pregame forecast/);
});
test("untrusted bookmaker and model labels remain plain text and panels are idempotent",()=>{
 const malicious='<img src=x onerror="bad()">',doc=documentMock();
 const value=resolve({comparisons:[comparison({book:malicious})]});
 const detail=api.renderDetail(doc,value,now);assert.ok(detail.textContent.includes(malicious));
 assert.equal(detail.children.some(n=>n.tagName==="IMG"),false);
 const stats={games:2,score_mae:8,margin_mae:10,total_mae:14,winner_wins:1,winner_losses:1,winner_pushes:0};
 const data=report({evidence:evidence({projection_accuracy:{["NBA|"+malicious]:stats}})});
 const first=api.renderResults(doc,data,now);first.open=true;
 for(let i=0;i<5;i++)assert.equal(api.renderResults(doc,data,now),first);
 assert.equal(doc.all().filter(n=>n.id==="game-prediction-results").length,1);assert.equal(first.open,true);assert.ok(first.textContent.includes(malicious));
 assert.ok(first.textContent.includes("Separate from player-prop results"));assert.ok(!first.textContent.includes("100%"));
});
test("empty Results has explicit zero and no implied accuracy improvement",()=>{
 const panel=api.renderResults(documentMock(),report(),now);
 assert.match(panel.textContent,/0 saved forecasts · 0 verified finals/);
 assert.match(panel.textContent,/No settled prospective score forecasts yet/);
 assert.match(panel.textContent,/Accuracy improvement is unconfirmed/);
});
test("browser refresh updates cards, expires current forecasts and never duplicates Results",async()=>{
 const source=fs.readFileSync(require.resolve("../docs/dames-picks/game-predictions.js"),"utf8"),doc=documentMock(),window={document:doc};
 let at=now,served=report();const timers=[];
 class Clock extends Date {static now(){return at;}}
 vm.runInNewContext(source,{window,Date:Clock,Intl,AbortSignal:{timeout:()=>null},CustomEvent:class{constructor(type){this.type=type;}},
  setInterval:fn=>timers.push(fn),fetch:async()=>({ok:true,json:async()=>structuredClone(served)})});
 const flush=()=>new Promise(r=>setImmediate(r));await flush();
 assert.equal(window.DS5GamePredictions.version(),1);assert.match(window.DS5GamePredictions.compact(game,"NBA").text,/Model/);
 assert.ok(doc.events.includes("ds5:game-predictions-updated"));
 at=Date.parse(start)+10000;assert.equal(window.DS5GamePredictions.compact(game,"NBA"),null);
 served=report({generated_at:iso(at),games:[forecast({forecast_kind:"saved_pregame"})],evidence:evidence({generated:iso(at)})});
 for(const timer of timers)timer();await flush();
 assert.match(window.DS5GamePredictions.compact(game,"NBA").text,/Pregame/);
 assert.equal(doc.all().filter(n=>n.id==="game-prediction-results").length,1);
});
test("existing Today and game-detail integrations retain sportsbook rows and listen for report updates",()=>{
 const today=fs.readFileSync(require.resolve("../docs/dames-picks/simple-today.js"),"utf8"),lines=fs.readFileSync(require.resolve("../docs/dames-picks/game-lines.js"),"utf8");
 assert.match(today,/DS5GamePredictions\?\.compact\(g,source\.league,now\)/);assert.match(today,/ds5:game-predictions-updated/);
 assert.match(lines,/DS5GamePredictions\?\.detail\(game,selected\.league,now\)/);assert.match(lines,/ds5:game-predictions-updated/);
 assert.match(lines,/Pregame team markets/);assert.match(today,/if\(card\.footer\)button\.append/);
 const html=fs.readFileSync(require.resolve("../docs/dames-picks/index.html"),"utf8");
 assert.equal((html.match(/src="game-predictions\.js/g)||[]).length,1);assert.equal((html.match(/href="game-predictions\.css/g)||[]).length,1);
});
