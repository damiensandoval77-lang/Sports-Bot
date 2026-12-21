#!/usr/bin/env bash
# Keep using Playwright's own pinned browser. Avoid an unnecessary dependency
# mirror round trip when the hosted runner already has Chromium's shared libs.
set -euo pipefail
browser="${1:?Expected chromium or webkit}"
case "$browser" in
  chromium)
    if python -m playwright install chromium && timeout 30s python - <<'PY'
from playwright.sync_api import sync_playwright
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    try:
        page = browser.new_page()
        page.set_content("<title>Chromium ready</title>")
        assert page.title() == "Chromium ready"
    finally:
        browser.close()
PY
    then
      echo 'Verified managed Chromium on the runner without an apt refresh.'
      exit 0
    fi
    ;;
  webkit) ;;
  *) echo "Unsupported browser: $browser" >&2; exit 2 ;;
esac
python -m playwright install --with-deps "$browser"
