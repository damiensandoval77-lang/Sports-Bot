# NBA repeat-line and direction diagnostic

Research only; no model, grade, or live display changes. Run at the repository root:
```sh
python scripts/audit_nba_market_requote_bias.py docs/lagged_matchup_all_market_ledger.json
```

Reuses the frozen exact-standard normalizer and original selected sides. Compares every archived exact offer, the earliest offer per player/team/game/stat, and the later four dates of that earliest-offer cohort. Quotes with the same earliest capture timestamp but different lines/sides are excluded as ambiguous; there were zero such groups here. Pushes, voids, and pending rows have separate counts. The interval resamples games and is descriptive, not a randomized effect of switching sides or a multiplicity-adjusted result.

In the Nov 9–15 frozen archive (SHA-256 17592fd38fa92e951ce391d949b390b41e85eb14fe8f2c8b8cfcd8b69e77ac2d), **2,338 archived rows represent only 1,724 distinct player-game-markets**, and 2,172 W/L decisions reduce to 1,611 under the earliest-offer restriction. The original selected Less and More hit 53.26% and 49.14% across all exact decisions, but 51.49% and 50.66% in the later earliest-offer subset (941 decisions, 24 games). For PRA, the apparent Less advantage was +8.62 pp over all offers (game bootstrap +1.03 to +16.07 pp), but +6.94 pp (-2.43 to +17.55 pp) in the later earliest-offer subset. These are different groups of already selected picks, not a paired test of switching their sides. Do not add a direction preference on this evidence, or change official archive denominators. Keep distinct player-game-market coverage visible in research.
