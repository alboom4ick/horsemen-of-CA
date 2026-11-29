"""The storage contract against the real GCP backend (Firestore + Cloud Storage).

Runs only with RUN_GCP_TESTS=1, GOOGLE_CLOUD_PROJECT and GCS_BUCKET set, and the google-cloud packages installed
(`.venv/bin/pip install -r requirements-cloud.txt`); otherwise every test skips. Uses the fixed STORE_PREFIX "test_"
(composite indexes are per collection id, see deploy/firestore_indexes.sh) and empties the test_* collections and
test_pictures/ objects before and after each test. Never touches unprefixed (production) data.
"""
import os
import time
import types
import unittest
from unittest import mock

from tests.test_storage_contract import BackendContract

PREFIX = "test_"
SKIP = None
if os.environ.get("RUN_GCP_TESTS") != "1":
    SKIP = "set RUN_GCP_TESTS=1 (with GOOGLE_CLOUD_PROJECT and GCS_BUCKET) to run the GCP contract tests"
elif not (os.environ.get("GOOGLE_CLOUD_PROJECT") and os.environ.get("GCS_BUCKET")):
    SKIP = "GOOGLE_CLOUD_PROJECT and GCS_BUCKET are required"
else:
    try:
        import storage_gcp
    except ImportError as e:  # packages missing
        SKIP = f"google-cloud packages not installed ({e})"


def real_clock_for_grpc(case):
    """The contract mixin patches time.time globally to pin created/updated/expires. grpc computes each RPC's
    absolute deadline from time.time(), so a pinned 1970 clock makes every call DeadlineExceeded. Give grpc's
    Python layer its own copy of the time module (the real functions) for the duration of the test."""
    import grpc._channel
    import grpc._common
    shim = types.ModuleType("time")
    shim.__dict__.update(time.__dict__)
    for mod in (grpc._channel, grpc._common):
        patcher = mock.patch.object(mod, "time", shim)
        patcher.start()
        case.addCleanup(patcher.stop)


def wipe(backend):
    assert backend.prefix == PREFIX
    backend.wipe()


@unittest.skipIf(SKIP, SKIP or "")
class GcpBackendContract(BackendContract, unittest.TestCase):
    def make_backend(self):
        real_clock_for_grpc(self)
        b = storage_gcp.GcpBackend(prefix=PREFIX)
        wipe(b)
        self.addCleanup(wipe, b)
        return b


@unittest.skipIf(SKIP, SKIP or "")
class GcpBackendSpecifics(unittest.TestCase):
    def setUp(self):
        self.b = storage_gcp.GcpBackend(prefix=PREFIX)
        wipe(self.b)
        self.addCleanup(wipe, self.b)

    def test_bad_cursor_is_value_error(self):
        with self.assertRaises(ValueError):
            self.b.list_flows(cursor="not a cursor")

    def test_nested_lists_survive(self):
        doc = {"title": "n", "meta": {"subject": "biology", "depth": "deep"}, "author": {"verified": True},
               "nodes": [[1, 2], [3, [4]]], "order": [], "messages": [{"a": None}]}
        fid = self.b.create_flow(doc)
        got = self.b.get_flow(fid)
        self.assertEqual({k: got[k] for k in doc}, doc)
        self.assertEqual(set(got) - set(doc), {"id", "created", "updated"})

    def test_legacy_single_token_hash_still_works(self):
        import storage
        self.b.verifiers.document("legacy0000000001").set({
            "id": "legacy0000000001", "email": "old@hu-berlin.de", "created": 1.0, "updated": 2.0,
            "domain": "hu-berlin.de", "token_hash": storage.hash_token("old-token"), "status": "verified",
            "institution": "HU"})
        self.assertEqual(self.b.by_token("old-token")["id"], "legacy0000000001")
        _, new_token = self.b.save_verified("old@hu-berlin.de", "hu-berlin.de", "HU", "verified")
        self.assertEqual(self.b.by_token("old-token")["id"], "legacy0000000001")
        self.assertEqual(self.b.by_token(new_token)["id"], "legacy0000000001")

    def test_picture_content_type(self):
        sha = "cd" * 32
        self.b.put_picture(sha, b"<svg/>")
        blob = self.b.bucket.get_blob(f"{PREFIX}pictures/{sha}.svg")
        self.assertEqual(blob.content_type, "image/svg+xml")


if __name__ == "__main__":
    unittest.main()
