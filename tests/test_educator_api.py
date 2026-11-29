import tempfile
import unittest
from pathlib import Path
from unittest import mock

import deepzoom
import storage


class FakeVonage:
    def __init__(self):
        self.sent, self.results = [], {}

    def start(self, email):
        self.sent.append(email)
        return f"req-{len(self.sent)}"

    def check(self, request_id, code):
        return self.results.get((request_id, code), "wrong")


class EducatorApi(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.fake = FakeVonage()
        self.ctx = {"store": storage.LocalBackend(Path(self.dir.name)), "client": self.fake,
                    "domains": {"hu-berlin.de": ["Humboldt Universität Berlin", "DE"]}, "limit": 3}
        self.patch = mock.patch.object(deepzoom, "educator_ctx", return_value=self.ctx)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.dir.cleanup()

    def start(self, email, ip="203.0.113.1"):
        return deepzoom.api_educator_start({"email": email}, ip)

    def status(self, fn, *a):
        with self.assertRaises(deepzoom.ApiError) as e:
            fn(*a)
        return e.exception.status, str(e.exception)

    def test_university_email_gets_verified(self):
        r = self.start("A.Weber@hu-berlin.de")
        self.assertEqual((r["kind"], r["institution"]), ("academic", "Humboldt Universität Berlin"))
        self.assertEqual(self.fake.sent, ["a.weber@hu-berlin.de"])
        self.assertNotIn("email", r)
        self.fake.results[(r["request"], "123456")] = "ok"
        done = deepzoom.api_educator_check({"request": r["request"], "code": "123456"})
        self.assertEqual((done["status"], done["institution"]), ("verified", "Humboldt Universität Berlin"))
        me = deepzoom.api_educator_me({"token": done["token"]})
        self.assertEqual(me, {"status": "verified", "institution": "Humboldt Universität Berlin"})

    def test_work_domain_is_verified_at_once(self):
        r = self.start("dr@charite.de")
        self.assertEqual((r["kind"], r["institution"]), ("work", "charite.de"))
        self.fake.results[(r["request"], "1")] = "ok"
        done = deepzoom.api_educator_check({"request": r["request"], "code": "1"})
        self.assertEqual((done["status"], done["institution"]), ("verified", "charite.de"))

    def test_earlier_pending_record_is_verified_on_next_code(self):
        store = deepzoom.educator_ctx()["store"]
        store.save_verified("dr@charite.de", "charite.de", "charite.de", "pending")   # from the review era
        r = self.start("dr@charite.de")
        self.fake.results[(r["request"], "1")] = "ok"
        done = deepzoom.api_educator_check({"request": r["request"], "code": "1"})
        self.assertEqual(done["status"], "verified")

    def test_free_mail_refused_without_sending(self):
        with self.assertRaises(deepzoom.ApiError) as e:
            self.start("someone@gmail.com")
        self.assertEqual(e.exception.status, 400)
        self.assertEqual(self.fake.sent, [])

    def test_wrong_code_keeps_request_open(self):
        r = self.start("a@hu-berlin.de")
        with self.assertRaises(deepzoom.ApiError) as e:
            deepzoom.api_educator_check({"request": r["request"], "code": "000000"})
        self.assertEqual(e.exception.status, 400)
        self.fake.results[(r["request"], "123456")] = "ok"
        self.assertEqual(deepzoom.api_educator_check({"request": r["request"], "code": "123456"})["status"], "verified")

    def test_expired_code(self):
        r = self.start("a@hu-berlin.de")
        self.fake.results[(r["request"], "1")] = "expired"
        with self.assertRaises(deepzoom.ApiError) as e:
            deepzoom.api_educator_check({"request": r["request"], "code": "1"})
        self.assertEqual(e.exception.status, 410)

    def test_unknown_request_is_rejected(self):
        with self.assertRaises(deepzoom.ApiError) as e:
            deepzoom.api_educator_check({"request": "made-up", "code": "1"})
        self.assertEqual(e.exception.status, 410)

    def test_request_cannot_be_reused_after_success(self):
        r = self.start("a@hu-berlin.de")
        self.fake.results[(r["request"], "1")] = "ok"
        deepzoom.api_educator_check({"request": r["request"], "code": "1"})
        with self.assertRaises(deepzoom.ApiError):
            deepzoom.api_educator_check({"request": r["request"], "code": "1"})

    def test_pending_request_lives_in_storage(self):
        r = self.start("A@hu-berlin.de")
        self.assertEqual(self.ctx["store"].take_request(r["request"])["email"], "a@hu-berlin.de")
        self.ctx["store"] = storage.LocalBackend(Path(self.dir.name))   # another server instance, same data
        self.fake.results[(r["request"], "1")] = "ok"
        self.assertEqual(deepzoom.api_educator_check({"request": r["request"], "code": "1"})["status"], "verified")
        self.assertIsNone(self.ctx["store"].take_request(r["request"]))

    def test_request_expires_after_ttl(self):
        with mock.patch("time.time", return_value=50_000.0):
            r = self.start("a@hu-berlin.de")
        self.fake.results[(r["request"], "1")] = "ok"
        with mock.patch("time.time", return_value=50_000.0 + deepzoom.PENDING_TTL + 1):
            with self.assertRaises(deepzoom.ApiError) as e:
                deepzoom.api_educator_check({"request": r["request"], "code": "1"})
        self.assertEqual(e.exception.status, 410)

    def test_rate_limit(self):
        for _ in range(3):
            self.start("a@hu-berlin.de")
        with self.assertRaises(deepzoom.ApiError) as e:
            self.start("a@hu-berlin.de")
        self.assertEqual(e.exception.status, 429)
        self.assertEqual(len(self.fake.sent), 3)

    def test_limit_per_client_ip(self):
        for i in range(5):
            self.start(f"u{i}@hu-berlin.de")
        st, msg = self.status(self.start, "u9@hu-berlin.de")
        self.assertEqual(st, 429)
        self.assertEqual(len(self.fake.sent), 5)
        self.start("u9@hu-berlin.de", ip="198.51.100.7")                   # another client is fine
        self.assertEqual(len(self.fake.sent), 6)

    def test_ip_limit_is_kept_in_storage(self):
        for i in range(5):
            self.start(f"u{i}@hu-berlin.de")
        self.ctx["store"] = storage.LocalBackend(Path(self.dir.name))     # another instance, same data
        self.assertEqual(self.status(self.start, "u9@hu-berlin.de")[0], 429)

    def test_plus_addressing_shares_the_mailbox_allowance(self):
        for i in range(3):
            self.start(f"victim+{i}@hu-berlin.de", ip=f"198.51.100.{i}")
        st, _ = self.status(self.start, "Victim+x@HU-berlin.de", "198.51.100.50")
        self.assertEqual(st, 429)
        self.assertEqual(len(self.fake.sent), 3)

    def test_limit_per_domain(self):
        for i in range(20):
            self.start(f"p{i}@hu-berlin.de", ip=f"198.51.100.{i}")
        self.assertEqual(self.status(self.start, "p99@hu-berlin.de", "198.51.100.99")[0], 429)
        self.start("dr@charite.de", ip="198.51.100.98")                    # other domains are fine
        self.assertEqual(len(self.fake.sent), 21)

    def test_global_daily_cap_is_503(self):
        self.ctx["per_day"] = 2
        self.start("a@hu-berlin.de", ip="198.51.100.1")
        self.start("dr@charite.de", ip="198.51.100.2")
        st, msg = self.status(self.start, "x@tum.de", "198.51.100.3")
        self.assertEqual(st, 503)
        self.assertEqual(len(self.fake.sent), 2)

    def test_daily_cap_from_env(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(deepzoom.os.environ, {
                "VONAGE_API_KEY": "k", "VONAGE_API_SECRET": "s", "STORAGE": "local", "DATA_DIR": d,
                "VERIFY_MAX_PER_DAY": "7"}):
            self.patch.stop()
            storage.reset()
            deepzoom.EDUCATOR.clear()
            try:
                ctx = deepzoom.educator_ctx()
                self.assertEqual((ctx["per_day"], ctx["per_ip"], ctx["per_domain"], ctx["limit"]), (7, 5, 20, 3))
            finally:
                deepzoom.EDUCATOR.clear()
                storage.reset()
                self.patch.start()

    def test_mailbox_normalisation(self):
        self.assertEqual(deepzoom.mailbox("Victim+tag@HU-Berlin.de"), "victim@hu-berlin.de")
        self.assertEqual(deepzoom.mailbox("a.b@hu-berlin.de"), "a.b@hu-berlin.de")

    def test_rejected_address_is_not_verified_again(self):
        r = self.start("dr@charite.de")
        self.fake.results[(r["request"], "1")] = "ok"
        done = deepzoom.api_educator_check({"request": r["request"], "code": "1"})
        rec = self.ctx["store"].by_token(done["token"])
        self.ctx["store"].set_status(rec["id"], "rejected")                 # admin revoked the badge
        r = self.start("dr@charite.de")
        self.fake.results[(r["request"], "2")] = "ok"
        st, msg = self.status(deepzoom.api_educator_check, {"request": r["request"], "code": "2"})
        self.assertEqual((st, msg), (403, "This address can't be verified."))
        self.assertEqual(self.ctx["store"].by_token(done["token"])["status"], "rejected")

    def test_too_many_wrong_codes_drop_the_request(self):
        r = self.start("a@hu-berlin.de")
        for _ in range(4):
            self.assertEqual(self.status(deepzoom.api_educator_check, {"request": r["request"], "code": "0"})[0], 400)
        st, msg = self.status(deepzoom.api_educator_check, {"request": r["request"], "code": "0"})
        self.assertEqual((st, msg), (410, "Too many wrong codes, ask for a new one"))
        self.fake.results[(r["request"], "123456")] = "ok"                 # even the right code is too late now
        self.assertEqual(self.status(deepzoom.api_educator_check, {"request": r["request"], "code": "123456"})[0], 410)

    def test_me_with_unknown_token(self):
        with self.assertRaises(deepzoom.ApiError) as e:
            deepzoom.api_educator_me({"token": "nope"})
        self.assertEqual(e.exception.status, 404)

    def test_routes_registered(self):
        for p in ("/api/educator/start", "/api/educator/check", "/api/educator/me"):
            self.assertIn(p, deepzoom.ROUTES)
        self.assertIn(deepzoom.api_educator_start, deepzoom.WITH_IP)   # the server passes the client address
        self.assertIs(deepzoom.ROUTES["/api/verify"], deepzoom.api_verify)   # picture fact-check untouched


class ContextUsesStorage(unittest.TestCase):
    def test_store_is_the_storage_backend(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(deepzoom.os.environ, {
                "VONAGE_API_KEY": "k", "VONAGE_API_SECRET": "s", "STORAGE": "local", "DATA_DIR": d}):
            storage.reset()
            deepzoom.EDUCATOR.clear()
            try:
                ctx = deepzoom.educator_ctx()
                self.assertIs(ctx["store"], storage.get())
                self.assertNotIn("pending", ctx)
            finally:
                deepzoom.EDUCATOR.clear()
                storage.reset()


class NotConfigured(unittest.TestCase):
    def test_missing_keys_give_503(self):
        with mock.patch.dict(deepzoom.os.environ, {"VONAGE_API_KEY": "", "VONAGE_API_SECRET": ""}):
            deepzoom.EDUCATOR.clear()
            with self.assertRaises(deepzoom.ApiError) as e:
                deepzoom.api_educator_start({"email": "a@hu-berlin.de"})
            deepzoom.EDUCATOR.clear()
        self.assertEqual(e.exception.status, 503)


if __name__ == "__main__":
    unittest.main()
