/* Local hypothetical drafts over exact published contracts. No wager submission. */
((root) => {
  "use strict";
  const SCHEMA = "DAMES_LOCAL_SLIP_DRAFT_V1", STORAGE_KEY = "dames.slip-draft.v1", MAX_PICKS = 6;
  const SPORTS = new Set(["NBA", "NFL"]), TYPES = new Set(["power", "flex"]);
  const finite = value => typeof value === "number" && Number.isFinite(value);
  const probability = value => finite(value) && value >= 0 && value <= 1;
  const object = value => value !== null && typeof value === "object" && !Array.isArray(value);
  const clean = value => typeof value === "string" ? value.trim() : "";
  const id = value => typeof value === "string" ? value.trim() : Number.isSafeInteger(value) && value > 0 ? String(value) : "";
  const time = value => finite(value) ? value : typeof value === "string" && /(?:Z|[+-]\d{2}:\d{2})$/i.test(value) ? Date.parse(value) : NaN;
  const ageLimit = league => league === "NBA" ? 30 * 60000 : 12 * 3600000;
  const copy = value => JSON.parse(JSON.stringify(value));
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
  const sideName = side => side === -1 ? "Less" : "More";
  function dayAt(value) {
    const parts = new Intl.DateTimeFormat("en-CA", {timeZone:"America/New_York", year:"numeric", month:"2-digit", day:"2-digit"}).formatToParts(value);
    return ["year", "month", "day"].map(name => parts.find(p => p.type === name)?.value).join("-");
  }
  function identity(record, league) {
    if (!SPORTS.has(league) || !object(record) || !object(record.game) || !id(record.game.id) ||
        !finite(time(record.game.start)) || !clean(record.player) || !clean(record.stat) ||
        !finite(record.line) || record.line < 0 || record.line > 1000000 || record.kind === "forecast") return null;
    const canonical = id(record.playerId), provider = id(record.providerPlayerId), namespace = clean(record.sourceIdentity);
    if (!canonical && !(provider && namespace)) return null;
    const aliases = [];
    if (canonical) aliases.push("canonical:" + canonical);
    if (provider && namespace) aliases.push("provider:" + namespace.toLowerCase() + ":" + provider);
    const result = {league, game:id(record.game.id), start:new Date(time(record.game.start)).toISOString(),
      player:clean(record.player), playerId:canonical || null, providerPlayerId:provider || null,
      sourceIdentity:namespace || null, aliases, team:clean(record.team), stat:clean(record.target) || clean(record.stat),
      label:clean(record.market) || clean(record.stat), line:record.line};
    result.key = JSON.stringify([league, result.game, result.start, aliases[0], result.team, result.stat, result.line]);
    return result;
  }
  function sameFamily(a, b) {
    return a.league === b.league && a.game === b.game && a.stat === b.stat && a.aliases.some(key => b.aliases.includes(key));
  }
  function sameContract(a, b) {
    return sameFamily(a, b) && a.start === b.start && a.team === b.team && a.line === b.line;
  }
  function safeRecord(record) {
    try {
      const text = JSON.stringify(record, (key, value) => {
        if (typeof value === "number" && !Number.isFinite(value)) throw Error("invalid number");
        return value;
      });
      return text && text.length <= 100000 ? JSON.parse(text) : null;
    } catch { return null; }
  }
  function initialSide(record) {
    const value = record.learning?.side ?? record.signal?.side;
    return value === -1 || /^(?:less|under)$/i.test(String(value)) ? -1 : 1;
  }
  function restore(value) {
    const result = {schema:SCHEMA, format:"power", stake:10, legs:[]}; let skipped = 0;
    if (!object(value) || value.schema !== SCHEMA || !Array.isArray(value.legs)) return {draft:result, skipped:0, invalid:!!value};
    if (TYPES.has(value.format)) result.format = value.format;
    result.stake = value.stake === null ? null : finite(value.stake) && value.stake >= 0 && value.stake <= 1000000 ? value.stake : 10;
    for (const leg of value.legs) {
      const record = object(leg) && safeRecord(leg.record), contract = record && identity(record, leg.league);
      if (!contract || ![1,-1].includes(leg.side) || result.legs.length === MAX_PICKS ||
          result.legs.some(other => sameFamily(identity(other.record, other.league), contract))) { skipped++; continue; }
      result.legs.push({key:contract.key, league:leg.league, side:leg.side, record,
        selectedAt:finite(time(leg.selectedAt)) ? new Date(time(leg.selectedAt)).toISOString() : null});
    }
    return {draft:result, skipped, invalid:false};
  }
  function modelProbability(leg, current, q, now, qualified, calibrationVerified) {
    const contract = identity(leg.record, leg.league), unavailable = reason => ({ok:false, probability:null, push:null, reason});
    if (!object(q)) return unavailable("No exact model is attached to this saved line.");
    // Do not accept DS5Learning's legacy display-name fallback as canonical identity.
    if (!contract.playerId || q.sport !== leg.league || id(q.pid) !== contract.playerId || id(q.game) !== contract.game ||
        time(q.start) !== time(contract.start) || q.team !== contract.team || q.line !== contract.line ||
        !(q.stat === contract.stat || !current.target && q.label === current.stat) ||
        time(q.capture) !== time(current.capturedAt)) return unavailable("The model does not match this exact player, game and line.");
    if (![1,-1].includes(q.side) || q.probability_side !== q.side || q.probability_line !== contract.line ||
        !clean(q.cohort) || q.probability_cohort !== q.cohort || q.probability_model !== q.chosen ||
        !["A","B","C","D","E"].includes(q.chosen) || !finite(q.models?.[q.chosen]) ||
        !probability(q.p) || !probability(q.push_probability) || q.p + q.push_probability > 1 + 1e-9)
      return unavailable("An explicit winning side and push probability are required.");
    let expectedCohort=q.cohort.startsWith("v1|")?"v1|"+q.sport+" "+q.stat+"|"+q.chosen+(q.chosen==="E"?"|"+q.revision:"")+(q.probability_revision?"|"+q.probability_revision:""):
      q.sport+" "+q.stat+"|"+q.source_model;
    if(q.cohort!==expectedCohort||q.period!=="full_game"||q.is_standard!==true||q.bookmaker!=="prizepicks")
      return unavailable("The model's market, version or full-game scope does not match this contract.");
    const observed = time(q.observed), captured = time(q.capture), saved = time(q.saved), start = time(q.start);
    if (!(observed <= captured && captured <= saved && saved <= now && now - saved < 90 * 60000 &&
          now - observed < ageLimit(leg.league) && now < start && now < time(q.provider_start || q.start)))
      return unavailable(now >= Math.min(start, time(q.provider_start || q.start)) ? "This game has started; its saved estimate is paused." : "The model or source line needs a fresh update.");
    if (!Array.isArray(q.reasons) || !q.reasons.every(x => typeof x === "string") || !Array.isArray(q.context?.flags))
      return unavailable("Availability and model review evidence are incomplete.");
    if (q.reasons.includes("availability") || q.context.flags.includes("availability"))
      return unavailable("Availability hold: this player's status needs review.");
    let certified = false;
    try { certified = qualified?.(q, now) === true; } catch { /* Missing qualification stays research. */ }
    let calibrationProof=false;try{calibrationProof=calibrationVerified?.(q)===true;}catch{}
    const calibrated = certified && calibrationProof && (q.models[q.chosen]-q.line)*q.side>0 &&
      probability(q.calibrated) && q.calibrated + q.push_probability <= 1 + 1e-9;
    const original = calibrated ? q.calibrated : q.p, opposite = leg.side !== q.probability_side;
    const p = opposite ? Math.max(0, 1 - original - q.push_probability) : original;
    return {ok:true, probability:p, push:q.push_probability, opposite, kind:calibrated ? "calibrated" : "raw",
      certified:calibrated && !opposite, research_only:!calibrated || opposite || q.research_only === true,
      label:(calibrated ? "Calibrated" : "Raw model") + " " + sideName(leg.side),
      reason:opposite ? "Opposite-side chance = 1 − original win chance − explicit push chance." :
        calibrated ? "Exact selected-side calibrated estimate." : "Research estimate; calibration has not cleared the current gate.",
      model:q.chosen, fixture:q.fixture || q.game, stat:q.stat, observed:q.observed, capture:q.capture,
      source:q.source || "Published model", model_revision:q.revision || null, q};
  }
  function evaluateStates(legs, format, payouts, math, reversions = null) {
    if (!Array.isArray(legs) || legs.length < 2 || legs.length > MAX_PICKS || !math?.evaluate || !math?.basePayouts ||
        !Array.isArray(payouts) || payouts.length !== legs.length + 1 || !payouts.every(x => finite(x) && x >= 0 && x <= 1000000) ||
        !legs.every(x => probability(x.probability) && probability(x.push) && x.probability + x.push <= 1 + 1e-9))
      return {ok:false, error:"Exact probabilities and payouts are unavailable."};
    const allHit = legs.reduce((p, leg) => p * leg.probability, 1);
    if (legs.every(leg => leg.push === 0)) return {...math.evaluate(legs.map(x => x.probability), payouts), all_hit_probability:allHit};
    if (legs.filter(leg => leg.push > 0).length > 1)
      return {ok:false, all_hit_probability:allHit, error:"Multiple possible ties need verified settlement rules; payout estimates are unavailable."};
    const n = legs.length, type = format.split("_")[1], base = math.basePayouts(n, type);
    if (!base || !["power","flex"].includes(type)) return {ok:false, error:"Unsupported payout format."};
    const adjusted = !same(base, payouts), returns = new Map(); let error = null;
    function finish(states, mass) {
      const ties = states.filter(x => x === "tie").length, wins = states.filter(x => x === "win").length;
      let vector = payouts;
      if (ties) {
        const target = n === 2 ? format + ":tie" : (n === 3 && type === "flex" ? "2_power" : (n-1) + "_" + type);
        const indices = states.map((state, i) => state === "tie" ? null : i).filter(i => i !== null);
        vector = object(reversions) ? reversions[target + "@" + indices.join(",")] ?? reversions[target] : null;
        if (vector == null && !adjusted) vector = n === 2 ? [0,1.5] : math.basePayouts(n-1, n === 3 && type === "flex" ? "power" : type);
        if (!Array.isArray(vector) || vector.length !== (n === 2 ? 2 : n) || !vector.every(x => finite(x) && x >= 0 && x <= 1000000)) {
          error = "This adjusted payout needs a verified tie reversion quote."; return;
        }
      }
      const gross = vector[wins]; returns.set(gross, (returns.get(gross) || 0) + mass);
    }
    function walk(index, states, mass) {
      if (index === n) { finish(states, mass); return; }
      const leg = legs[index];
      for (const [state, p] of [["win",leg.probability],["loss",Math.max(0,1-leg.probability-leg.push)],["tie",leg.push]])
        if (p > 0) walk(index+1, [...states,state], mass*p);
    }
    walk(0, [], 1);
    if (error) return {ok:false, all_hit_probability:allHit, error};
    let gross=0, second=0, profit=0, any=0, partial=0, refund=0, loss=0;
    for (const [pay,mass] of returns) {
      gross += pay*mass; second += pay*pay*mass;
      if (pay>1) profit+=mass; if (pay>0) any+=mass; if (pay>0 && pay<1) partial+=mass;
      if (pay===1) refund+=mass; if (pay<1) loss+=mass;
    }
    return {ok:true, expected_return:gross-1, expected_gross_return:gross, profit_probability:profit,
      any_return_probability:any, partial_return_probability:partial, refund_probability:refund, loss_probability:loss,
      full_loss_probability:1-any, variance:Math.max(0,second-gross*gross), all_hit_probability:allHit,
      return_distribution:[...returns].sort((a,b)=>a[0]-b[0]).map(([gross_return,probability])=>({gross_return,probability}))};
  }
  function marketEvidence(leg, report, api, now) {
    const empty={status:"unavailable",model_probability:leg.probability,market_probability:null,blend_probability:null,
      blend_validated:false,used_for_probability:false,reason:"No fresh exact-contract market comparison."};
    if(!leg.ok||!api?.freshReport?.(report,now)||!api.candidateView)return {...leg,market:empty};
    const q=leg.q,kind=leg.kind,cohort=[q.sport,q.stat,q.cohort,q.revision||"-",q.probability_revision||"-",kind].join("|");
    const rows=report.sports?.[q.sport]?.candidates;
    const expected=kind==="calibrated"?q.calibrated:q.p;
    const matches=Array.isArray(rows)?rows.filter(row=>row?.cohort===cohort&&row.probability_kind===kind&&
      row.pid===id(q.pid)&&id(row.game)===id(q.game)&&time(row.start)===time(q.start)&&row.stat===q.stat&&
      row.line===q.line&&row.side===q.probability_side&&time(row.observed)===time(q.observed)&&
      probability(row.model_probability)&&Math.abs(row.model_probability-expected)<1e-9):[];
    if(matches.length!==1)return {...leg,market:empty};
    const row=matches[0],view=api.candidateView(row,q.sport,now);
    if(!view||!probability(view.market_probability))return {...leg,market:empty};
    const study=report.sports[q.sport]?.experiment?.cohorts?.find(item=>item?.cohort===cohort);
    const plan=study&&api.samplePlanView?.(study.sample_plan,now), metrics=study?.metrics;
    const scoreKeys=["model","market","blend"];
    const scored=scoreKeys.every(key=>object(metrics?.[key])&&metrics[key].samples===study.holdout_samples&&
      probability(metrics[key].brier)&&finite(metrics[key].log_loss)&&metrics[key].log_loss>=0);
    const intervals=study?.improvement_intervals;
    const improved=["model","market"].every(key=>Array.isArray(intervals?.[key])&&intervals[key].length===2&&
      intervals[key].every(finite)&&intervals[key][0]<=intervals[key][1]&&intervals[key][1]<0);
    const validated=row.blend_validated===true&&study?.validated===true&&study.metrics_descriptive_only===false&&
      plan?.complete===true&&study.holdout_samples>=plan.minimum_settled.samples&&study.holdout_games>=plan.minimum_settled.games&&
      study.holdout_days>=plan.minimum_settled.days&&time(study.trained_at)<=time(plan.frozen_at)&&scored&&improved&&
      metrics.blend.log_loss<metrics.model.log_loss&&metrics.blend.log_loss<metrics.market.log_loss&&
      finite(metrics.blend.calibration_gap)&&Math.abs(metrics.blend.calibration_gap)<=.05;
    // The report's win probability alone cannot supply a push probability.
    // Require the exact current matched book evidence before complementing or blending states.
    const reference=q.market_reference, books=reference?.books;
    let marketPush=null;
    if(reference?.status==="matched"&&reference.exact_line===true&&probability(reference.probability)&&
      Math.abs(reference.probability-view.market_probability)<1e-9&&Array.isArray(books)&&books.length&&
      Array.isArray(row.reference_books)&&books.every(book=>clean(book.bookmaker))&&
      same(books.map(book=>book.bookmaker.trim().toLowerCase()).sort(),row.reference_books.map(book=>clean(book).toLowerCase()).sort())&&
      Math.min(...books.map(book=>time(book.observed_at)))===time(row.reference_observed_at)&&
      books.every(book=>probability(book.push_probability)&&probability(book.probability)&&book.push_probability+book.probability<=1+1e-9&&
        time(book.observed_at)<=time(book.captured_at)&&time(book.captured_at)<=now&&now-time(book.observed_at)<ageLimit(q.sport)&&
        Math.abs(time(book.observed_at)-time(q.observed))<=15*60000)){
      const values=books.map(book=>book.push_probability).sort((a,b)=>a-b),mid=Math.floor(values.length/2);
      marketPush=values.length%2?values[mid]:(values[mid-1]+values[mid])/2;
    }
    const weight=study?.blend_weight, blendPush=probability(weight)&&probability(marketPush)?weight*leg.push+(1-weight)*marketPush:null;
    const formula=probability(view.blend_probability)&&probability(weight)&&
      Math.abs(view.blend_probability-(weight*expected+(1-weight)*view.market_probability))<1e-9;
    const chosen=(p,push)=>leg.opposite?(probability(push)&&p+push<=1+1e-9?Math.max(0,1-p-push):null):p;
    const market={status:"matched",model_probability:leg.probability,market_probability:chosen(view.market_probability,marketPush),
      blend_probability:probability(view.blend_probability)?chosen(view.blend_probability,blendPush):null,
      reference_books:view.reference_books,reference_observed_at:view.reference_observed_at,
      blend_validated:validated,used_for_probability:false,
      reason:validated?"The prospective blend passed its frozen-sample study; production promotion remains separate.":"Market and blend probabilities are research comparisons, not validated replacements."};
    if(!validated||!formula||!probability(blendPush)||view.blend_probability+blendPush>1+1e-9||!probability(market.blend_probability))
      return {...leg,market:{...market,reason:validated?"The blend study passed, but an exact blend weight and explicit market push evidence are required before using it.":market.reason}};
    return {...leg,probability:market.blend_probability,push:blendPush,kind:"validated_blend",certified:false,research_only:true,
      label:"Validated research blend "+sideName(leg.side),market:{...market,used_for_probability:true},
      reason:"Validated prospective blend used with explicit model/market push masses. Research use; no automatic production promotion."};
  }
  function findOffer(report, legs, format, now) {
    if (!object(report) || report.schema !== "DAMES_SLIP_VALUE_V1" || !finite(time(report.generated)) ||
        time(report.generated)>now || now-time(report.generated)>=90*60000 || !Array.isArray(report.comparisons)) return null;
    const offers = [];
    for (const row of report.comparisons) {
      const quote = row?.payout_quote;
      if (row?.format !== format || row.payout_verified !== true || !Array.isArray(row.legs) || row.legs.length !== legs.length ||
          !object(quote) || quote.verified !== true || quote.offered !== true || quote.format !== format ||
          !clean(quote.id) || !clean(quote.source) || !finite(time(quote.observed_at)) || time(quote.observed_at)>now ||
          now-time(quote.observed_at)>=30*60000 || !Array.isArray(quote.payout_vector) || quote.payout_vector.length!==legs.length+1 ||
          !quote.payout_vector.every(x=>finite(x)&&x>=0&&x<=1000000) || !Array.isArray(quote.leg_ids) ||
          quote.leg_ids.length!==legs.length || new Set(quote.leg_ids).size!==legs.length) continue;
      const bound = new Map(); let valid = true;
      for (const backend of row.legs) {
        const candidates = legs.filter(leg => {
          const c=leg.contract, q=leg.q;
          return q && backend.sport===c.league && id(backend.game)===c.game && time(backend.start)===time(c.start) &&
            id(backend.pid ?? backend.player_id)===c.playerId && backend.team===c.team && backend.stat===q.stat &&
            backend.line===c.line && backend.side===leg.side && time(backend.capture)===time(q.capture) &&
            time(backend.observed)===time(q.observed) && clean(backend.quote_id)===clean(q.quote_id);
        });
        if (!clean(backend.leg_id) || candidates.length!==1 || bound.has(backend.leg_id)) { valid=false; break; }
        bound.set(backend.leg_id,candidates[0]);
      }
      const ordered=quote.leg_ids.map(key=>bound.get(key));
      if (!valid || ordered.some(x=>!x) || new Set(ordered).size!==legs.length ||
          ordered.some(leg=>time(leg.capture)>time(quote.observed_at) || time(quote.observed_at)>=time(leg.contract.start))) continue;
      offers.push({quote, ordered, row});
    }
    offers.sort((a,b)=>time(b.quote.observed_at)-time(a.quote.observed_at));
    if (offers.length>1 && time(offers[0].quote.observed_at)===time(offers[1].quote.observed_at) &&
        !same(offers[0].quote.payout_vector,offers[1].quote.payout_vector)) return null;
    return offers[0] || null;
  }
  function createStore(options = {}) {
    const now = options.now || (()=>Date.now()), boards = new Map();
    const math = () => options.math || root.DamesSlipValue;
    const resolver = (r,s) => options.resolve ? options.resolve(r,s) : root.DS5Learning?.resolve(r,s);
    const qualify = (q,t) => options.qualified ? options.qualified(q,t) : root.DS5Learning?.qualified(q,t);
    const calibration = q => options.calibrationVerified ? options.calibrationVerified(q) : root.DS5Learning?.calibrationVerified?.(q);
    let storage, storageMessage="", saved=null;
    try { storage = Object.hasOwn(options,"storage") ? options.storage : root.localStorage; if(storage) saved=JSON.parse(storage.getItem(STORAGE_KEY)||"null"); }
    catch { storageMessage="Browser storage is unavailable; this draft stays in this tab."; }
    const restored=restore(saved); let draft=restored.draft;
    if(restored.invalid) storageMessage="The previous draft could not be restored.";
    else if(restored.skipped) storageMessage=restored.skipped+" invalid or duplicate saved pick(s) were skipped.";
    function persist() {
      try { if(storage) storage.setItem(STORAGE_KEY,JSON.stringify(draft)); else storageMessage="Browser storage is unavailable; this draft stays in this tab."; }
      catch { storageMessage="Browser storage is unavailable; this draft stays in this tab."; }
    }
    function changed(reason) { persist(); options.onChange?.({count:draft.legs.length,reason}); return {ok:true,reason,count:draft.legs.length}; }
    function add(record,league) {
      const c=identity(record,league), row=safeRecord(record);
      if(!c||!row) return {ok:false,reason:"A real line, fixture and stable player identity are required.",count:draft.legs.length};
      const old=draft.legs.find(leg=>sameFamily(identity(leg.record,leg.league),c));
      if(old) return {ok:false,reason:sameContract(identity(old.record,old.league),c)?
        "Already in your slip. Change More/Less or remove it in Slip.":
        "This player and stat already have a saved line. Remove that pick before adding a different line.",key:old.key,count:draft.legs.length};
      if(draft.legs.length>=MAX_PICKS) return {ok:false,reason:"Your slip has six picks. Remove one before adding another.",count:draft.legs.length};
      if(now()>=time(c.start)||["live","final"].includes(row.game.state)) return {ok:false,reason:"This game has started. Choose an upcoming prop.",count:draft.legs.length};
      draft.legs.push({key:c.key,league,side:initialSide(row),record:row,selectedAt:new Date(now()).toISOString()});
      return {...changed("Added "+c.player+" "+c.label+"."),key:c.key};
    }
    function contains(record,league) { const c=identity(record,league); return !!c&&draft.legs.some(leg=>sameContract(identity(leg.record,leg.league),c)); }
    function remove(value,league) {
      const c=object(value)?identity(value,league):null, before=draft.legs.length;
      draft.legs=draft.legs.filter(leg=>c?!sameContract(identity(leg.record,leg.league),c):leg.key!==value);
      return before===draft.legs.length?{ok:false,reason:"Pick not found.",count:before}:changed("Pick removed.");
    }
    function setSide(key,side) { const leg=draft.legs.find(x=>x.key===key); if(!leg||![1,-1].includes(side))return {ok:false,reason:"Choose More or Less.",count:draft.legs.length}; leg.side=side; return changed("Changed to "+sideName(side)+"."); }
    function setFormat(format) { if(!TYPES.has(format))return {ok:false,reason:"Choose Power or Flex."}; draft.format=format; return changed("Format updated."); }
    function setStake(value) { if(value!==null&&(!finite(value)||value<0||value>1000000))return {ok:false,reason:"Enter a hypothetical amount from 0 to 1,000,000."}; draft.stake=value; return changed("Hypothetical amount updated."); }
    function updateBoard(records,league,meta={}) {
      if(!SPORTS.has(league)||!Array.isArray(records))return false;
      const rows=records.map(record=>({record:safeRecord(record),contract:identity(record,league)})).filter(x=>x.record&&x.contract);
      const scope=clean(meta.scopeId)||clean(meta.day)||"all";
      boards.set(league+"|"+scope,{league,day:clean(meta.day)||null,rows,authoritative:meta.authoritative===true,
        generated:time(meta.generatedAt),received:now()});
      options.onRefresh?.();return true;
    }
    function currentRecord(leg) {
      const c=identity(leg.record,leg.league), relevant=[...boards.values()].filter(b=>b.league===leg.league&&(!b.day||b.day===dayAt(time(c.start))));
      relevant.sort((a,b)=>b.received-a.received);
      const board=relevant[0];
      if(!board||!board.authoritative||!finite(board.generated)||board.generated>now()||now()-board.generated>=ageLimit(leg.league))
        return {record:null,reason:"Refresh the "+leg.league+" board to verify this saved line."};
      const family=board.rows.filter(x=>sameFamily(c,x.contract));
      const exact=family.filter(x=>sameContract(c,x.contract));
      if(!exact.length) return {record:null,reason:family.length?"The line or game time changed. Your saved line has not been updated.":"This saved line is no longer verified on the current board."};
      exact.sort((a,b)=>time(b.record.seen)-time(a.record.seen)||time(b.record.capturedAt)-time(a.record.capturedAt));
      return {record:exact[0].record,reason:null};
    }
    function analyze() {
      const at=now(), m=math();let marketReport=null;
      try{marketReport=options.marketReport?options.marketReport():root.DamesMarketIntelligence?.snapshot?.();}catch{}
      const marketApi=options.marketApi||root.DamesMarketIntelligence;
      const legs=draft.legs.map(leg=>{
        const contract=identity(leg.record,leg.league), base={key:leg.key,side:leg.side,contract,probability:null,push:null,ok:false};
        if(at>=time(contract.start)||["live","final"].includes(leg.record.game.state)) return {...base,reason:"Game has started; this saved pick is for review."};
        const found=currentRecord(leg), current=found.record;
        if(!current)return {...base,reason:found.reason};
        if(["live","final"].includes(current.game.state)||finite(time(current.providerStart))&&at>=time(current.providerStart))return {...base,reason:"Game has started; this saved pick is for review."};
        if(current.sourceCurrent===false||current.sourceAvailability==="saved_only")return {...base,reason:"This offer is no longer current; the saved line is retained for review."};
        if(current.paused)return {...base,reason:String(current.paused)+" · estimate paused."};
        const seen=time(current.seen), captured=time(current.capturedAt);
        if(!(seen<=captured&&captured<=at&&at-seen<ageLimit(leg.league)))return {...base,reason:"This source line is stale or its capture time is unavailable."};
        let q,hold=null;
        try { q=resolver(current,leg.league); hold=options.availability?.(current,leg.league,q,at); }
        catch { return {...base,reason:"The current model or availability evidence is unavailable."}; }
        if(hold)return {...base,reason:String(hold)};
        const evidence={...base,...modelProbability(leg,current,q,at,qualify,calibration)};
        return marketEvidence(evidence,marketReport,marketApi,at);
      });
      const n=legs.length, format=n+"_"+draft.format, preset=m?.basePayouts?.(n,draft.format)||null;
      const result={count:n,format,stake:draft.stake,legs,qualified:false,research_only:true,payout_verified:false,
        payout_vector:preset,expected_return:null,expected_net:null,profit_probability:null,all_hit_probability:null,
        any_return_probability:null,comparisons:[],status:"empty",title:"Build your slip",reason:"Add up to six real props from Today.",
        storage_message:storageMessage,payout_label:"Published base example · unverified",assumptions:[]};
      if(!n)return result;
      if(n<2)return {...result,status:"incomplete",title:"Add another pick",reason:"Two to six picks are needed for Power or Flex. Your saved line stays unchanged."};
      const missing=legs.filter(x=>!x.ok);
      if(missing.length)return {...result,status:"review",title:"Needs review",reason:missing.length+" pick(s) need current evidence. "+missing[0].reason};
      const games=new Set(), fixtures=new Set(), players=new Set(); let dependence=false;
      for(const leg of legs) {
        const game=JSON.stringify([leg.contract.league,leg.contract.game,leg.contract.start]);
        const fixture=JSON.stringify([leg.contract.league,leg.fixture,leg.contract.start]);
        const player=JSON.stringify([leg.contract.league,leg.contract.playerId]);
        if(games.has(game)||fixtures.has(fixture)||players.has(player))dependence=true;
        games.add(game);fixtures.add(fixture);players.add(player);
      }
      if(dependence)return {...result,status:"dependence",title:"Shared game or player",reason:"These picks may move together. A joint model is needed before estimating slip probability or value."};
      if(new Set(legs.map(x=>x.contract.league+"|"+x.contract.team)).size<2||legs.some(x=>!x.contract.team))
        return {...result,status:"review",title:"Team eligibility needs review",reason:"A valid lineup needs players from at least two verified teams."};
      let report=null;try{report=options.slipReport?options.slipReport():root.DamesSlipValue?.snapshot?.();}catch{}
      const offer=findOffer(report,legs,format,at), vector=offer?offer.quote.payout_vector.slice():preset;
      const evaluated=evaluateStates(offer?offer.ordered:legs,format,vector,m,offer?.quote.reverted_payouts);
      result.payout_vector=vector;result.payout_verified=!!offer;
      result.payout_label=offer?"Verified offered payout · "+offer.quote.source:result.payout_label;
      result.offer=offer?{id:offer.quote.id,source:offer.quote.source,observed_at:offer.quote.observed_at}:null;
      result.assumptions=["Different games are treated as independent; that assumption is not a joint model.",
        "Winning chances are unconditional; explicit push mass is retained.",
        "DNP and reboot probabilities are not modeled. This draft does not place an entry."];
      result.all_hit_probability=evaluated.all_hit_probability??null;
      for(const type of ["power","flex"]) {
        const p=m?.basePayouts?.(n,type), comparison=evaluateStates(legs,n+"_"+type,p,m);
        result.comparisons.push({format:n+"_"+type,payout_verified:false,expected_return:comparison.ok?comparison.expected_return:null,
          profit_probability:comparison.ok?comparison.profit_probability:null,all_hit_payout:p?.[n]??null});
      }
      if(!evaluated.ok)return {...result,status:"settlement",title:"Payout estimate unavailable",reason:evaluated.error};
      Object.assign(result,{expected_return:evaluated.expected_return,expected_net:finite(draft.stake)?(draft.stake===0?0:draft.stake*evaluated.expected_return):null,
        profit_probability:evaluated.profit_probability,any_return_probability:evaluated.any_return_probability,
        partial_return_probability:evaluated.partial_return_probability,full_loss_probability:evaluated.full_loss_probability});
      const stress=evaluateStates(offer?offer.ordered.map(x=>({...x,probability:Math.max(0,x.probability-.02)})):legs.map(x=>({...x,probability:Math.max(0,x.probability-.02)})),format,vector,m,offer?.quote.reverted_payouts);
      let backendGate=false;
      if(offer&&m?.recommendation){
        try{const league=legs[0].contract.league;backendGate=m.recommendation({...report,recommendation:{...report.recommendation,[league]:offer.row}},league,at)===offer.row;}
        catch{/* A malformed or unverified backend comparison never qualifies. */}
      }
      const identicalForecasts=offer&&offer.row.legs.every(backend=>{
        const leg=offer.ordered[offer.quote.leg_ids.indexOf(backend.leg_id)];
        return leg&&backend.probability_kind==="calibrated"&&Math.abs(backend.p-leg.probability)<1e-9&&backend.push_probability===leg.push;
      });
      result.qualified=!!offer&&backendGate&&identicalForecasts&&legs.every(x=>x.certified&&!x.research_only)&&evaluated.expected_return>0&&stress.ok&&stress.expected_return>0;
      result.research_only=!result.qualified;result.status=result.qualified?"qualified":"research";
      result.title=result.qualified?"Verified payout · positive estimate":evaluated.expected_return>1e-10?"Positive model scenario":evaluated.expected_return< -1e-10?"Negative model scenario":"Break-even model scenario";
      result.reason=offer?(result.qualified?"Exact calibrated choices and the bound offer pass the current checks. This is still a hypothetical draft.":"The offered payout is verified; the probabilities or sensitivity check remain research."):
        "Calculated from your chosen sides using a base payout example. The actual offered payout has not been verified.";
      result.stress_return=stress.ok?stress.expected_return:null;
      return result;
    }
    return {add,contains,count:()=>draft.legs.length,remove,setSide,setFormat,setStake,updateBoard,analyze,
      snapshot:()=>copy(draft),clear:()=>{draft.legs=[];return changed("Draft cleared.");},
      storageMessage:()=>storageMessage,refresh:()=>options.onRefresh?.(),
      acceptStored:value=>{const restored=restore(value);draft=restored.draft;options.onChange?.({count:draft.legs.length,reason:"Draft updated in another tab."});}};
  }
  const api={SCHEMA,STORAGE_KEY,MAX_PICKS,identity,sameFamily,sameContract,restore,modelProbability,marketEvidence,evaluateStates,findOffer,createStore};
  if(typeof module==="object"&&module.exports)module.exports=api;
  if(!root.document)return;
  const doc=root.document;
  let render=()=>{};
  const store=createStore({onChange:detail=>{doc.dispatchEvent(new CustomEvent("dames:slip-changed",{detail}));render();},onRefresh:()=>render(),
    availability:(record,league,q,now)=>{
      if(league!=="NBA")return null;
      const source=root.DS5OfficialAvailability;
      if(source?.out?.(record,record.game,now)===true||["OUT","DOUBTFUL","INACTIVE"].includes(source?.listed?.(record,record.game,now)))return "Availability hold: this player is out or doubtful.";
      if(source?.fresh?.(now)!==true)return "A current NBA availability report is required.";
      return null;
    }});
  root.DamesSlipBuilder={...api,...store};
  const make=(tag,cls,text)=>{const el=doc.createElement(tag);if(cls)el.className=cls;if(text!==undefined)el.textContent=text;return el;};
  const pct=value=>finite(value)?(value*100).toFixed(1)+"%":"—";
  const money=value=>finite(value)?(value>0?"+":value<0?"−":"")+"$"+Math.abs(value).toFixed(2):"—";
  const roi=value=>finite(value)?(value>0?"+":"")+(value*100).toFixed(1)+"%":"—";
  const stamp=value=>finite(time(value))?new Intl.DateTimeFormat("en-US",{timeZone:"America/New_York",month:"short",day:"numeric",hour:"numeric",minute:"2-digit"}).format(time(value))+" ET":"Time unavailable";
  let host=null,frame=null,list,summary,details,controls,format,stake,note,countLabel,signature="";
  function mount() {
    host=doc.querySelector("#slip-builder-mount")||doc.querySelector("#app-slip");
    if(!host)return false;
    if(frame?.isConnected)return true;
    frame=make("section","slip-builder");frame.setAttribute("aria-label","Your hypothetical slip");
    const head=make("div","slip-builder-heading");countLabel=make("strong");head.append(countLabel,make("span","slip-builder-badge","HYPOTHETICAL"));
    list=make("ol","slip-builder-legs");list.setAttribute("aria-label","Selected props");
    controls=make("div","slip-builder-controls");format=make("select");format.setAttribute("aria-label","Slip format");
    for(const [value,label]of[["power","Power"],["flex","Flex"]]){const option=make("option","",label);option.value=value;format.append(option);}
    stake=make("input");Object.assign(stake,{type:"number",min:"0",max:"1000000",step:"0.01",inputMode:"decimal"});stake.setAttribute("aria-label","Hypothetical stake");
    for(const [label,input]of[["Slip format",format],["Hypothetical amount ($)",stake]]){const wrap=make("label","",label);wrap.append(input);controls.append(wrap);}
    format.addEventListener("change",()=>store.setFormat(format.value));
    stake.addEventListener("input",()=>{const text=stake.value.trim(),value=text&&/^(?:\d+(?:\.\d*)?|\.\d+)$/.test(text)?Number(text):null;if(store.setStake(value).ok===false)store.setStake(null);});
    summary=make("div","slip-builder-summary");summary.setAttribute("aria-live","polite");
    note=make("p","slip-builder-storage");details=make("details","slip-builder-details");details.append(make("summary","","Payouts, sources & assumptions"));
    frame.append(head,list,controls,summary,details,note);host.prepend(frame);signature="";return true;
  }
  render=()=>{
    if(!mount())return;
    const state=store.snapshot(), analysis=store.analyze();
    const key=JSON.stringify([state,analysis]);if(key===signature)return;signature=key;
    const focused=doc.activeElement, focusKey=focused?.closest?.("[data-slip-leg]")?.dataset.slipLeg, focusAction=focused?.dataset.slipAction, focusSide=focused?.dataset.side;
    countLabel.textContent=state.legs.length+" of 6 picks";
    if(doc.activeElement!==format)format.value=state.format;
    if(doc.activeElement!==stake)stake.value=state.stake===null?"":String(state.stake);
    list.replaceChildren();
    if(!state.legs.length)list.append(make("li","slip-builder-empty","Use the + beside any prop on Today. Your draft stays here when you change sports or refresh."));
    for(const leg of analysis.legs){
      const c=leg.contract,row=make("li","slip-builder-leg");row.dataset.slipLeg=leg.key;
      const identityLine=make("div","slip-builder-identity");identityLine.append(make("strong","",c.player),make("span","",c.league+" · "+c.team+" · "+stamp(c.start)));
      const remove=make("button","slip-builder-remove","Remove");remove.type="button";remove.dataset.slipAction="remove";remove.setAttribute("aria-label","Remove "+c.player+" "+c.label);remove.addEventListener("click",()=>store.remove(leg.key));
      const heading=make("div","slip-builder-leg-head");heading.append(identityLine,remove);
      const pick=make("div","slip-builder-choice"),label=make("strong","slip-builder-line",c.label+" "+c.line),sides=make("div","slip-builder-sides");sides.setAttribute("role","group");sides.setAttribute("aria-label",c.player+" "+c.label+" direction");
      for(const side of[1,-1]){const button=make("button","",sideName(side));button.type="button";button.dataset.slipAction="side";button.dataset.side=String(side);button.setAttribute("aria-pressed",String(leg.side===side));button.setAttribute("aria-label",sideName(side)+" for "+c.player+" "+c.label);button.addEventListener("click",()=>store.setSide(leg.key,side));sides.append(button);}
      pick.append(label,sides);
      const chance=make("p","slip-builder-chance",leg.ok?sideName(leg.side)+" chance "+pct(leg.probability)+" · "+(leg.kind==="validated_blend"?"Validated research blend":leg.kind==="calibrated"?"Calibrated estimate":"Raw model · research"):"Estimate unavailable · "+leg.reason);
      row.append(heading,pick,chance);list.append(row);
    }
    summary.replaceChildren(make("strong","slip-builder-verdict",analysis.title),make("p","slip-builder-reason",analysis.reason));
    const grid=make("dl","slip-builder-metrics");
    for(const [label,value]of[["All picks hit",pct(analysis.all_hit_probability)],["Chance of profit",pct(analysis.profit_probability)],["Expected net",money(analysis.expected_net)]]){const cell=make("div");cell.append(make("dt","",label),make("dd","",value));grid.append(cell);}summary.append(grid,make("p","slip-builder-payout-label",analysis.payout_label));
    const content=make("div","slip-builder-detail-content");
    if(analysis.payout_vector){
      const table=make("table"),caption=make("caption","",(analysis.payout_verified?"Offered":"Example")+" returns for "+state.legs.length+"-pick "+(state.format==="flex"?"Flex":"Power"));table.append(caption);
      const body=make("tbody");for(let hits=state.legs.length;hits>=0;hits--){const tr=make("tr");tr.append(make("th","",hits+" correct"),make("td","",analysis.payout_vector[hits]+"×"));body.append(tr);}table.append(body);content.append(table,make("p","","Multipliers include the entry: 0.4× loses 60%; 1× breaks even."));
    }
    if(analysis.comparisons.length){const compare=make("ul","slip-builder-format-comparison");for(const item of analysis.comparisons)compare.append(make("li","",(item.format.endsWith("flex")?"Flex":"Power")+" base example · "+roi(item.expected_return)+" expected return · "+pct(item.profit_probability)+" chance of profit"));content.append(compare);}
    if(finite(analysis.expected_return))content.append(make("p","","Expected return "+roi(analysis.expected_return)+" · Any return "+pct(analysis.any_return_probability)+" · Full loss "+pct(analysis.full_loss_probability)+"."));
    if(finite(analysis.stress_return))content.append(make("p","","If every win chance is 2 points lower: "+roi(analysis.stress_return)+" expected return. This is a sensitivity scenario, not a confidence interval."));
    for(const leg of analysis.legs){const saved=state.legs.find(x=>x.key===leg.key);content.append(make("p","",leg.contract.player+" · saved "+sideName(leg.side)+" "+leg.contract.line+" "+leg.contract.label+" · source captured "+stamp(saved.record.capturedAt)+(leg.ok?" · model "+leg.model+" · push chance "+pct(leg.push)+". "+leg.reason:". "+leg.reason)));
      if(leg.market)content.append(make("p","slip-builder-market",sideName(leg.side)+" evidence · model "+pct(leg.market.model_probability)+" · market "+pct(leg.market.market_probability)+" · "+(leg.market.blend_validated?"validated research blend ":"research blend ")+pct(leg.market.blend_probability)+". "+leg.market.reason));}
    for(const assumption of analysis.assumptions)content.append(make("p","",assumption));
    const previous=details.querySelector(".slip-builder-detail-content");if(previous)previous.replaceWith(content);else details.append(content);
    note.textContent=analysis.storage_message;note.hidden=!analysis.storage_message;
    if(focusKey){const row=[...list.querySelectorAll("[data-slip-leg]")].find(x=>x.dataset.slipLeg===focusKey);const button=[...(row?.querySelectorAll("button")||[])].find(x=>x.dataset.slipAction===focusAction&&(focusAction!=="side"||x.dataset.side===focusSide));button?.focus();}
  };
  function install(){
    render();root.DamesToday?.refresh();
    doc.dispatchEvent(new CustomEvent("dames:slip-changed",{detail:{count:store.count(),reason:"Saved draft restored."}}));
    for(const event of["ds5:view-changed","ds5:data-updated","ds5:market-cache-updated","ds5:availability-updated","ds5:roster-context-updated","dames:reports-updated"])
      doc.addEventListener(event,()=>queueMicrotask(render));
    doc.addEventListener("visibilitychange",()=>{if(!doc.hidden)render();});
    root.addEventListener?.("storage",event=>{if(event.key===STORAGE_KEY){try{store.acceptStored(JSON.parse(event.newValue||"null"));}catch{}}});
    setInterval(()=>{if(!doc.hidden)render();},30000);
  }
  if(doc.readyState==="loading")doc.addEventListener("DOMContentLoaded",install,{once:true});else install();
})(typeof window!=="undefined"?window:globalThis);
