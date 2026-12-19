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
  const tier = record => record?.marketTier == null ? "standard" : clean(record.marketTier).toLowerCase();
  function goblinContract(record, league) {
    const q=record?.rawQuote,side=record?.goblinSide;
    return !!(tier(record)==="goblin"&&[1,-1].includes(side)&&record.sourceVerified===true&&
      record.sourceIdentity==="prizepicks"&&object(q)&&q.tier==="goblin"&&q.status==="eligible"&&
      q.side===sideName(side)&&q.sport===league&&id(q.game_id)===id(record.game?.id)&&
      time(q.start)===time(record.game?.start)&&id(q.player_id)===id(record.playerId)&&
      q.team===record.team&&q.stat===(record.target||record.stat)&&q.line===record.line&&
      clean(q.id)&&q.id===record.goblinCandidateId&&clean(q.provider_projection_id)&&
      q.provider_projection_id===record.providerProjectionId&&clean(q.source)&&q.source===record.source&&
      time(q.observed_at)===time(record.seen)&&time(q.captured_at)===time(record.capturedAt));
  }
  function dayAt(value) {
    const parts = new Intl.DateTimeFormat("en-CA", {timeZone:"America/New_York", year:"numeric", month:"2-digit", day:"2-digit"}).formatToParts(value);
    return ["year", "month", "day"].map(name => parts.find(p => p.type === name)?.value).join("-");
  }
  function identity(record, league) {
    if (!SPORTS.has(league) || !object(record) || !object(record.game) || !id(record.game.id) ||
        !finite(time(record.game.start)) || !clean(record.player) || !clean(record.stat) ||
        !finite(record.line) || record.line < 0 || record.line > 1000000 || record.kind === "forecast" ||
        !["standard","goblin"].includes(tier(record)) || tier(record)==="goblin"&&!goblinContract(record,league) ||
        tier(record)!=="goblin"&&(record.rawQuote?.tier==="goblin"||record.slipSelection?.source==="goblin_candidate"||record.goblinSide!=null)) return null;
    const canonical = id(record.playerId), provider = id(record.providerPlayerId), namespace = clean(record.sourceIdentity);
    if (!canonical && !(provider && namespace)) return null;
    const aliases = [];
    if (canonical) aliases.push("canonical:" + canonical);
    if (provider && namespace) aliases.push("provider:" + namespace.toLowerCase() + ":" + provider);
    const result = {league, game:id(record.game.id), start:new Date(time(record.game.start)).toISOString(),
      player:clean(record.player), playerId:canonical || null, providerPlayerId:provider || null,
      sourceIdentity:namespace || null, aliases, team:clean(record.team), stat:clean(record.target) || clean(record.stat),
      label:clean(record.market) || clean(record.stat), line:record.line,
      tier:tier(record),goblinSide:tier(record)==="goblin"?record.goblinSide:null};
    const key=[league, result.game, result.start, aliases[0], result.team, result.stat, result.line];
    if(result.tier==="goblin")key.push("goblin",result.goblinSide);
    result.key = JSON.stringify(key);
    return result;
  }
  function sameFamily(a, b) {
    return a.league === b.league && a.game === b.game && a.stat === b.stat && a.aliases.some(key => b.aliases.includes(key));
  }
  function sameContract(a, b) {
    return sameFamily(a, b) && a.start === b.start && a.team === b.team && a.line === b.line &&
      (a.tier||"standard")===(b.tier||"standard")&&(a.goblinSide??null)===(b.goblinSide??null);
  }
  function currentLineObservation(record, league, context, cards, now) {
    const raw=record?.rawQuote,c=identity(record,league),stat={player_points:"PTS",player_rebounds:"REB",player_assists:"AST",player_points_rebounds_assists:"PRA"};
    if(league!=="NBA"||!c||record.sourceVerified!==true||raw?.source!=="prizepicks_partner"||
        id(raw.canonical_game_id)!==c.game||time(raw.event_start)!==time(c.start)||raw.line!==c.line||
        stat[raw.market_key]!==c.stat||raw.provider_team!==c.team||time(raw.observed_at)!==time(record.seen)||
        time(raw.captured_at)!==time(record.capturedAt)||record.sourceIdentity!=="prizepicks"||
        id(record.providerPlayerId)!==id(raw.provider_player_id))return null;
    let verified=null;try{verified=cards?.nbaIdentity?.(raw,now);}catch{}
    if(c.playerId&&(!verified||verified.playerId!==c.playerId||verified.team!==c.team))return null;
    if(raw.player!==record.player&&verified?.forecastPlayer!==record.player)return null;
    try{return cards?.lineObservation?.(raw,context,now)||null;}catch{return null;}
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
    if(tier(record)==="goblin")return record.goblinSide;
    if (object(record.slipSelection)) return [1,-1].includes(record.slipSelection.side)?record.slipSelection.side:1;
    if (record.researchOnly === true) return finite(record.projection)&&record.projection<record.line-.25?-1:1;
    const value = record.signal?.side ?? record.learning?.side;
    return value === -1 || /^(?:less|under)$/i.test(String(value)) ? -1 : 1;
  }
  function restore(value) {
    const result = {schema:SCHEMA, format:"power", stake:10, legs:[]}; let skipped = 0;
    if (!object(value) || value.schema !== SCHEMA || !Array.isArray(value.legs)) return {draft:result, skipped:0, invalid:!!value};
    if (TYPES.has(value.format)) result.format = value.format;
    result.stake = value.stake === null ? null : finite(value.stake) && value.stake >= 0 && value.stake <= 1000000 ? value.stake : 10;
    for (const leg of value.legs) {
      const record = object(leg) && safeRecord(leg.record), contract = record && identity(record, leg.league);
      if (!contract || ![1,-1].includes(leg.side) || contract.tier==="goblin"&&leg.side!==contract.goblinSide || result.legs.length === MAX_PICKS ||
          result.legs.some(other => sameFamily(identity(other.record, other.league), contract))) { skipped++; continue; }
      result.legs.push({key:contract.key, league:leg.league, side:leg.side, record,
        selectedAt:finite(time(leg.selectedAt)) ? new Date(time(leg.selectedAt)).toISOString() : null});
    }
    return {draft:result, skipped, invalid:false};
  }
  function modelProbability(leg, current, q, now, qualified, calibrationVerified, effectiveProbability) {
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
    const calibrated = calibrationProof && (q.models[q.chosen]-q.line)*q.side>0 &&
      probability(q.calibrated) && q.calibrated + q.push_probability <= 1 + 1e-9;
    let effective=null;try{effective=effectiveProbability?.(q,now);}catch{}
    const selected=calibrated&&certified&&effective?.kind==="method_selected"&&effective.qualified===true&&
      effective.method_decision?.promoted===true&&probability(effective.probability)&&effective.probability>=.56&&
      probability(effective.push)&&effective.probability+effective.push<=1+1e-9&&
      effective.method_decision.selected_probability===effective.probability&&effective.method_decision.selected_push_probability===effective.push;
    const original = selected?effective.probability:calibrated ? q.calibrated : q.p, opposite = leg.side !== q.probability_side,
      push=selected?effective.push:q.push_probability;
    const p = opposite ? Math.max(0, 1 - original - push) : original;
    return {ok:true, probability:p, push, opposite, kind:selected?"method_selected":calibrated ? "calibrated" : "raw",
      method_decision:selected?effective.method_decision:null,
      certified:certified && calibrated && !opposite, research_only:!certified || !calibrated || opposite || q.research_only === true,
      label:(selected?effective.label:calibrated ? "Calibrated" : "Raw model") + " " + sideName(leg.side),
      reason:opposite ? "Opposite-side chance = 1 − original win chance − explicit push chance." :
        selected?"The method passed its fixed future-game comparison for this exact calibrated cohort.":
         calibrated ? "Exact selected-side calibrated estimate." : "Research estimate; calibration has not cleared the current gate.",
      model:q.chosen, fixture:q.fixture || q.game, stat:q.stat, observed:q.observed, capture:q.capture,
      source:q.source || "Published model", model_revision:q.revision || null, q};
  }
  function selectedForecast(record) {
    if (Object.hasOwn(record,"slipSelection")) return record.slipSelection;
    // Existing browser drafts also retain the original quote attachment. Do
    // not silently migrate those forecasts to today's newly loaded learner.
    if (record.researchOnly === true || object(record.learning)) {
      const x=record.rawQuote?.model_attachment;
      return {schema:"DAMES_SELECTED_FORECAST_V1",source:record.researchOnly===true?"frozen_comparison":"published_display",
        side:finite(record.projection)&&Math.abs(record.projection-record.line)>.25?Math.sign(record.projection-record.line):null,
        projection:finite(record.projection)?record.projection:null,estimate:probability(record.estimate)?record.estimate:null,
        conditional_on_playing:record.researchOnly===true?true:null,forecast_captured_at:record.forecastCapturedAt||null,
        model_reference:x?.model_reference||null,probability_reference:x?.error_reference_id||null};
    }
    return null;
  }
  function goblinEvidence(leg,current,now) {
    const c=identity(leg.record,leg.league),saved=leg.record.rawQuote,q=current.rawQuote;
    const paused=reason=>({ok:false,probability:null,push:null,certified:false,research_only:true,
      kind:"goblin",reason});
    if(!c||!goblinContract(current,leg.league)||leg.side!==c.goblinSide||
        !sameContract(c,identity(current,leg.league))||saved.id!==q.id||
        saved.provider_projection_id!==q.provider_projection_id)
      return paused("The saved Goblin side no longer matches a current quoted offer.");
    if(!(time(q.observed_at)<=now&&now-time(q.observed_at)<30*60000))
      return paused("This Goblin offer has expired; refresh its actual source.");
    if(current.sourceCurrent!==true||current.sourceAvailability!=="observed")
      return paused("This offer is no longer current; the saved line is retained for review.");
    const selection=selectedForecast(leg.record),p=saved.probability;
    const bound=selection?.schema==="DAMES_SELECTED_FORECAST_V1"&&selection.source==="goblin_candidate"&&
      selection.side===leg.side&&selection.projection===saved.projection&&
      selection.model_reference===saved.model_reference&&same(saved.probability,q.probability)&&
      saved.projection===q.projection&&saved.model_reference===q.model_reference;
    if(!bound)return paused("The selected Goblin forecast changed. Choose the current offer again.");
    const exact=object(p)&&probability(p.value)&&p.calibrated===false&&p.line===c.line&&
      p.side===sideName(leg.side)&&clean(p.method)&&clean(p.model_reference)&&
      p.model_reference===saved.model_reference&&selection.estimate===p.value;
    return {...paused("Goblin probabilities are unvalidated research estimates. The exact adjusted entry payout is required before estimating value."),
      line_current_verified:true,line_observed_at:q.observed_at,
      display:{source:"goblin_candidate",side:leg.side,projection:finite(saved.projection)?saved.projection:null,
        probability:exact?p.value:null,conditional_on_playing:p?.conditional_on_playing===true,
        forecast_captured_at:selection.forecast_captured_at||null,model_reference:saved.model_reference||null,
        probability_reference:p?.reference||null,verified:exact}};
  }
  function currentAvailability(record,league,source,now) {
    if(league!=="NBA")return null;
    if(source?.out?.(record,record.game,now)===true||["OUT","DOUBTFUL","INACTIVE"].includes(source?.listed?.(record,record.game,now)))
      return "Availability hold: this player is out or doubtful.";
    if(source?.fresh?.(now)!==true)return "A current NBA availability report is required.";
    if(tier(record)==="goblin"&&source?.permits?.(record.playerId,record.team,record.game.start,now)!==true)
      return "Availability hold: this player's current status or team coverage needs review.";
    return null;
  }
  function learningIdentity(q) {
    if(!object(q))return null;
    return [q.sport,id(q.game),time(q.start),id(q.pid),q.team,q.stat,q.line,q.chosen,q.models?.[q.chosen],q.side,
      q.p,q.push_probability,q.calibrated,q.cohort,q.revision,q.source_model,q.probability_revision,
      q.probability_side,q.probability_line,q.probability_model,q.probability_cohort,
      time(q.observed),time(q.capture),time(q.saved),q.source,q.quote_id,q.period,q.bookmaker,q.is_standard];
  }
  function selectedProbability(leg, current, evidence, modelCards, now, receiptEqual) {
    const selection=selectedForecast(leg.record);
    if(selection===null&&!Object.hasOwn(leg.record,"slipSelection"))return evidence;
    const paused=reason=>({...evidence,ok:false,probability:null,push:null,certified:false,research_only:true,
      reason,current_model:evidence.ok?{probability:evidence.probability,push:evidence.push,kind:evidence.kind,
        model:evidence.model,revision:evidence.model_revision,projection:evidence.q?.models?.[evidence.model],
        published_at:evidence.q?.saved,forecast_capture:evidence.q?.capture,source:evidence.source}:null});
    if(!object(selection)||selection.schema!=="DAMES_SELECTED_FORECAST_V1"||
        !["frozen_comparison","learning","method_selection","published_display"].includes(selection.source)||
        !(selection.side===null||[1,-1].includes(selection.side))||
        !(selection.estimate===null||probability(selection.estimate))||
        !(selection.projection===null||finite(selection.projection)))
      return paused("The selected forecast receipt needs review.");
    const display={source:selection.source,side:leg.side,projection:selection.projection,
      probability:leg.side===selection.side?selection.estimate:null,conditional_on_playing:selection.conditional_on_playing,
      forecast_captured_at:selection.forecast_captured_at,model_reference:selection.model_reference||null,
      probability_reference:selection.probability_reference||null};
    if(selection.source==="frozen_comparison"){
      const raw=leg.record.rawQuote,x=raw?.model_attachment,c=identity(leg.record,leg.league);let view=null;
      try{view=modelCards?.nba?.(raw,now);}catch{}
      const bound=leg.league==="NBA"&&leg.record.sourceVerified===true&&view&&x&&
        id(raw.canonical_game_id)===c.game&&time(raw.event_start)===time(c.start)&&raw.line===c.line&&
        view.playerId===c.playerId&&view.team===c.team&&x.stat===c.stat&&
        time(raw.captured_at)===time(leg.record.capturedAt)&&time(raw.observed_at)===time(leg.record.seen)&&
        time(view.forecastCapturedAt)===time(selection.forecast_captured_at)&&view.projection===selection.projection&&
        x.model_reference===selection.model_reference&&x.error_reference_id===selection.probability_reference&&
        view.estimate===selection.estimate&&!view.paused&&
        (selection.side===null?Math.abs(selection.projection-c.line)<=.25+1e-9:
          selection.side===Math.sign(selection.projection-c.line))&&
        view.probabilityEvidence?.conditional_on_playing===true&&
        ["more","less","push"].every(key=>probability(view.probabilityEvidence[key])&&
          view.probabilityEvidence[key]===x.probability?.[key]);
      if(!bound)return {...paused("The selected frozen forecast is unavailable or no longer matches its receipt."),
        display:{...display,probability:null}};
      // These source probabilities explicitly condition on participation. Keep
      // their exact More/Less/push states for display, never as unconditional EV.
      return {...paused("The selected forecast is conditional on playing; payout probability is unavailable."),
        kind:"frozen_conditional",display:{...display,probability:x.probability[leg.side===1?"more":"less"],
          push:x.probability.push,conditional_on_playing:true,verified:true}};
    }
    if(selection.source==="method_selection"){
      const frozen=leg.record.learning;let sameReceipt=false;
      try{sameReceipt=receiptEqual?.(selection.method_receipt,evidence.method_decision)===true;}catch{}
      if(evidence.ok&&evidence.kind==="method_selected"&&sameReceipt&&same(learningIdentity(frozen),learningIdentity(evidence.q))&&
          selection.conditional_on_playing===false&&selection.side===frozen.side&&
          selection.projection===frozen.models?.[frozen.chosen]&&selection.estimate===selection.method_receipt.selected_probability&&
          time(selection.forecast_captured_at)===time(frozen.saved))
        return {...evidence,display:{...display,probability:evidence.probability,push:evidence.push,verified:true,
          method:selection.method_receipt.selected_method,method_version:selection.method_receipt.model_version}};
      return {...paused("The selected method's evidence changed or is no longer valid. Choose the current forecast again."),display};
    }
    if(selection.source==="learning"){
      const frozen=leg.record.learning;
      if(evidence.ok&&same(learningIdentity(frozen),learningIdentity(evidence.q))&&
          selection.conditional_on_playing===false&&selection.side===frozen.side&&
          selection.projection===frozen.models?.[frozen.chosen]&&selection.estimate===frozen.calibrated&&
          time(selection.forecast_captured_at)===time(frozen.saved)&&evidence.kind==="calibrated")
        return {...evidence,display:{...display,probability:evidence.probability,push:evidence.push,verified:true}};
      return {...paused("The selected model's probability is no longer verified unchanged. The latest learner is shown in source details."),display};
    }
    return {...paused("The selected card has no verified unconditional win and push probabilities."),display};
  }
  function evaluateStates(legs, format, payouts, math, reversions = null) {
    return math?.evaluateStates?.(legs, format, payouts, reversions) ||
      {ok:false, error:"Exact payout arithmetic is unavailable."};
  }
  function marketEvidence(leg, report, api, now) {
    if(leg.kind==="method_selected")return leg;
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
    if(leg.display)return {...leg,market:{...market,reason:"Market and blend comparisons do not replace the selected forecast."}};
    if(!validated||!formula||!probability(blendPush)||view.blend_probability+blendPush>1+1e-9||!probability(market.blend_probability))
      return {...leg,market:{...market,reason:validated?"The blend study passed, but an exact blend weight and explicit market push evidence are required before using it.":market.reason}};
    return {...leg,probability:market.blend_probability,push:blendPush,kind:"validated_blend",certified:false,research_only:true,
      label:"Validated research blend "+sideName(leg.side),market:{...market,used_for_probability:true},
      reason:"Validated prospective blend used with explicit model/market push masses. Research use; no automatic production promotion."};
  }
  function findOffer(report, legs, format, now) {
    // Special-line payout and reversion terms require their own bound offer.
    // The existing offer schema certifies standard contracts only.
    if(legs.some(leg=>leg.contract?.tier==="goblin"))return null;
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
    const signature=quote=>{
      const reversions=quote.reverted_payouts??{};
      if(!object(reversions))return null;
      const keys=Object.keys(reversions).sort(),indexed=keys.some(key=>key.includes("@"));
      return JSON.stringify([quote.payout_vector,indexed?quote.leg_ids:quote.leg_ids.slice().sort(),keys.map(key=>[key,reversions[key]])]);
    };
    if(offers.length){
      const latest=time(offers[0].quote.observed_at),schedule=signature(offers[0].quote);
      if(schedule===null||offers.some(offer=>time(offer.quote.observed_at)===latest&&signature(offer.quote)!==schedule))return null;
    }
    return offers[0] || null;
  }
  function createStore(options = {}) {
    const now = options.now || (()=>Date.now()), boards = new Map();
    const math = () => options.math || root.DamesSlipValue;
    const resolver = (r,s) => options.resolve ? options.resolve(r,s) : root.DS5Learning?.resolve(r,s);
    const qualify = (q,t) => options.qualified ? options.qualified(q,t) : root.DS5Learning?.qualified(q,t);
    const calibration = q => options.calibrationVerified ? options.calibrationVerified(q) : root.DS5Learning?.calibrationVerified?.(q);
    const effective = (q,t) => options.effectiveProbability ? options.effectiveProbability(q,t) : root.DS5Learning?.effectiveProbability?.(q,t);
    const receiptEqual = (a,b) => options.methodReceiptEqual ? options.methodReceiptEqual(a,b) : root.DS5Learning?.methodReceiptEqual?.(a,b);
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
    function setSide(key,side) {
      const leg=draft.legs.find(x=>x.key===key);
      if(!leg||![1,-1].includes(side))return {ok:false,reason:"Choose More or Less.",count:draft.legs.length};
      if(tier(leg.record)==="goblin"&&side!==leg.record.goblinSide)
        return {ok:false,reason:"Only the quoted green side is a Goblin. Choose a separately labeled offer for the other side.",count:draft.legs.length};
      leg.side=side;return changed("Changed to "+sideName(side)+".");
    }
    function setFormat(format) { if(!TYPES.has(format))return {ok:false,reason:"Choose Power or Flex."}; draft.format=format; return changed("Format updated."); }
    function setStake(value) { if(value!==null&&(!finite(value)||value<0||value>1000000))return {ok:false,reason:"Enter a hypothetical amount from 0 to 1,000,000."}; draft.stake=value; return changed("Hypothetical amount updated."); }
    function updateBoard(records,league,meta={}) {
      if(!SPORTS.has(league)||!Array.isArray(records))return false;
      const marketTier=clean(meta.marketTier)||"standard";
      if(!["standard","goblin"].includes(marketTier))return false;
      const rows=records.map(record=>({record:safeRecord(record),contract:identity(record,league)}))
        .filter(x=>x.record&&x.contract&&x.contract.tier===marketTier);
      const scope=clean(meta.scopeId)||clean(meta.day)||"all";
      boards.set(league+"|"+marketTier+"|"+scope,{league,marketTier,day:clean(meta.day)||null,rows,authoritative:meta.authoritative===true,
        generated:time(meta.generatedAt),received:now()});
      options.onRefresh?.();return true;
    }
    function currentRecord(leg) {
      const c=identity(leg.record,leg.league), relevant=[...boards.values()].filter(b=>b.league===leg.league&&b.marketTier===c.tier&&(!b.day||b.day===dayAt(time(c.start))));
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
      const modelCards=options.modelCards||root.DS5ModelCards;let sourceContext=null;
      try{const snapshot=options.marketSnapshot?options.marketSnapshot():root.DS5MarketCacheSnapshot?.();
        sourceContext=modelCards?.lineContext?.(snapshot?.NBA,at);}catch{}
      const legs=draft.legs.map(leg=>{
        const contract=identity(leg.record,leg.league), base={key:leg.key,side:leg.side,contract,probability:null,push:null,ok:false};
        if(at>=time(contract.start)||["live","final"].includes(leg.record.game.state)) return {...base,reason:"Game has started; this saved pick is for review."};
        const found=currentRecord(leg), current=found.record;
        if(!current)return {...base,reason:found.reason};
        if(["live","final"].includes(current.game.state)||finite(time(current.providerStart))&&at>=time(current.providerStart))return {...base,reason:"Game has started; this saved pick is for review."};
        const observation=currentLineObservation(current,leg.league,sourceContext,modelCards,at);
        if(observation?.status==="saved_only"||(!observation&&(current.sourceCurrent===false||current.sourceAvailability==="saved_only")))return {...base,reason:"This offer is no longer current; the saved line is retained for review."};
        if(current.paused)return {...base,reason:String(current.paused)+" · estimate paused."};
        const seen=time(current.seen), captured=time(current.capturedAt),lineSeen=observation?.status==="current"?time(observation.observedAt):seen;
        if(!(seen<=captured&&captured<=at&&lineSeen<=at&&at-lineSeen<ageLimit(leg.league)))return {...base,reason:"This source line is stale or its capture time is unavailable."};
        if(contract.tier==="goblin"){
          let hold=null;try{hold=options.availability?.(current,leg.league,null,at);}catch{return {...base,reason:"Current player availability is unavailable."};}
          if(hold)return {...base,reason:String(hold)};
          return {...base,...goblinEvidence(leg,current,at)};
        }
        let q,hold=null;
        try { q=resolver(current,leg.league); hold=options.availability?.(current,leg.league,q,at); }
        catch { return {...base,reason:"The current model or availability evidence is unavailable."}; }
        if(hold)return {...base,reason:String(hold)};
        const evidence={...base,line_current_verified:observation?.status==="current",
          line_observed_at:observation?.status==="current"?observation.observedAt:null,...modelProbability(leg,current,q,at,qualify,calibration,effective)};
        const selected=selectedProbability(leg,current,evidence,modelCards,at,receiptEqual);
        return selected.ok?marketEvidence(selected,marketReport,marketApi,at):selected;
      });
      const n=legs.length, format=n+"_"+draft.format, hasGoblins=legs.some(leg=>leg.contract.tier==="goblin"),
        preset=hasGoblins?null:m?.basePayouts?.(n,draft.format)||null;
      const result={count:n,format,stake:draft.stake,legs,qualified:false,research_only:true,payout_verified:false,
        has_goblins:hasGoblins,
        payout_vector:preset,expected_return:null,expected_net:null,profit_probability:null,all_hit_probability:null,
        any_return_probability:null,comparisons:[],status:"empty",title:"Build your slip",reason:"Add up to six real props from Today.",
        storage_message:storageMessage,payout_label:hasGoblins?"Goblin payout varies by entry · check the actual offered payout":"Published base example · unverified",assumptions:[]};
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
        try{const league=legs[0].contract.league,verify=backend=>legs.find(leg=>leg.kind==="method_selected"&&
          leg.method_decision?.leg_id===backend.leg_id&&receiptEqual(leg.method_decision,backend.method_decision))?.method_decision||null;
          backendGate=m.recommendation({...report,recommendation:{...report.recommendation,[league]:offer.row}},league,at,undefined,verify)===offer.row;}
        catch{/* A malformed or unverified backend comparison never qualifies. */}
      }
      const identicalForecasts=offer&&offer.row.legs.every(backend=>{
        const leg=offer.ordered[offer.quote.leg_ids.indexOf(backend.leg_id)];
        const sameMethod=backend.probability_kind==="method_selected"&&leg?.kind==="method_selected"&&receiptEqual(backend.method_decision,leg.method_decision);
        return leg&&(sameMethod||backend.probability_kind==="calibrated"&&leg.kind==="calibrated")&&Math.abs(backend.p-leg.probability)<1e-9&&backend.push_probability===leg.push;
      });
      result.qualified=!!offer&&backendGate&&identicalForecasts&&legs.every(x=>x.certified&&!x.research_only)&&evaluated.expected_return>0&&stress.ok&&stress.expected_return>0;
      result.research_only=!result.qualified;result.status=result.qualified?"qualified":"research";
      result.title=result.qualified?"Verified payout · positive estimate":evaluated.expected_return>1e-10?"Positive model scenario":evaluated.expected_return< -1e-10?"Negative model scenario":"Break-even model scenario";
      result.reason=offer?(result.qualified?"Exact validated choices and the bound offer pass the current checks. This is still a hypothetical draft.":"The offered payout is verified; the probabilities or sensitivity check remain research."):
        "Calculated from your chosen sides using a base payout example. The actual offered payout has not been verified.";
      result.stress_return=stress.ok?stress.expected_return:null;
      return result;
    }
    return {add,contains,count:()=>draft.legs.length,remove,setSide,setFormat,setStake,updateBoard,analyze,
      snapshot:()=>copy(draft),clear:()=>{draft.legs=[];return changed("Draft cleared.");},
      storageMessage:()=>storageMessage,refresh:()=>options.onRefresh?.(),
      acceptStored:value=>{const restored=restore(value);draft=restored.draft;options.onChange?.({count:draft.legs.length,reason:"Draft updated in another tab."});}};
  }
  // Presentation reads the existing analysis; it never supplies a probability
  // or changes the selected forecast, payout verification or qualification.
  function legSummary(leg) {
    const missing=label=>({label,estimate:null,validation:"",state:"review"}),reason=clean(leg?.reason);
    if(/game has started/i.test(reason))return missing("Game started");
    if(/\b(?:out|doubtful|inactive)\b/i.test(reason))return missing("Player unavailable");
    if(/availability/i.test(reason))return missing("Check availability");
    if(leg?.line_current_verified===true&&reason==="The model or source line needs a fresh update.")return missing("Forecast outdated");
    if(/line.*(?:stale|changed)|offer is no longer current|saved line is no longer verified|source line needs a fresh/i.test(reason))return missing("Line outdated");
    if(/^Refresh the .+ board/i.test(reason))return missing("Refresh needed");
    if(/selected model's probability is no longer verified|selected method's evidence changed|selected Goblin forecast changed/i.test(reason))return missing("Estimate changed");
    const shown=leg?.display,estimate=shown?.verified===true&&probability(shown.probability)?shown.probability:
      leg?.ok===true&&probability(leg.probability)?leg.probability:null;
    if(estimate===null)return leg?.kind==="goblin"&&leg.line_current_verified===true?
      {label:"Goblin quote",estimate:null,validation:"Estimate unavailable",state:"review"}:missing("Not enough data");
    return {label:leg.kind==="method_selected"?(leg.method_decision?.selected_method==="market"?"Market estimate":"Blended estimate"):"Model estimate",estimate,
      validation:leg.certified===true&&leg.research_only===false?"":"Not yet validated",state:"model"};
  }
  function slipSummary(analysis) {
    if(!analysis?.count)return {title:"Choose your picks",reason:"Tap + on Today to start a slip."};
    if(analysis.count<2)return {title:"Add one more pick",reason:"Payouts start at two picks."};
    const states=(analysis.legs||[]).map(legSummary);
    if(states.some(x=>x.label==="Game started"))return {title:"A game has started",reason:"Remove the started pick to continue."};
    if(states.some(x=>["Line outdated","Refresh needed"].includes(x.label)))return {title:"Check your saved lines",reason:"Refresh or remove the flagged picks."};
    if(states.some(x=>["Player unavailable","Check availability"].includes(x.label)))return {title:"Check player availability",reason:"One or more picks are paused."};
    if(states.some(x=>x.label==="Estimate changed"))return {title:"Check the selected estimate",reason:"Choose the current offer again before relying on its estimate."};
    if(analysis.has_goblins)return {title:"Goblin selections saved",reason:"Easier lines have reduced payouts. Check the actual entry payout in PrizePicks; standard multipliers do not apply."};
    if(analysis.status==="dependence")return {title:"Picks share a game or player",reason:"A combined estimate is unavailable."};
    if(analysis.status==="settlement")return {title:"Payout needs review",reason:"Some settlement details are missing."};
    if(analysis.status==="review")return /Team eligibility/i.test(analysis.title)?
      {title:"Check the teams",reason:"Choose players from at least two teams."}:
      {title:"Slip estimate unavailable",reason:"Your selections are saved. See Details for the reason."};
    if(analysis.status==="qualified"&&analysis.qualified===true&&analysis.payout_verified===true&&finite(analysis.expected_return)&&analysis.expected_return>0)
      return {title:"Positive model estimate",reason:"The offered payout has been verified."};
    return {title:"Estimate not yet validated",reason:analysis.payout_verified?"Offered payouts are shown below.":"Example payouts are shown below."};
  }
  function payoutRows(analysis) {
    if(analysis?.has_goblins)return [];
    const n=analysis?.count,vector=analysis?.payout_vector;
    if(!Number.isInteger(n)||n<2||n>6||!Array.isArray(vector)||vector.length!==n+1||!vector.every(x=>finite(x)&&x>=0))return [];
    const groups=[];
    for(let hits=n;hits>=0;hits--){
      const last=groups.at(-1);
      if(last&&last.multiplier===vector[hits])last.minimum=hits;
      else groups.push({minimum:hits,maximum:hits,multiplier:vector[hits]});
    }
    return groups.map(row=>({...row,label:(row.minimum===row.maximum?row.maximum:row.minimum+"–"+row.maximum)+" correct",
      total_return:finite(analysis.stake)&&analysis.stake>=0&&finite(analysis.stake*row.multiplier)?analysis.stake*row.multiplier:null}));
  }
  const api={SCHEMA,STORAGE_KEY,MAX_PICKS,identity,sameFamily,sameContract,restore,currentLineObservation,modelProbability,selectedForecast,selectedProbability,goblinContract,goblinEvidence,currentAvailability,marketEvidence,evaluateStates,findOffer,createStore,legSummary,slipSummary,payoutRows};
  if(typeof module==="object"&&module.exports)module.exports=api;
  if(!root.document)return;
  const doc=root.document;
  let render=()=>{};
  const store=createStore({onChange:detail=>{doc.dispatchEvent(new CustomEvent("dames:slip-changed",{detail}));render();},onRefresh:()=>render(),
    availability:(record,league,q,now)=>currentAvailability(record,league,root.DS5OfficialAvailability,now)});
  root.DamesSlipBuilder={...api,...store};
  const make=(tag,cls,text)=>{const el=doc.createElement(tag);if(cls)el.className=cls;if(text!==undefined)el.textContent=text;return el;};
  const pct=value=>finite(value)?(value*100).toFixed(1)+"%":"—";
  const money=value=>finite(value)?(value>0?"+":value<0?"−":"")+"$"+Math.abs(value).toFixed(2):"—";
  const roi=value=>finite(value)?(value>0?"+":"")+(value*100).toFixed(1)+"%":"—";
  const stamp=value=>finite(time(value))?new Intl.DateTimeFormat("en-US",{timeZone:"America/New_York",month:"short",day:"numeric",hour:"numeric",minute:"2-digit"}).format(time(value))+" ET":"Time unavailable";
  const amount=value=>finite(value)?"$"+value.toFixed(2):"—";
  let host=null,frame=null,list,summary,payouts,details,controls,format,stake,note,countLabel,signature="";
  function collectResearch() {
    const research=doc.querySelector("#app-slip-research");
    if(research&&details&&research.parentElement!==details)details.append(research);
  }
  function mount() {
    host=doc.querySelector("#slip-builder-mount")||doc.querySelector("#app-slip");
    if(!host)return false;
    if(frame?.isConnected){collectResearch();return true;}
    frame=make("section","slip-builder");frame.setAttribute("aria-label","Your hypothetical slip");
    const head=make("div","slip-builder-heading");countLabel=make("strong");head.append(countLabel,make("span","slip-builder-badge","Draft"));
    list=make("ol","slip-builder-legs");list.setAttribute("aria-label","Selected props");
    controls=make("div","slip-builder-controls");format=make("select");format.setAttribute("aria-label","Slip format");
    for(const [value,label]of[["power","Power"],["flex","Flex"]]){const option=make("option","",label);option.value=value;format.append(option);}
    stake=make("input");Object.assign(stake,{type:"number",min:"0",max:"1000000",step:"0.01",inputMode:"decimal"});stake.setAttribute("aria-label","Hypothetical stake");
    for(const [label,input]of[["Format",format],["Draft amount ($)",stake]]){const wrap=make("label","",label);wrap.append(input);controls.append(wrap);}
    format.addEventListener("change",()=>store.setFormat(format.value));
    stake.addEventListener("input",()=>{const text=stake.value.trim(),value=text&&/^(?:\d+(?:\.\d*)?|\.\d+)$/.test(text)?Number(text):null;if(store.setStake(value).ok===false)store.setStake(null);});
    summary=make("div","slip-builder-summary");summary.setAttribute("aria-live","polite");
    payouts=make("section","slip-builder-payouts");payouts.setAttribute("aria-label","Payouts");
    note=make("p","slip-builder-storage");details=make("details","slip-builder-details");details.append(make("summary","","Details"));
    frame.append(head,list,controls,summary,payouts,details,note);host.prepend(frame);collectResearch();signature="";return true;
  }
  render=()=>{
    if(!mount())return;
    const state=store.snapshot(), analysis=store.analyze();
    const key=JSON.stringify([state,analysis]);if(key===signature)return;signature=key;
    const focused=doc.activeElement, focusKey=focused?.closest?.("[data-slip-leg]")?.dataset.slipLeg, focusAction=focused?.dataset.slipAction, focusSide=focused?.dataset.side;
    countLabel.textContent=state.legs.length+" "+(state.legs.length===1?"pick":"picks")+" / 6";
    if(doc.activeElement!==format)format.value=state.format;
    if(doc.activeElement!==stake)stake.value=state.stake===null?"":String(state.stake);
    list.replaceChildren();
    if(!state.legs.length){
      const empty=make("li","slip-builder-empty");empty.append(make("strong","","Your slip is empty"),make("p","","Add a prop from Today."));
      const browse=make("button","slip-builder-browse","Find picks");browse.type="button";browse.addEventListener("click",()=>doc.querySelector('.simple-nav [data-app-view="today"]')?.click());empty.append(browse);list.append(empty);
    }
    controls.hidden=summary.hidden=state.legs.length===0;
    for(const leg of analysis.legs){
      const c=leg.contract,row=make("li","slip-builder-leg");row.dataset.slipLeg=leg.key;
      const identityLine=make("div","slip-builder-identity");identityLine.append(make("strong","",c.player),make("span","slip-builder-line",c.league+" · "+c.label+" "+c.line+(c.tier==="goblin"?" · Goblin":"")));
      const remove=make("button","slip-builder-remove","Remove");remove.type="button";remove.dataset.slipAction="remove";remove.setAttribute("aria-label","Remove "+c.player+" "+c.label);remove.addEventListener("click",()=>store.remove(leg.key));
      const heading=make("div","slip-builder-leg-head");heading.append(identityLine,remove);
      const pick=make("div","slip-builder-choice"),sides=make("div","slip-builder-sides");sides.setAttribute("role","group");sides.setAttribute("aria-label",c.player+" "+c.label+" direction");
      for(const side of[1,-1]){const button=make("button","",sideName(side));button.type="button";button.dataset.slipAction="side";button.dataset.side=String(side);button.setAttribute("aria-pressed",String(leg.side===side));button.setAttribute("aria-label",sideName(side)+" for "+c.player+" "+c.label);if(c.tier==="goblin"&&side!==c.goblinSide){button.disabled=true;button.title="This side is not the saved Goblin offer.";}button.addEventListener("click",()=>store.setSide(leg.key,side));sides.append(button);}
      const view=legSummary(leg),chance=make("p","slip-builder-chance");chance.dataset.state=view.state;
      if(view.estimate!==null){
        chance.append(make("strong","",sideName(leg.side)+" "+Math.round(view.estimate*100)+"%"),make("span","",view.label));
        if(view.validation)chance.append(make("span","slip-builder-validation",view.validation));
      }else chance.textContent=view.label;
      pick.append(chance,sides);row.append(heading,pick);list.append(row);
    }
    const assessment=slipSummary(analysis);
    summary.replaceChildren(make("strong","slip-builder-verdict",assessment.title),make("p","slip-builder-reason",assessment.reason));
    payouts.replaceChildren();const rows=payoutRows(analysis);payouts.hidden=!rows.length;
    if(rows.length){
      payouts.append(make("h2","",analysis.payout_verified?"Offered payouts":"Example payouts"));
      const table=make("table"),head=make("thead"),labels=make("tr");labels.append(make("th","","Result"),make("th","","Total return"));head.append(labels);table.append(head);
      const body=make("tbody");for(const item of rows){
        const tr=make("tr"),value=make("td");tr.append(make("th","",item.label));
        value.append(make("strong","",item.total_return===null?item.multiplier+"×":amount(item.total_return)));
        if(item.total_return!==null)value.append(make("span","",item.multiplier+"×"));tr.append(value);body.append(tr);
      }table.append(body);payouts.append(table,make("p","slip-builder-payout-label",finite(state.stake)?"Total return includes your "+amount(state.stake)+" draft amount.":"Enter an amount to see total returns."));
    }
    const content=make("div","slip-builder-detail-content");
    content.append(make("h3","","Estimate and payout details"),make("p","",analysis.title+". "+analysis.reason));
    const grid=make("dl","slip-builder-metrics");
    for(const [label,value]of[["All picks hit",pct(analysis.all_hit_probability)],["Chance of profit",pct(analysis.profit_probability)],["Expected net",money(analysis.expected_net)]]){const cell=make("div");cell.append(make("dt","",label),make("dd","",value));grid.append(cell);}content.append(grid,make("p","",analysis.payout_label));
    if(analysis.payout_vector)content.append(make("p","","Multipliers include the entry: 0.4× loses 60%; 1× breaks even. Ties, DNPs and reboots can change settlement. This draft does not place an entry."));
    if(analysis.comparisons.length){const compare=make("ul","slip-builder-format-comparison");for(const item of analysis.comparisons)compare.append(make("li","",(item.format.endsWith("flex")?"Flex":"Power")+" base example · "+roi(item.expected_return)+" expected return · "+pct(item.profit_probability)+" chance of profit"));content.append(compare);}
    if(finite(analysis.expected_return))content.append(make("p","","Expected return "+roi(analysis.expected_return)+" · Any return "+pct(analysis.any_return_probability)+" · Full loss "+pct(analysis.full_loss_probability)+"."));
    if(finite(analysis.stress_return))content.append(make("p","","If every win chance is 2 points lower: "+roi(analysis.stress_return)+" expected return. This is a sensitivity scenario, not a confidence interval."));
    for(const leg of analysis.legs){const saved=state.legs.find(x=>x.key===leg.key);content.append(make("p","",leg.contract.player+" · saved "+sideName(leg.side)+" "+leg.contract.line+" "+leg.contract.label+" · game "+stamp(leg.contract.start)+" · source captured "+stamp(saved.record.capturedAt)+(leg.line_observed_at?" · line rechecked "+stamp(leg.line_observed_at):"")+(leg.ok?" · model "+leg.model+" · push chance "+pct(leg.push)+". "+leg.reason:". "+leg.reason)));
      if(leg.display)content.append(make("p","",leg.contract.player+" · selected forecast "+stamp(leg.display.forecast_captured_at)+
        " · projection "+(finite(leg.display.projection)?leg.display.projection.toFixed(1):"—")+" · "+sideName(leg.side)+" "+pct(leg.display.probability)+
        (leg.display.conditional_on_playing===true?" conditional on playing. Participation uncertainty is not included in payout math.":".")+
        (leg.display.model_reference?" Model reference "+leg.display.model_reference+"; probability reference "+leg.display.probability_reference+".":"")));
      if(leg.current_model)content.append(make("p","slip-builder-market",leg.contract.player+" · latest learner comparison: "+sideName(leg.side)+" "+pct(leg.current_model.probability)+
        " · projection "+(finite(leg.current_model.projection)?leg.current_model.projection.toFixed(1):"—")+" · model "+leg.current_model.model+
        " ("+(leg.current_model.revision||"unversioned")+") · published "+stamp(leg.current_model.published_at)+". Separate evidence; not used for this selected forecast."));
      if(leg.market)content.append(make("p","slip-builder-market",sideName(leg.side)+" evidence · model "+pct(leg.market.model_probability)+" · market "+pct(leg.market.market_probability)+" · "+(leg.market.blend_validated?"validated research blend ":"research blend ")+pct(leg.market.blend_probability)+". "+leg.market.reason));}
    for(const assumption of analysis.assumptions)content.append(make("p","",assumption));
    const previous=details.querySelector(".slip-builder-detail-content");if(previous)previous.replaceWith(content);else details.insertBefore(content,details.querySelector("#app-slip-research"));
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
