"""Storage for Deep Zoom / wonderflow (standard library only).

One interface, two backends chosen by env `STORAGE`:
  local (default)  JSON/SVG files under `DATA_DIR` (default `deepzoom_data/` next to this file)
  gcp              Firestore + Cloud Storage, in module `storage_gcp` (imported lazily; needs google-cloud packages)

`get()` returns the process-wide backend; `reset()` forgets it (tests).

Backend methods (every backend implements all of them with the same semantics):
  verifiers   save_verified(email, domain, institution, status) -> (public_record, token | None)
                  adds a token (each device keeps its own; the newest MAX_TOKENS stay valid). A "rejected" record
                  stays rejected and gets no token (None); a "verified" one stays verified when re-saved "pending".
              by_token(token) -> public_record | None
              pending() -> [public_record + email]
              set_status(id, status, institution=None) -> public_record      (KeyError, ValueError)
  counters    allow(key, limit, window_s, now=None) -> bool   records one hit unless `key` already has `limit` hits
                  in the last window_s seconds (keys are stored hashed; several instances agree)
              allow_code(email, limit, now=None) -> bool      = allow(normalised email, limit, CODE_WINDOW)
  requests    put_request(request_id, data, ttl_s); take_request(request_id) -> dict | None (peek; expired = absent)
              count_wrong(request_id) -> int | None           one more wrong code; the new count (None: no request)
              drop_request(request_id)
  flows       create_flow(doc) -> id; get_flow(id) -> doc | None; update_flow(id, doc) (KeyError when missing)
              delete_flow(id); list_flows(verified=True, subject=None, depth=None, limit=24, cursor=None)
              -> (docs newest first by "updated", next_cursor | None)
              Stored docs carry "id", "created" (kept on update) and "updated" (set by the backend on every write).
  pictures    put_picture(sha, svg_bytes) (idempotent); get_picture(sha) -> bytes | None
"""
import base64
import hashlib
import importlib
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_DIR = HERE / "deepzoom_data"
STATUSES = ("verified", "pending", "rejected")
PUBLIC_FIELDS = ("id", "domain", "institution", "status", "created", "updated")
FLOW_ID_RE = re.compile(r"^[a-z0-9]{10}$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
ID_ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789"
CODE_WINDOW = 3600
MAX_TOKENS = 10            # device tokens kept per verifier (newest win)


def hash_token(value):
    return hashlib.sha256(value.encode()).hexdigest()


def new_flow_id():
    return "".join(secrets.choice(ID_ALPHABET) for _ in range(10))


def public(rec):
    return {k: rec[k] for k in PUBLIC_FIELDS}


def encode_cursor(doc):
    raw = json.dumps([doc["updated"], doc["id"]]).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor):
    """-> (updated, id); ValueError for anything that isn't a cursor this module made."""
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        updated, fid = json.loads(raw)
        if not isinstance(updated, (int, float)) or not isinstance(fid, str):
            raise ValueError
        return float(updated), fid
    except Exception:
        raise ValueError("bad cursor")


def token_hashes(rec):
    """The record's token hashes, oldest first (records from before the list kept one `token_hash`)."""
    hashes = list(rec.get("token_hashes") or [])
    if rec.get("token_hash") and rec["token_hash"] not in hashes:
        hashes.insert(0, rec["token_hash"])
    return hashes


def refresh_verifier(rec, domain, institution, status, token, now):
    """Applies one confirmed code to `rec` in place; -> the token to hand out (None for a rejected record)."""
    rec.update(domain=domain, updated=now)
    if rec.get("status") == "rejected":                # revoked by an admin: a new code doesn't undo that
        return None
    if not (rec.get("status") == "verified" and status == "pending"):   # an approved reviewer stays approved
        rec.update(status=status, institution=institution)
    rec["token_hashes"] = (token_hashes(rec) + [hash_token(token)])[-MAX_TOKENS:]
    rec.pop("token_hash", None)
    return token


def flow_matches(doc, verified, subject, depth):
    meta = doc.get("meta") or {}
    if verified and not (doc.get("author") or {}).get("verified"):
        return False
    if subject is not None and meta.get("subject") != subject:
        return False
    if depth is not None and meta.get("depth") != depth:
        return False
    return True


class LocalBackend:
    """Everything under one directory:
    verifications.json  {"verifiers": {id: record}, "codes": {sha256(key): [times]}}   (older files load unchanged)
    requests.json       {request_id: {"data": {...}, "expires": t, "wrong": n}}
    flows/<id>.json, pictures/<sha>.svg
    One process at a time (a threading.Lock, atomic tmp+replace writes); the GCP backend is for several instances.
    """

    def __init__(self, data_dir=DEFAULT_DIR, verifications=None):
        self.dir = Path(data_dir)
        self.vpath = Path(verifications) if verifications else self.dir / "verifications.json"
        self.rpath = self.dir / "requests.json"
        self.flows_dir, self.pics_dir = self.dir / "flows", self.dir / "pictures"
        self.lock = threading.RLock()
        self.data = {"verifiers": {}, "codes": {}}
        if self.vpath.exists():
            self.data.update(json.loads(self.vpath.read_text(encoding="utf-8")))
        self.requests = json.loads(self.rpath.read_text(encoding="utf-8")) if self.rpath.exists() else {}

    # ---------------------------------------------------------------------------------------- files
    @staticmethod
    def _write(path, payload):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{secrets.token_hex(4)}.tmp")
        if isinstance(payload, bytes):
            tmp.write_bytes(payload)
        else:
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)

    def _save(self):
        self._write(self.vpath, self.data)

    # ---------------------------------------------------------------------------------------- verifiers
    def save_verified(self, email, domain, institution, status):
        """Creates or refreshes the record for this email; returns (public record, new token | None)."""
        if status not in STATUSES:
            raise ValueError(status)
        email, token, now = email.strip().lower(), secrets.token_urlsafe(32), time.time()
        with self.lock:
            rec = next((r for r in self.data["verifiers"].values() if r["email"] == email), None)
            if rec is None:
                rec = {"id": secrets.token_hex(8), "email": email, "created": now}
                self.data["verifiers"][rec["id"]] = rec
            token = refresh_verifier(rec, domain, institution, status, token, now)
            self._save()
            return public(rec), token

    def by_token(self, token):
        if not isinstance(token, str) or not token:
            return None
        h = hash_token(token)
        with self.lock:
            rec = next((r for r in self.data["verifiers"].values()
                        if any(secrets.compare_digest(x, h) for x in token_hashes(r))), None)
            return public(rec) if rec else None

    def pending(self):
        with self.lock:
            return [dict(public(r), email=r["email"]) for r in self.data["verifiers"].values() if r["status"] == "pending"]

    def set_status(self, vid, status, institution=None):
        if status not in STATUSES:
            raise ValueError(status)
        with self.lock:
            rec = self.data["verifiers"].get(vid)
            if rec is None:
                raise KeyError(vid)
            rec["status"], rec["updated"] = status, time.time()
            if institution:
                rec["institution"] = institution
            self._save()
            return public(rec)

    def allow(self, key, limit, window_s, now=None):
        """Records one hit for `key`; False (nothing recorded) when it already has `limit` hits in the window."""
        now, h = time.time() if now is None else now, hash_token(str(key))
        with self.lock:
            codes = self.data["codes"]
            for k in [k for k, v in codes.items() if not v or now - max(v) >= 86400]:
                del codes[k]                     # forget keys idle for a day (the longest window in use)
            recent = [t for t in codes.get(h, []) if now - t < window_s]
            if len(recent) >= limit:
                codes[h] = recent
                return False
            codes[h] = recent + [now]
            self._save()
            return True

    def allow_code(self, email, limit, now=None):
        """Records a code request; False when this email already asked `limit` times in the last hour."""
        return self.allow(email.strip().lower(), limit, CODE_WINDOW, now)

    # ---------------------------------------------------------------------------------------- verify requests
    def put_request(self, request_id, data, ttl_s):
        now = time.time()
        with self.lock:
            for rid in [r for r, v in self.requests.items() if v["expires"] <= now]:
                del self.requests[rid]
            self.requests[str(request_id)] = {"data": dict(data), "expires": now + ttl_s}
            self._write(self.rpath, self.requests)

    def take_request(self, request_id):
        with self.lock:
            v = self.requests.get(str(request_id))
            if not v or v["expires"] <= time.time():
                return None
            return dict(v["data"])

    def count_wrong(self, request_id):
        with self.lock:
            v = self.requests.get(str(request_id))
            if not v or v["expires"] <= time.time():
                return None
            v["wrong"] = int(v.get("wrong", 0)) + 1
            self._write(self.rpath, self.requests)
            return v["wrong"]

    def drop_request(self, request_id):
        with self.lock:
            if self.requests.pop(str(request_id), None) is not None:
                self._write(self.rpath, self.requests)

    # ---------------------------------------------------------------------------------------- flows
    def _flow_path(self, fid):
        return self.flows_dir / f"{fid}.json" if isinstance(fid, str) and FLOW_ID_RE.match(fid) else None

    def create_flow(self, doc):
        now = time.time()
        with self.lock:
            while True:
                fid = new_flow_id()
                path = self._flow_path(fid)
                if not path.exists():
                    break
            self._write(path, {**doc, "id": fid, "created": now, "updated": now})
            return fid

    def get_flow(self, fid):
        path = self._flow_path(fid)
        if path is None:
            return None
        with self.lock:
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return None

    def update_flow(self, fid, doc):
        with self.lock:
            old = self.get_flow(fid)
            if old is None:
                raise KeyError(fid)
            self._write(self._flow_path(fid), {**doc, "id": fid, "created": old["created"], "updated": time.time()})

    def delete_flow(self, fid):
        path = self._flow_path(fid)
        if path is None:
            return
        with self.lock:
            path.unlink(missing_ok=True)

    def list_flows(self, verified=True, subject=None, depth=None, limit=24, cursor=None):
        after = decode_cursor(cursor) if cursor else None
        with self.lock:
            docs = []
            for p in self.flows_dir.glob("*.json") if self.flows_dir.exists() else ():
                try:
                    docs.append(json.loads(p.read_text(encoding="utf-8")))
                except (OSError, ValueError):
                    continue
        docs = [d for d in docs if flow_matches(d, verified, subject, depth)]
        docs.sort(key=lambda d: (d["updated"], d["id"]), reverse=True)
        if after:
            docs = [d for d in docs if (d["updated"], d["id"]) < after]
        page = docs[:max(0, int(limit))]
        return page, (encode_cursor(page[-1]) if page and len(docs) > len(page) else None)

    # ---------------------------------------------------------------------------------------- pictures
    def put_picture(self, sha, svg_bytes):
        if not isinstance(sha, str) or not SHA_RE.match(sha):
            raise ValueError("bad picture hash")
        path = self.pics_dir / f"{sha}.svg"
        with self.lock:
            if not path.exists():
                self._write(path, bytes(svg_bytes))

    def get_picture(self, sha):
        if not isinstance(sha, str) or not SHA_RE.match(sha):
            return None
        try:
            return (self.pics_dir / f"{sha}.svg").read_bytes()
        except FileNotFoundError:
            return None


# -------------------------------------------------------------------------------------------- selection
_BACKEND = None
_LOCK = threading.Lock()


def _make():
    kind = os.environ.get("STORAGE", "local").strip().lower() or "local"
    if kind == "local":
        return LocalBackend(os.environ.get("DATA_DIR", "").strip() or DEFAULT_DIR)
    if kind == "gcp":
        try:
            mod = importlib.import_module("storage_gcp")
        except ImportError as e:
            raise RuntimeError(f"STORAGE=gcp needs module storage_gcp and the google-cloud packages ({e}).")
        return mod.GcpBackend()
    raise RuntimeError(f"Unknown STORAGE={kind!r}; use 'local' or 'gcp'.")


def get():
    global _BACKEND
    with _LOCK:
        if _BACKEND is None:
            _BACKEND = _make()
        return _BACKEND


def reset():
    global _BACKEND
    with _LOCK:
        _BACKEND = None
