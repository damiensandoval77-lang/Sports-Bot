# Prospective research-only capture and grading

`node research/forecast_validation_20261226/prospective_shadow.cjs --selftest`

`node research/forecast_validation_20261226/prospective_shadow.cjs freeze origin/main > /tmp/new-shadow.json`

Freeze only before tipoff, using an immutable verified source commit and a fresh published no-line baseline. Commit the output as a new dated research snapshot on the isolated branch before the earliest target game starts. Never replace older snapshots, source forecasts, pick grades or production files. Verify the commit timestamp. Grade only the original committed snapshot:

`node research/forecast_validation_20261226/prospective_shadow.cjs grade <freeze-commit> research/forecast_validation_20261226/nba_shadow_20261226T201927_ET.json <new-main-commit> > /tmp/shadow-grades.json`

The initial snapshot was generated from source c511a2291d0e9be1bac37237c07e5c371c872808, observed at 2026-12-26 20:19:27 Eastern. The Git commit receipt must precede the first game's tipoff. Candidate and baseline are research projections, not betting picks. The frozen comparison includes simple historical averages, the published trained point forecasts, the prior minutes-only candidate where eligible, fixed V2 minutes × trailing production-rate estimates, supported official OUT-teammate adjustments, and paired joint/independent PRA residual intervals. A missing injury label is not an active designation. Missing games/DNPs are not zero-filled. The grader checks exact date, opponent, player ID, team and unique verified final game identity. The branch does not install a live collector or a scheduled job. Future outcome evidence must arrive before the full independent prospective requirement can be satisfied.

No automatic promotion or deployment. Review sample size, time leakage, MAE/RMSE, interval score and coverage, and a separate independent promotion cohort. A baseline captured earlier than the source snapshot is explicitly not an identical-information counterfactual. Do not claim improved production hit rate from this point-only experiment.
