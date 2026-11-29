"""Contract tests for storage backends.

`BackendContract` is a mixin: a backend's test case inherits it together with unittest.TestCase and overrides
`make_backend(self)` to return a fresh, empty backend (register any cleanup with self.addCleanup). The GCP backend
reuses the mixin unchanged.
"""
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import storage

HOUR = 3600


def flow(title="t", subject="biology", depth=3, verified=True, institution="HU"):
    return {"title": title, "meta": {"subject": subject, "depth": depth},
            "author": {"verified": verified, "institution": institution if verified else ""},
            "levels": [{"svg": "a" * 64}]}


class BackendContract:
    def make_backend(self):
        raise NotImplementedError

    def setUp(self):
        self.b = self.make_backend()

    # ---------------------------------------------------------------------------------------- verifiers
    def test_token_round_trip(self):
        rec, token = self.b.save_verified("A.Weber@hu-berlin.de", "hu-berlin.de", "Humboldt Universität Berlin", "verified")
        self.assertEqual((rec["status"], rec["institution"], rec["domain"]), ("verified", "Humboldt Universität Berlin", "hu-berlin.de"))
        self.assertNotIn("email", rec)
        self.assertNotIn("token_hash", rec)
        self.assertEqual(set(rec), {"id", "domain", "institution", "status", "created", "updated"})
        self.assertEqual(self.b.by_token(token), rec)

    def test_unknown_token(self):
        self.assertIsNone(self.b.by_token("nope"))
        self.assertIsNone(self.b.by_token(None))
        self.assertIsNone(self.b.by_token(""))

    def test_reverify_keeps_record_and_every_device_token(self):
        r1, t1 = self.b.save_verified("a@hu-berlin.de", "hu-berlin.de", "HU", "verified")
        r2, t2 = self.b.save_verified("A@HU-berlin.de ", "hu-berlin.de", "HU", "verified")
        self.assertEqual(r1["id"], r2["id"])
        self.assertNotEqual(t1, t2)
        self.assertEqual(self.b.by_token(t1)["id"], r1["id"])   # device A keeps working after device B verified
        self.assertEqual(self.b.by_token(t2)["id"], r1["id"])

    def test_token_list_keeps_the_newest(self):
        tokens = [self.b.save_verified("a@hu-berlin.de", "hu-berlin.de", "HU", "verified")[1]
                  for _ in range(storage.MAX_TOKENS + 1)]
        self.assertIsNone(self.b.by_token(tokens[0]))
        for t in tokens[1:]:
            self.assertEqual(self.b.by_token(t)["status"], "verified")

    def test_rejected_stays_rejected_on_reverify(self):
        rec, t1 = self.b.save_verified("a@hu-berlin.de", "hu-berlin.de", "HU", "verified")
        self.b.set_status(rec["id"], "rejected")
        again, t2 = self.b.save_verified("a@hu-berlin.de", "hu-berlin.de", "HU", "verified")
        self.assertEqual((again["id"], again["status"]), (rec["id"], "rejected"))
        self.assertIsNone(t2)                                   # no new token for a revoked address
        self.assertEqual(self.b.by_token(t1)["status"], "rejected")

    def test_pending_then_set_status(self):
        rec, token = self.b.save_verified("dr@charite.de", "charite.de", "charite.de", "pending")
        pend = self.b.pending()
        self.assertEqual([r["id"] for r in pend], [rec["id"]])
        self.assertEqual(pend[0]["email"], "dr@charite.de")
        out = self.b.set_status(rec["id"], "verified", institution="Charité")
        self.assertEqual((out["status"], out["institution"]), ("verified", "Charité"))
        self.assertEqual((self.b.by_token(token)["status"], self.b.by_token(token)["institution"]), ("verified", "Charité"))
        self.assertEqual(self.b.pending(), [])
        self.assertEqual(self.b.set_status(rec["id"], "rejected")["institution"], "Charité")

    def test_set_status_errors(self):
        with self.assertRaises(KeyError):
            self.b.set_status("missing", "verified")
        rec, _ = self.b.save_verified("a@hu-berlin.de", "hu-berlin.de", "HU", "verified")
        with self.assertRaises(ValueError):
            self.b.set_status(rec["id"], "bogus")
        with self.assertRaises(ValueError):
            self.b.save_verified("a@hu-berlin.de", "hu-berlin.de", "HU", "bogus")

    def test_verified_stays_verified_when_resaved_pending(self):
        rec, _ = self.b.save_verified("a@hu-berlin.de", "hu-berlin.de", "HU", "verified")
        again, token = self.b.save_verified("a@hu-berlin.de", "hu-berlin.de", "other", "pending")
        self.assertEqual((again["status"], again["institution"]), ("verified", "HU"))
        self.assertEqual(self.b.by_token(token)["status"], "verified")

    def test_allow_code_hourly_window(self):
        for _ in range(3):
            self.assertTrue(self.b.allow_code("a@hu-berlin.de", limit=3, now=1000.0))
        self.assertFalse(self.b.allow_code("A@hu-berlin.de", limit=3, now=1500.0))
        self.assertTrue(self.b.allow_code("a@hu-berlin.de", limit=3, now=1000.0 + HOUR + 1))
        self.assertTrue(self.b.allow_code("b@hu-berlin.de", limit=3, now=1500.0))

    def test_allow_keyed_counter(self):
        for _ in range(2):
            self.assertTrue(self.b.allow("ip:1.2.3.4", 2, 60, now=1000.0))
        self.assertFalse(self.b.allow("ip:1.2.3.4", 2, 60, now=1030.0))
        self.assertTrue(self.b.allow("ip:5.6.7.8", 2, 60, now=1030.0))        # per key
        self.assertTrue(self.b.allow("ip:1.2.3.4", 2, 60, now=1061.0))        # its own window
        self.assertTrue(self.b.allow("day", 1, 86400, now=1000.0))
        self.assertFalse(self.b.allow("day", 1, 86400, now=1000.0 + 86399))
        self.assertTrue(self.b.allow("day", 1, 86400, now=1000.0 + 86401))

    def test_allow_code_shares_the_email_key(self):
        self.assertTrue(self.b.allow("a@hu-berlin.de", 1, HOUR, now=1000.0))
        self.assertFalse(self.b.allow_code("A@hu-berlin.de", limit=1, now=1001.0))

    # ---------------------------------------------------------------------------------------- verify requests
    def test_request_wrong_attempts(self):
        self.assertIsNone(self.b.count_wrong("r-9"))
        self.b.put_request("r-9", {"email": "a@hu-berlin.de"}, 900)
        self.assertEqual([self.b.count_wrong("r-9") for _ in range(3)], [1, 2, 3])
        self.assertEqual(self.b.take_request("r-9"), {"email": "a@hu-berlin.de"})   # data unchanged
        self.b.drop_request("r-9")
        self.assertIsNone(self.b.count_wrong("r-9"))

    def test_request_put_take_drop(self):
        data = {"email": "a@hu-berlin.de", "domain": "hu-berlin.de", "institution": "HU", "kind": "academic"}
        self.assertIsNone(self.b.take_request("r-1"))
        self.b.put_request("r-1", data, 900)
        self.assertEqual(self.b.take_request("r-1"), data)
        self.assertEqual(self.b.take_request("r-1"), data)      # take peeks; it does not delete
        self.b.drop_request("r-1")
        self.assertIsNone(self.b.take_request("r-1"))
        self.b.drop_request("r-1")                              # dropping twice is fine

    def test_request_expiry(self):
        with mock.patch("time.time", return_value=10_000.0):
            self.b.put_request("r-2", {"email": "x@y.de"}, 900)
        with mock.patch("time.time", return_value=10_000.0 + 899):
            self.assertEqual(self.b.take_request("r-2"), {"email": "x@y.de"})
        with mock.patch("time.time", return_value=10_000.0 + 901):
            self.assertIsNone(self.b.take_request("r-2"))

    # ---------------------------------------------------------------------------------------- flows
    def test_flow_crud(self):
        fid = self.b.create_flow(flow("first"))
        self.assertRegex(fid, r"^[a-z0-9]{10}$")
        got = self.b.get_flow(fid)
        self.assertEqual((got["id"], got["title"], got["meta"]["subject"]), (fid, "first", "biology"))
        self.assertIn("updated", got)
        self.assertIn("created", got)
        self.b.update_flow(fid, flow("second"))
        again = self.b.get_flow(fid)
        self.assertEqual((again["id"], again["title"], again["created"]), (fid, "second", got["created"]))
        self.assertGreaterEqual(again["updated"], got["updated"])
        self.b.delete_flow(fid)
        self.assertIsNone(self.b.get_flow(fid))
        self.b.delete_flow(fid)                                  # deleting twice is fine
        with self.assertRaises(KeyError):
            self.b.update_flow(fid, flow())

    def test_flow_ids_are_unique(self):
        ids = {self.b.create_flow(flow()) for _ in range(5)}
        self.assertEqual(len(ids), 5)

    def test_get_unknown_or_bad_flow_id(self):
        for bad in ("zzzzzzzzzz", "../../etc", "", None, "A" * 10):
            self.assertIsNone(self.b.get_flow(bad))

    def _seed(self):
        """Five flows created at increasing times; returns their ids oldest first."""
        specs = [("a", "biology", 3, True), ("b", "physics", 5, True), ("c", "biology", 5, False),
                 ("d", "biology", 5, True), ("e", "maths", 3, True)]
        ids = []
        for i, (title, subject, depth, verified) in enumerate(specs):
            with mock.patch("time.time", return_value=20_000.0 + i):
                ids.append(self.b.create_flow(flow(title, subject, depth, verified)))
        return ids

    def test_list_newest_first_verified_only(self):
        ids = self._seed()
        items, cursor = self.b.list_flows()
        self.assertEqual([x["title"] for x in items], ["e", "d", "b", "a"])
        self.assertEqual(items[0]["id"], ids[4])
        self.assertIsNone(cursor)
        everything, _ = self.b.list_flows(verified=False)
        self.assertEqual([x["title"] for x in everything], ["e", "d", "c", "b", "a"])

    def test_list_filters(self):
        self._seed()
        bio, _ = self.b.list_flows(subject="biology")
        self.assertEqual([x["title"] for x in bio], ["d", "a"])
        deep, _ = self.b.list_flows(depth=5)
        self.assertEqual([x["title"] for x in deep], ["d", "b"])
        both, _ = self.b.list_flows(subject="biology", depth=5)
        self.assertEqual([x["title"] for x in both], ["d"])
        none, cursor = self.b.list_flows(subject="chemistry")
        self.assertEqual((none, cursor), ([], None))

    def test_list_update_moves_flow_to_front(self):
        ids = self._seed()
        with mock.patch("time.time", return_value=30_000.0):
            self.b.update_flow(ids[0], flow("a2", "biology", 3, True))
        items, _ = self.b.list_flows()
        self.assertEqual([x["title"] for x in items], ["a2", "e", "d", "b"])

    def test_list_cursor_paging(self):
        self._seed()
        page1, c1 = self.b.list_flows(limit=2)
        self.assertEqual([x["title"] for x in page1], ["e", "d"])
        self.assertIsInstance(c1, str)
        page2, c2 = self.b.list_flows(limit=2, cursor=c1)
        self.assertEqual([x["title"] for x in page2], ["b", "a"])
        page3, c3 = self.b.list_flows(limit=2, cursor=c2) if c2 else ([], None)
        self.assertEqual((page3, c3), ([], None))

    def test_list_cursor_with_equal_timestamps(self):
        with mock.patch("time.time", return_value=40_000.0):
            ids = [self.b.create_flow(flow(str(i))) for i in range(5)]
        seen, cursor = [], None
        while True:
            items, cursor = self.b.list_flows(limit=2, cursor=cursor)
            seen += [x["id"] for x in items]
            if not cursor:
                break
        self.assertEqual(sorted(seen), sorted(ids))
        self.assertEqual(len(seen), 5)

    # ---------------------------------------------------------------------------------------- pictures
    def test_picture_round_trip_and_idempotent(self):
        sha = "ab" * 32
        self.assertIsNone(self.b.get_picture(sha))
        self.b.put_picture(sha, b"<svg/>")
        self.b.put_picture(sha, b"<svg/>")
        self.assertEqual(self.b.get_picture(sha), b"<svg/>")

    def test_picture_bad_sha(self):
        self.assertIsNone(self.b.get_picture("../x"))
        with self.assertRaises(ValueError):
            self.b.put_picture("../x", b"<svg/>")


class LocalBackendContract(BackendContract, unittest.TestCase):
    def make_backend(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        return storage.LocalBackend(self.dir)


class LocalBackendSpecifics(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)

    def test_loads_existing_verifications_json_unchanged(self):
        token = "tok-123"
        old = {"verifiers": {"abcd1234abcd1234": {
                   "id": "abcd1234abcd1234", "email": "a@hu-berlin.de", "created": 1.0, "updated": 2.0,
                   "domain": "hu-berlin.de", "token_hash": storage.hash_token(token), "status": "verified",
                   "institution": "Humboldt Universität Berlin"}},
               "codes": {storage.hash_token("a@hu-berlin.de"): [5000.0, 5001.0]}}
        (self.dir / "verifications.json").write_text(json.dumps(old), encoding="utf-8")
        b = storage.LocalBackend(self.dir)
        self.assertEqual(b.by_token(token)["institution"], "Humboldt Universität Berlin")
        self.assertFalse(b.allow_code("a@hu-berlin.de", limit=2, now=5100.0))
        self.assertTrue(b.allow_code("a@hu-berlin.de", limit=3, now=5100.0))
        _, new_token = b.save_verified("a@hu-berlin.de", "hu-berlin.de", "HU", "verified")   # old single token kept
        self.assertEqual(b.by_token(token)["id"], "abcd1234abcd1234")
        self.assertEqual(b.by_token(new_token)["id"], "abcd1234abcd1234")

    def test_files_on_disk(self):
        b = storage.LocalBackend(self.dir)
        _, token = b.save_verified("A@hu-berlin.de", "hu-berlin.de", "HU", "verified")
        raw = (self.dir / "verifications.json").read_text()
        self.assertIn('"a@hu-berlin.de"', raw)
        self.assertNotIn(token, raw)
        fid = b.create_flow(flow())
        self.assertTrue((self.dir / "flows" / f"{fid}.json").exists())
        b.put_picture("cd" * 32, b"<svg/>")
        self.assertEqual((self.dir / "pictures" / ("cd" * 32 + ".svg")).read_bytes(), b"<svg/>")
        self.assertEqual([p.name for p in self.dir.rglob("*.tmp")], [])

    def test_persists_across_instances(self):
        b = storage.LocalBackend(self.dir)
        rec, token = b.save_verified("a@hu-berlin.de", "hu-berlin.de", "HU", "verified")
        b.put_request("r-1", {"email": "a@hu-berlin.de"}, 900)
        fid = b.create_flow(flow("kept"))
        again = storage.LocalBackend(self.dir)
        self.assertEqual(again.by_token(token)["id"], rec["id"])
        self.assertEqual(again.take_request("r-1"), {"email": "a@hu-berlin.de"})
        self.assertEqual(again.get_flow(fid)["title"], "kept")

    def test_bad_cursor_is_value_error(self):
        b = storage.LocalBackend(self.dir)
        with self.assertRaises(ValueError):
            b.list_flows(cursor="not a cursor")


class GetBackend(unittest.TestCase):
    def setUp(self):
        storage.reset()
        self.addCleanup(storage.reset)

    def test_default_is_local_in_data_dir_and_cached(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"DATA_DIR": d}):
            os.environ.pop("STORAGE", None)
            b = storage.get()
            self.assertIsInstance(b, storage.LocalBackend)
            self.assertEqual(b.dir, Path(d))
            self.assertIs(storage.get(), b)
            storage.reset()
            self.assertIsNot(storage.get(), b)

    def test_gcp_without_module_is_a_clear_error(self):
        with mock.patch.dict(os.environ, {"STORAGE": "gcp"}), mock.patch.dict("sys.modules", {"storage_gcp": None}):
            with self.assertRaises(RuntimeError) as e:
                storage.get()
        self.assertIn("gcp", str(e.exception).lower())

    def test_unknown_storage(self):
        with mock.patch.dict(os.environ, {"STORAGE": "s3"}):
            with self.assertRaises(RuntimeError):
                storage.get()


if __name__ == "__main__":
    unittest.main()
