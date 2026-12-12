# Point-in-time opportunity evidence gate

Research only. This work adds an offline source coverage diagnostic, not a new projection, line, pick, grading change, or source integration.

## Source findings, 2026-12-12

- **NBA potential assists and rebound chances:** The league describes the metrics in [its glossary](https://www.nba.com/stats/help/glossary), and warns that tracking is not available for every game on both its [passing](https://www.nba.com/stats/players/passing) and [rebounding](https://www.nba.com/stats/players/rebounding) pages. The [NBA FAQ](https://www.nba.com/stats/help/faq) says its website stats are for viewing rather than download; [NBA.com terms §9](https://www.nba.com/termsofuse) restrict gambling/fantasy reuse. No official site stats were extracted for the model. Auditing the pinned [Dec. 12 pretip artifact](https://github.com/damiensandoval77-lang/Sports-Bot/blob/f8ff79367b9d3f4cd2364520561e00a6b90c61ae/research/nba_joint_ablations_2026-12-12_pretip.json) finds all 147 candidates across eight games use team-assisted-basket context (AST) and team missed-field-goal environment (REB); zero approved player-tracking inputs were supplied. The artifact is model-only, not line-backed.
- **NFL routes:** NFL describes actual route classification under [Next Gen Stats](https://www.nfl.com/news/next-gen-stats-intro-to-new-route-recognition-model). The [nflverse participation dictionary](https://nflreadr.nflverse.com/articles/dictionary_participation.html) labels only the primary receiver’s route, and [nflreadr](https://nflreadr.nflverse.com/reference/load_participation.html) says the 2023+ FTN participation file is published after postseason. Snaps, targets, and the primary route are not routes run. Fantasy Life publishes a [weekly game-log view](https://www.fantasylife.com/articles/tools/fantasy-life-s-utilization-game-log-report), but [its terms](https://www.fantasylife.com/terms) restrict scraping and database creation without permission. Public display also doesn't establish historical snapshot timestamps. No rows extracted; HeatRadar remains manual-only per existing project scope. The pinned [NFL proxy workload research](https://github.com/damiensandoval77-lang/Sports-Bot/pull/546) had 4,734 positive-snap prior participation rows, with 571 missing player-stat joins and no actual routes inputs. These are source gaps, not observed zeros.
- No rights-cleared, coverage-verified point-in-time player tracking archive was established for these sports/markets in this pass. There is no measured tracking-versus-proxy lift. A publisher-approved feed with timestamps is needed, not a paid commitment. Do not promote or rewrite historical picks.

## Commands and trust boundary

    python research/audit_opportunity_evidence.py --existing-nba /path/to/nba_joint_ablations_2026-12-12_pretip.json
    python research/audit_opportunity_evidence.py --manifest /path/to/questions_and_archived_inputs.json
    python -m unittest discover -s research -p 'test_opportunity_evidence.py'

The NBA file has SHA-256 `41b1bc927348ed972e3b1bb8878961654beba833fe4e8dfb3575d3b9ca882c16` in the tested checkout.

The manifest is an explicit trusted research input prepared outside this tool. It contains:
- `targets`: sport, exact canonical event_id/player_id/team, zoned capture_at and start.
- `complete_finals`: verified player appearances with the same identity fields and zoned final_at for actual prior completed games; include all known same-team appearances, not only those with tracking.
- `observations`: exact prior identity, metric, reviewed source_id, zoned observed_at from the actual archive, SHA-256 of the raw evidence, and integer count. Late edits, wrong-team matches, and unknown/partial values must not be treated as zero.
- `authorized_sources`: map source_id -> independently reviewed source origin, permission_reference, metric_scopes, usage_review=PERMITTED_FOR_PROP_MODEL, data_class=TRUE_PER_PLAYER_GAME_COUNT. A local string is not proof of contractual permission; the reviewer must verify source scope, integrity and actual availability before building this manifest. No network or rights-clearing logic runs here.

The gate requires all five most recent verified prior same-team appearances, disallows later revisions, rejects conflicting observed counts, and counts missing coverage by market. Do not substitute older available records for missing recent games, ignore blocked candidates in coverage reports, or certify deployment from this read-only audit.

## Once eligible data exists

Freeze unchanged versus measured-assist versus measured-rebound arms (separate) and an analogous NFL routes arm for REC and REC_YDS. Compare on identical exact standard pregame lines, unchanged feature windows, separate pushes and voids, unchanged archive, and later untouched slates. Test mean absolute error first; report hit rate/coverage and game/slate-clustered uncertainty alongside. Hold existing proxies and original picks unchanged until the applicable independent validation gate passes.
