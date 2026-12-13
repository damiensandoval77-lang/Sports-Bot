import io
import json
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from diagnose_nfl_source_access import diagnose, probe


class SourceAccessDiagnosisTests(unittest.TestCase):
    def test_absent_secret_never_uses_network(self):
        result = diagnose("", lambda *_: self.fail("network requested"))
        self.assertEqual(result["result"], "secret_missing_or_blank")

    def test_malformed_secret_never_uses_network_or_leaks_value(self):
        for token in ('"ghp_FIXTURE"', "Bearer ghp_FIXTURE", "ghp_FIX TURE"):
            result = diagnose(token, lambda *_: self.fail("network requested"))
            self.assertEqual(result["result"], "secret_format_invalid")
            self.assertNotIn("FIXTURE", json.dumps(result))

    def test_invalid_credentials_are_distinct_from_private_scope(self):
        calls = []
        def get(path, token):
            calls.append(path)
            return {"http_status": 401}
        result = diagnose("github_pat_FIXTURE", get)
        self.assertEqual(result["result"], "credential_rejected_even_for_public_repository")
        self.assertEqual(len(calls), 1)
        self.assertNotIn("FIXTURE", json.dumps(result))

    def test_valid_credentials_without_repo_scope_are_identified(self):
        replies = iter(({"http_status": 200}, {"http_status": 404}))
        result = diagnose("github_pat_FIXTURE", lambda *_: next(replies))
        self.assertEqual(result["result"], "credential_valid_but_source_repository_access_not_granted")

    def test_whitespace_repair_is_proved_without_changing_secret(self):
        tokens = []
        def get(path, token):
            tokens.append(token)
            return {"http_status": 200}
        result = diagnose("  ghp_FIXTURE\n", get)
        self.assertEqual(result["result"], "access_verified_after_trimming")
        self.assertEqual(tokens, ["ghp_FIXTURE", "ghp_FIXTURE"])
        self.assertNotIn("FIXTURE", json.dumps(result))

    def test_http_error_message_body_and_url_are_never_exposed(self):
        error = urllib.error.HTTPError("https://invalid/ghp_FIXTURE", 401, "ghp_FIXTURE", {}, io.BytesIO(b"ghp_FIXTURE"))
        with patch("urllib.request.OpenerDirector.open", side_effect=error):
            result = probe("/repos/damiensandoval77-lang/Sports-Bot", "ghp_FIXTURE")
        self.assertEqual(result["http_status"], 401)
        self.assertNotIn("FIXTURE", json.dumps(result))

    def test_arbitrary_destinations_are_rejected(self):
        with patch("urllib.request.OpenerDirector.open") as get:
            with self.assertRaises(ValueError):
                probe("https://unapproved.invalid", "ghp_FIXTURE")
            get.assert_not_called()

    def test_explicit_sso_and_rate_limit_reasons_remain_distinct(self):
        for reason, expected in (({"rate_limit_exhausted": True}, "github_rate_limit_exhausted"), ({"sso_authorization_required": True}, "github_sso_authorization_required")):
            replies = iter(({"http_status": 200}, {"http_status": 403, **reason}))
            self.assertEqual(diagnose("ghp_FIXTURE", lambda *_: next(replies))["result"], expected)


if __name__ == "__main__":
    unittest.main()
