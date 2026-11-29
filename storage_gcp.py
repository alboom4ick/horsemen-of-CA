"""GCP storage backend: Firestore (Native) + Cloud Storage. Same interface and semantics as storage.LocalBackend.

Selected by `STORAGE=gcp` (storage.get() imports this module lazily); needs requirements-cloud.txt.
Env: GOOGLE_CLOUD_PROJECT, GCS_BUCKET, optional STORE_PREFIX (prepended to every collection id and object name).

Firestore collections (all prefixed):
  verifiers/<id>                 {id, email, created, updated, domain, token_hashes: [h, …], status, institution}
                                 (older records have one `token_hash`; by_token reads both)
  code_counts/<sha256(key)>      {times: [t, …]}           allow / allow_code run in a transaction
  verify_requests/<sha256(rid)>  {data: {...}, expires: t, wrong: n}  expired = absent; swept on put
  wonderflows/<flow id>          {body: JSON of the stored doc, created, updated,
                                  author: {verified: bool}, meta: {subject, depth}}   (index copies of the doc)
The flow itself is kept as a JSON string so any JSON shape survives (Firestore can't hold nested arrays);
`body` is exempt from indexing (deploy/firestore_indexes.sh, which also creates the gallery's composite indexes).
Bucket: <prefix>pictures/<sha>.svg, content type image/svg+xml, written once (if_generation_match=0).
Every time is Python's time.time(), never a server timestamp, so tests can pin the clock.
"""
import json
import os
import secrets
import threading
import time

from google.api_core import exceptions as gexc
from google.cloud import firestore
from google.cloud import storage as gcs
from google.cloud.firestore_v1.base_query import FieldFilter

import storage
from storage import CODE_WINDOW, FLOW_ID_RE, SHA_RE, STATUSES, hash_token, public, refresh_verifier

_CLIENTS = {}
_CLIENTS_LOCK = threading.Lock()


def _clients(project, bucket):
    with _CLIENTS_LOCK:
        key = (project, bucket)
        if key not in _CLIENTS:
            _CLIENTS[key] = (firestore.Client(project=project), gcs.Client(project=project).bucket(bucket))
        return _CLIENTS[key]


def _eq(field, value):
    return FieldFilter(field, "==", value)


class GcpBackend:
    def __init__(self, project=None, bucket=None, prefix=None):
        project = project or os.environ.get("GOOGLE_CLOUD_PROJECT", "").strip() or None
        bucket = bucket or os.environ.get("GCS_BUCKET", "").strip()
        if not bucket:
            raise RuntimeError("STORAGE=gcp needs GCS_BUCKET (and GOOGLE_CLOUD_PROJECT).")
        self.prefix = os.environ.get("STORE_PREFIX", "").strip() if prefix is None else prefix
        self.db, self.bucket = _clients(project, bucket)
        p = self.prefix
        self.verifiers = self.db.collection(f"{p}verifiers")
        self.codes = self.db.collection(f"{p}code_counts")
        self.requests = self.db.collection(f"{p}verify_requests")
        self.flows = self.db.collection(f"{p}wonderflows")

    # ---------------------------------------------------------------------------------------- verifiers
    def save_verified(self, email, domain, institution, status):
        if status not in STATUSES:
            raise ValueError(status)
        email, token, now = email.strip().lower(), secrets.token_urlsafe(32), time.time()
        query = self.verifiers.where(filter=_eq("email", email)).limit(1)

        @firestore.transactional
        def run(tx):
            snap = next(iter(tx.get(query)), None)
            if snap is None:
                rec = {"id": secrets.token_hex(8), "email": email, "created": now}
            else:
                rec = snap.to_dict()
            handed = refresh_verifier(rec, domain, institution, status, token, now)
            tx.set(self.verifiers.document(rec["id"]), rec)
            return rec, handed

        rec, handed = run(self.db.transaction())
        return public(rec), handed

    def by_token(self, token):
        if not isinstance(token, str) or not token:
            return None
        h = hash_token(token)
        for flt in (FieldFilter("token_hashes", "array_contains", h), _eq("token_hash", h)):   # list, then legacy field
            snap = next(iter(self.verifiers.where(filter=flt).limit(1).stream()), None)
            if snap:
                return public(snap.to_dict())
        return None

    def pending(self):
        return [dict(public(r), email=r["email"])
                for r in (s.to_dict() for s in self.verifiers.where(filter=_eq("status", "pending")).stream())]

    def set_status(self, vid, status, institution=None):
        if status not in STATUSES:
            raise ValueError(status)
        if not isinstance(vid, str) or not vid or "/" in vid:
            raise KeyError(vid)
        ref = self.verifiers.document(vid)

        @firestore.transactional
        def run(tx):
            snap = ref.get(transaction=tx)
            if not snap.exists:
                raise KeyError(vid)
            rec = snap.to_dict()
            rec["status"], rec["updated"] = status, time.time()
            if institution:
                rec["institution"] = institution
            tx.set(ref, rec)
            return rec

        return public(run(self.db.transaction()))

    def allow(self, key, limit, window_s, now=None):
        """Records one hit for `key`; False (nothing recorded) when it already has `limit` hits in the window."""
        now = time.time() if now is None else now
        ref = self.codes.document(hash_token(str(key)))

        @firestore.transactional
        def run(tx):
            snap = ref.get(transaction=tx)
            times = (snap.to_dict() or {}).get("times", []) if snap.exists else []
            recent = [t for t in times if now - t < window_s]
            if len(recent) >= limit:
                return False
            tx.set(ref, {"times": recent + [now]})
            return True

        return run(self.db.transaction())

    def allow_code(self, email, limit, now=None):
        """Records a code request; False when this email already asked `limit` times in the last hour."""
        return self.allow(email.strip().lower(), limit, CODE_WINDOW, now)

    # ---------------------------------------------------------------------------------------- verify requests
    def _request_ref(self, request_id):
        return self.requests.document(hash_token(str(request_id)))

    def put_request(self, request_id, data, ttl_s):
        now = time.time()
        stale = self.requests.where(filter=FieldFilter("expires", "<=", now)).limit(100).stream()
        batch = self.db.batch()
        for snap in stale:
            batch.delete(snap.reference)
        batch.set(self._request_ref(request_id), {"data": dict(data), "expires": now + ttl_s})
        batch.commit()

    def take_request(self, request_id):
        snap = self._request_ref(request_id).get()
        if not snap.exists:
            return None
        v = snap.to_dict()
        if v.get("expires", 0) <= time.time():
            return None
        return dict(v.get("data") or {})

    def count_wrong(self, request_id):
        ref = self._request_ref(request_id)

        @firestore.transactional
        def run(tx):
            snap = ref.get(transaction=tx)
            v = snap.to_dict() if snap.exists else None
            if not v or v.get("expires", 0) <= time.time():
                return None
            n = int(v.get("wrong", 0)) + 1
            tx.update(ref, {"wrong": n})
            return n

        return run(self.db.transaction())

    def drop_request(self, request_id):
        self._request_ref(request_id).delete()

    # ---------------------------------------------------------------------------------------- flows
    @staticmethod
    def _valid(fid):
        return isinstance(fid, str) and bool(FLOW_ID_RE.match(fid))

    @staticmethod
    def _record(stored):
        meta = stored.get("meta") if isinstance(stored.get("meta"), dict) else {}
        author = stored.get("author") if isinstance(stored.get("author"), dict) else {}
        return {"body": json.dumps(stored, ensure_ascii=False), "created": stored["created"],
                "updated": stored["updated"], "author": {"verified": bool(author.get("verified"))},
                "meta": {"subject": meta.get("subject"), "depth": meta.get("depth")}}

    def create_flow(self, doc):
        now = time.time()
        while True:
            fid = storage.new_flow_id()
            try:
                self.flows.document(fid).create(self._record({**doc, "id": fid, "created": now, "updated": now}))
                return fid
            except gexc.AlreadyExists:
                continue

    def get_flow(self, fid):
        if not self._valid(fid):
            return None
        snap = self.flows.document(fid).get()
        return json.loads(snap.get("body")) if snap.exists else None

    def update_flow(self, fid, doc):
        if not self._valid(fid):
            raise KeyError(fid)
        ref = self.flows.document(fid)

        @firestore.transactional
        def run(tx):
            snap = ref.get(transaction=tx)
            if not snap.exists:
                raise KeyError(fid)
            tx.set(ref, self._record({**doc, "id": fid, "created": snap.get("created"), "updated": time.time()}))

        run(self.db.transaction())

    def delete_flow(self, fid):
        if self._valid(fid):
            self.flows.document(fid).delete()

    def list_flows(self, verified=True, subject=None, depth=None, limit=24, cursor=None):
        after = storage.decode_cursor(cursor) if cursor else None
        limit = max(0, int(limit))
        if limit == 0:
            return [], None
        q = self.flows
        if verified:
            q = q.where(filter=_eq("author.verified", True))
        if subject is not None:
            q = q.where(filter=_eq("meta.subject", subject))
        if depth is not None:
            q = q.where(filter=_eq("meta.depth", depth))
        q = q.order_by("updated", direction=firestore.Query.DESCENDING) \
             .order_by("__name__", direction=firestore.Query.DESCENDING)
        if after:
            q = q.start_after({"updated": after[0], "__name__": after[1]})
        docs = [json.loads(s.get("body")) for s in q.limit(limit + 1).stream()]
        page = docs[:limit]
        return page, (storage.encode_cursor(page[-1]) if len(docs) > limit else None)

    # ---------------------------------------------------------------------------------------- pictures
    def _blob(self, sha):
        return self.bucket.blob(f"{self.prefix}pictures/{sha}.svg")

    def put_picture(self, sha, svg_bytes):
        if not isinstance(sha, str) or not SHA_RE.match(sha):
            raise ValueError("bad picture hash")
        try:
            self._blob(sha).upload_from_string(bytes(svg_bytes), content_type="image/svg+xml", if_generation_match=0)
        except gexc.PreconditionFailed:
            pass                                   # already stored: same hash, same bytes

    def get_picture(self, sha):
        if not isinstance(sha, str) or not SHA_RE.match(sha):
            return None
        try:
            return self._blob(sha).download_as_bytes()
        except gexc.NotFound:
            return None

    # ---------------------------------------------------------------------------------------- tests only
    def wipe(self):
        """Deletes everything under this backend's prefix. Refuses unless the prefix starts with "test_"."""
        if not self.prefix.startswith("test_"):
            raise RuntimeError("wipe() is only for a test_ prefix")
        for coll in (self.verifiers, self.codes, self.requests, self.flows):
            batch, n = self.db.batch(), 0
            for ref in coll.list_documents():
                batch.delete(ref)
                n += 1
                if n % 400 == 0:
                    batch.commit()
                    batch = self.db.batch()
            if n % 400:
                batch.commit()
        for blob in self.bucket.client.list_blobs(self.bucket, prefix=f"{self.prefix}pictures/"):
            blob.delete()
