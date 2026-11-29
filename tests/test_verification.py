import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import verification as v

DOMAINS = {"hu-berlin.de": ["Humboldt Universität Berlin", "DE"], "tum.de": ["Technische Universität München", "DE"]}


class Classify(unittest.TestCase):
    def test_university_domain_is_verified(self):
        r = v.classify("a.weber@hu-berlin.de", DOMAINS)
        self.assertEqual((r["kind"], r["institution"], r["domain"]), ("academic", "Humboldt Universität Berlin", "hu-berlin.de"))

    def test_subdomain_matches_parent(self):
        r = v.classify("Someone@CS.TUM.de", DOMAINS)
        self.assertEqual((r["kind"], r["institution"], r["domain"]), ("academic", "Technische Universität München", "tum.de"))

    def test_free_mail_rejected(self):
        for e in ("x@gmail.com", "x@outlook.com", "x@icloud.com", "x@web.de", "x@yandex.ru"):
            self.assertEqual(v.classify(e, DOMAINS)["kind"], "rejected", e)

    def test_disposable_inboxes_rejected_like_free_mail(self):
        free = v.classify("x@gmail.com", DOMAINS)["reason"]
        for e in ("x@mailinator.com", "x@guerrillamail.com", "x@temp-mail.org", "x@10minutemail.com",
                  "x@yopmail.com", "x@inbox.MAILINATOR.com"):               # subdomains too
            r = v.classify(e, DOMAINS)
            self.assertEqual((r["kind"], r["reason"]), ("rejected", free), e)

    def test_bundled_disposable_list_loads(self):
        d = v.load_disposable()
        self.assertIn("mailinator.com", d)
        self.assertGreater(len(d), 1000)
        self.assertFalse({"hu-berlin.de", "tum.de", "charite.de", "gmail.com"} & d)

    def test_other_work_domain_is_a_work_address(self):
        r = v.classify("dr.x@charite.de", DOMAINS)
        self.assertEqual((r["kind"], r["institution"], r["domain"]), ("work", "charite.de", "charite.de"))

    def test_malformed_rejected(self):
        for e in ("", "no-at", "a@", "@b.de", "a@b", "a b@c.de", "a@@b.de", 5, None):
            self.assertEqual(v.classify(e, DOMAINS)["kind"], "rejected", repr(e))

    def test_bundled_list_loads(self):
        d = v.load_domains()
        self.assertEqual(d["hu-berlin.de"][0], "Humboldt Universität Berlin")
        self.assertGreater(len(d), 10000)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.store = v.Store(Path(self.dir.name) / "verifications.json")

    def tearDown(self):
        self.dir.cleanup()

    def test_verified_record_and_token(self):
        rec, token = self.store.save_verified("A.Weber@hu-berlin.de", "hu-berlin.de", "Humboldt Universität Berlin", "verified")
        self.assertEqual(rec["status"], "verified")
        self.assertNotIn("email", rec)          # what goes back to the browser never carries the email
        self.assertEqual(self.store.by_token(token)["id"], rec["id"])
        raw = Path(self.dir.name, "verifications.json").read_text()
        self.assertIn('"a.weber@hu-berlin.de"', raw)   # stored lower-cased, server-side only
        self.assertNotIn(token, raw)            # only a hash of the token is stored

    def test_reverify_same_email_keeps_record_and_both_tokens(self):
        r1, t1 = self.store.save_verified("a@hu-berlin.de", "hu-berlin.de", "HU", "verified")
        r2, t2 = self.store.save_verified("a@hu-berlin.de", "hu-berlin.de", "HU", "verified")
        self.assertEqual(r1["id"], r2["id"])
        self.assertIsNotNone(self.store.by_token(t1))         # a second device doesn't log out the first
        self.assertIsNotNone(self.store.by_token(t2))

    def test_pending_review_then_approve(self):
        rec, token = self.store.save_verified("dr@charite.de", "charite.de", "charite.de", "pending")
        self.assertEqual([r["id"] for r in self.store.pending()], [rec["id"]])
        self.store.set_status(rec["id"], "verified", institution="Charité – Universitätsmedizin Berlin")
        me = self.store.by_token(token)
        self.assertEqual((me["status"], me["institution"]), ("verified", "Charité – Universitätsmedizin Berlin"))
        self.assertEqual(self.store.pending(), [])

    def test_unknown_token(self):
        self.assertIsNone(self.store.by_token("nope"))
        self.assertIsNone(self.store.by_token(None))

    def test_rate_limit_per_email_per_hour(self):
        for _ in range(3):
            self.assertTrue(self.store.allow_code("a@hu-berlin.de", limit=3, now=1000.0))
        self.assertFalse(self.store.allow_code("A@hu-berlin.de", limit=3, now=1500.0))
        self.assertTrue(self.store.allow_code("a@hu-berlin.de", limit=3, now=1000.0 + 3601))
        self.assertTrue(self.store.allow_code("b@hu-berlin.de", limit=3, now=1500.0))

    def test_persists_across_instances(self):
        rec, token = self.store.save_verified("a@hu-berlin.de", "hu-berlin.de", "HU", "verified")
        again = v.Store(Path(self.dir.name) / "verifications.json")
        self.assertEqual(again.by_token(token)["id"], rec["id"])


def http_error(code, body):
    return urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(json.dumps(body).encode()))


class FakeResp:
    def __init__(self, status, body):
        self.status, self._body = status, json.dumps(body).encode()

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class VonageTests(unittest.TestCase):
    def setUp(self):
        self.client = v.Vonage("key", "secret", brand="Deep Zoom", code_length=6)

    def test_start_sends_email_workflow(self):
        with mock.patch("urllib.request.urlopen", return_value=FakeResp(202, {"request_id": "r-1"})) as op:
            self.assertEqual(self.client.start("a@hu-berlin.de"), "r-1")
        req = op.call_args[0][0]
        body = json.loads(req.data)
        self.assertEqual(req.full_url, "https://api.nexmo.com/v2/verify")
        self.assertEqual(body["workflow"], [{"channel": "email", "to": "a@hu-berlin.de"}])
        self.assertEqual((body["brand"], body["code_length"]), ("Deep Zoom", 6))
        self.assertTrue(req.get_header("Authorization").startswith("Basic "))

    def test_check_ok(self):
        with mock.patch("urllib.request.urlopen", return_value=FakeResp(200, {"status": "completed"})):
            self.assertEqual(self.client.check("r-1", "123456"), "ok")

    def test_check_wrong_code(self):
        with mock.patch("urllib.request.urlopen", side_effect=http_error(400, {"title": "Invalid Code"})):
            self.assertEqual(self.client.check("r-1", "000000"), "wrong")

    def test_check_expired_or_too_many(self):
        for code in (404, 410):
            with mock.patch("urllib.request.urlopen", side_effect=http_error(code, {"title": "x"})):
                self.assertEqual(self.client.check("r-1", "1"), "expired")

    def test_auth_failure_is_an_error_without_secrets(self):
        with mock.patch("urllib.request.urlopen", side_effect=http_error(401, {"title": "Unauthorized"})):
            with self.assertRaises(v.VerifyError) as e:
                self.client.start("a@hu-berlin.de")
        self.assertNotIn("secret", str(e.exception))
        self.assertEqual(e.exception.status, 502)

    def test_vonage_rate_limit(self):
        with mock.patch("urllib.request.urlopen", side_effect=http_error(429, {"title": "Too Many"})):
            with self.assertRaises(v.VerifyError) as e:
                self.client.start("a@hu-berlin.de")
        self.assertEqual(e.exception.status, 429)

    def test_concurrent_request_for_same_email(self):
        with mock.patch("urllib.request.urlopen", side_effect=http_error(409, {"title": "Conflict"})):
            with self.assertRaises(v.VerifyError) as e:
                self.client.start("a@hu-berlin.de")
        self.assertEqual(e.exception.status, 409)


if __name__ == "__main__":
    unittest.main()
