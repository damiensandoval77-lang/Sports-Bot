"""Propagation waits use a fake clock and never call a live endpoint."""
from hashlib import sha256
import unittest
from urllib.error import HTTPError

from scripts.verify_ds5_staging_assets import wait_for_assets


class FakeClock:
    def __init__(self):
        self.now = 0
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


class StagingPropagation(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.checked = []
        self.messages = []
        self.good = b"exact checked-out asset bytes"
        self.digest = sha256(self.good).hexdigest()

    def run_wait(self, fetch, expected=None):
        return wait_for_assets(expected or {"index.html": self.digest}, fetch=fetch,
                               clock=self.clock.monotonic, sleep=self.clock.sleep,
                               report=self.messages.append)

    def test_correct_deployment_after_two_and_a_half_minutes_passes(self):
        def fetch(path, timeout):
            self.checked.append((path, self.clock.now, timeout))
            return self.good if self.clock.now >= 150 else b"previous deployment"

        self.run_wait(fetch, {"index.html": self.digest, "simple-app.js": self.digest})
        self.assertEqual(self.clock.now, 150)
        self.assertGreater(self.clock.now, 48)
        self.assertEqual([p for p, at, _ in self.checked if at == 150],
                         ["index.html", "simple-app.js"])
        self.assertEqual(sum(m.startswith("STAGING VERIFIED") for m in self.messages), 2)

    def test_permanent_wrong_bytes_fail_at_the_shared_deadline(self):
        def fetch(path, timeout):
            self.checked.append((path, self.clock.now, timeout))
            return b"always the wrong release"

        with self.assertRaisesRegex(SystemExit, "index.html: deployed asset bytes do not match"):
            self.run_wait(fetch)
        self.assertEqual(self.clock.now, 480)
        self.assertEqual(self.checked[-1], ("index.html", 474, 6))
        self.assertFalse(any(m.startswith("STAGING VERIFIED") for m in self.messages))

    def test_later_asset_does_not_receive_a_new_eight_minute_budget(self):
        def fetch(path, timeout):
            self.checked.append((path, self.clock.now, timeout))
            return self.good if path == "index.html" and self.clock.now >= 450 else b"old"

        with self.assertRaisesRegex(SystemExit, "simple-app.js"):
            self.run_wait(fetch, {"index.html": self.digest, "simple-app.js": self.digest})
        self.assertEqual(self.clock.now, 480)
        self.assertEqual(min(at for path, at, _ in self.checked if path == "simple-app.js"), 450)
        self.assertEqual(sum(m.startswith("STAGING VERIFIED") for m in self.messages), 1)

    def test_temporary_http_error_can_recover_only_to_exact_bytes(self):
        def fetch(path, timeout):
            if self.clock.now < 90:
                raise HTTPError("https://staging.invalid/" + path, 503, "not ready", {}, None)
            return self.good

        self.run_wait(fetch)
        self.assertEqual(self.clock.now, 90)
        self.assertTrue(any("HTTPError" in m for m in self.messages))
        self.assertTrue(self.messages[-1].startswith("STAGING VERIFIED"))

    def test_permanent_http_error_is_not_a_verified_asset(self):
        def fetch(path, timeout):
            raise HTTPError("https://staging.invalid/" + path, 503, "unavailable", {}, None)

        with self.assertRaisesRegex(SystemExit, "index.html: HTTPError: HTTP Error 503"):
            self.run_wait(fetch)
        self.assertEqual(self.clock.now, 480)
        self.assertFalse(any(m.startswith("STAGING VERIFIED") for m in self.messages))

    def test_correct_response_after_deadline_is_still_rejected(self):
        def fetch(path, timeout):
            self.clock.now += 481
            return self.good

        with self.assertRaisesRegex(SystemExit, "response completed after the shared propagation deadline"):
            self.run_wait(fetch)
        self.assertFalse(self.clock.sleeps)
        self.assertFalse(any(m.startswith("STAGING VERIFIED") for m in self.messages))


if __name__ == "__main__":
    unittest.main()
