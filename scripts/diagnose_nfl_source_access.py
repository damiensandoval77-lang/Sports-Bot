"""Read-only GitHub source-access diagnosis; never print or persist credentials."""
import json
import os
import re
import urllib.error
import urllib.request

API = "https://api.github.com"
PUBLIC_REPO = "damiensandoval77-lang/Sports-Bot"
PRIVATE_REPO = "damiensandoval77-lang/Nfl-Bot"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def token_metadata(raw):
    cleaned = raw.strip()
    families = (
        ("github_pat_", "fine_grained_personal_access"),
        ("ghp_", "classic_personal_access"),
        ("ghs_", "app_installation"),
        ("gho_", "oauth_access"),
        ("ghu_", "app_user_access"),
        ("ghr_", "refresh_token_not_access_token"),
    )
    return {
        "configured": bool(raw),
        "has_outer_whitespace": raw != cleaned,
        "has_embedded_whitespace": any(ch.isspace() for ch in cleaned),
        "has_bearer_wrapper": cleaned.lower().startswith("bearer "),
        "has_quote_wrapper": len(cleaned) >= 2 and cleaned[0] in "\"'" and cleaned[-1] == cleaned[0],
        "credential_family": next((label for prefix, label in families if cleaned.startswith(prefix)), "unrecognized"),
        # Format clues only: a matching shape never proves authentication.
        "ascii_token_characters": bool(re.fullmatch(r"[A-Za-z0-9_]+", cleaned)),
        "fine_grained_expected_shape": (bool(re.fullmatch(r"github_pat_[A-Za-z0-9]{22}_[A-Za-z0-9]{59}", cleaned))
            if cleaned.startswith("github_pat_") else None),
    }


def probe(path, token):
    """Only fixed GitHub endpoints are accepted; redirects never carry auth away."""
    if path not in (f"/repos/{PUBLIC_REPO}", f"/repos/{PRIVATE_REPO}/git/ref/heads/main"):
        raise ValueError("Unapproved diagnosis endpoint")
    request = urllib.request.Request(API + path, headers={
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "User-Agent": "DamesPicks-NFL-Access-Diagnosis",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=20) as response:
            return {"http_status": response.status}
    except urllib.error.HTTPError as exc:
        result = {"http_status": exc.code}
        if exc.headers:
            remaining = exc.headers.get("X-RateLimit-Remaining", "")
            result["rate_limit_exhausted"] = remaining == "0"
            result["sso_authorization_required"] = str(exc.headers.get("X-GitHub-SSO", "")).startswith("required")
        return result
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return {"http_status": None, "transport_error": True}


def diagnose(raw, get=probe):
    metadata = token_metadata(raw)
    report = {"schema": 1, "secret_name": "NFL_PRIVATE_READ_TOKEN", "token": metadata}
    if not raw.strip():
        report["result"] = "secret_missing_or_blank"
        return report
    if metadata["has_bearer_wrapper"] or metadata["has_quote_wrapper"] or metadata["has_embedded_whitespace"]:
        report["result"] = "secret_format_invalid"
        return report
    # Diagnose the real token without accidental copied whitespace. We never
    # update the Actions secret or log its normalized value.
    token = raw.strip()
    public = get(f"/repos/{PUBLIC_REPO}", token)
    report["authenticated_public_repository_probe"] = public
    if public.get("http_status") == 401:
        report["result"] = "credential_rejected_even_for_public_repository"
        return report
    if public.get("http_status") != 200:
        report["result"] = "github_service_or_auth_probe_failed"
        return report
    private = get(f"/repos/{PRIVATE_REPO}/git/ref/heads/main", token)
    report["private_source_ref_probe"] = private
    status = private.get("http_status")
    if status == 200:
        report["result"] = "access_verified_after_trimming" if metadata["has_outer_whitespace"] else "source_access_verified"
    elif status == 401:
        report["result"] = "credential_rejected_for_private_source"
    elif private.get("rate_limit_exhausted"):
        report["result"] = "github_rate_limit_exhausted"
    elif private.get("sso_authorization_required"):
        report["result"] = "github_sso_authorization_required"
    elif status in (403, 404):
        report["result"] = "credential_valid_but_source_repository_access_not_granted"
    else:
        report["result"] = "private_source_probe_failed"
    return report


if __name__ == "__main__":
    result = diagnose(os.environ.get("NFL_PRIVATE_READ_TOKEN", ""))
    print("NFL_SOURCE_ACCESS_DIAGNOSIS " + json.dumps(result, sort_keys=True))
    if result["result"] not in ("source_access_verified", "access_verified_after_trimming"):
        raise SystemExit(78)
