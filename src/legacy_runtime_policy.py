"""Temporary fail-closed security quarantine for the separate legacy local tools."""
LEGACY_UNAVAILABLE = "Legacy local NBA research tools are temporarily unavailable while upstream LightGBM and Pillow security fixes are pending. The Dame's Picks website and its separate production model pipeline are unaffected."


class LegacyRuntimeUnavailable(ImportError):
    pass


def require_legacy_runtime():
    # No environment-variable override: an upstream fix, dependency audit and
    # explicit review are required before re-enabling this code path.
    raise LegacyRuntimeUnavailable(LEGACY_UNAVAILABLE)
