# Temporary legacy runtime quarantine

**Scope:** The older local CLI, its XGBoost/LightGBM scanner and training modules, and matplotlib PNG plotter are paused; the modern `iphone_bot` website workflows and its data/forecasts are not changed.

- CVE-2026-92786 affects LightGBM through the currently released versions; no supported patched release confirmed.
- CVE-2026-137940 affects Pillow through 13.0.0; no released patched version confirmed.
- Legacy direct pins removed from the default install: lightgbm==4.6.0, matplotlib==3.10.8, pillow==13.0.0, streamlit==1.67.0. matplotlib and Streamlit also pull Pillow. These are recorded for remediation, not installed or silently exempted from the audit.
- All 209 repository workflows at commit 3cc95b83c6b0ed6f5a4c1a4b02d071e2e4573eb4 were inspected: none installs or executes these legacy model/plotter dependencies in production; the broad shared contract CI was the root requirements installer. The feature-engineering job uses `src.sports.nba.features`, which is unaffected. Readiness only verifies legacy source paths exist.
- The local CLI/training/plotter entry points fail closed before importing the affected packages. The shared gate checks the full pinned list and the complete installed dependency closure in addition to a fail-closed quarantine check. No advisory IDs are ignored. No production forecast rewrite is permitted.

**Re-enable only after** both packages have a verified supported security fix or the affected dependencies are safely replaced, the complete audited install passes, legacy regression tests pass, and a maintainer explicitly approves restoration.
