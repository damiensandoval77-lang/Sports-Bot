# Recent residual correction: rejected research candidate

Pinned input commit: 7e7dd53f46744792abe72ee2b82625883baa0923. Reproduce by running `node research/recent_residual_replay.cjs docs/ai_forecast_actual_ledger.json data/nba/research/exact_line_model_comparisons.json docs/nba_prospective_comparison_audit.json` against those original inputs. The candidate uses prior residuals only: market shrinkage 200, fixed projection-band shrinkage 100, player/team/stat shrinkage 20; excludes a 48-hour chronological gap. It never modifies the incumbent model.

Fit: 16,056 eligible forecasts, 201 games. Later holdout: 4,320 forecasts, 54 games. Broad MAE 3.52736 to 3.51746 (0.28% lower). Exact-line paired directional decisions: 1,498; original projection direction 811 wins (54.14%), candidate direction 787 wins (52.54%). Exact-line MAE worsened. **Rejected: no production promotion.**

A modest improvement in general MAE is insufficient when the candidate worsens the user's primary objective. These are retrospective research results, not a prospective trial or a betting record. Current historical grades may reflect later evidence corrections; no claim that every final was available at the simulated training cutoff. Mixed historical model versions are a further limitation. Do not use the holdout to tune this candidate and call it independent validation.
