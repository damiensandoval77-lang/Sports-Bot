"""Owner-approved shared Odds API budget policy (UTC accounting).

No provider calls, new billing, or changes to the disabled Worker.
Unused allowance remains in the monthly pool; daily reservations and the
450-credit monthly ceiling are still enforced independently.
"""
import datetime as dt

LEGACY_DAY = 12
DAILY_LIMIT = 14
MONTHLY_LIMIT = 450
POLICY_START = dt.date(2026, 12, 26)
POLICY_ID = "owner-approved-2026-12-26-daily-14"


def base_daily_limit(now):
    """Keep historical receipts and one-off exceptions interpretable."""
    return DAILY_LIMIT if now.astimezone(dt.timezone.utc).date() >= POLICY_START else LEGACY_DAY
