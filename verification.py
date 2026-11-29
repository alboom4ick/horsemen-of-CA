"""Educator verification for Deep Zoom (standard library only).

A professor or expert proves they control a work/institutional email address with a one-time code sent by
Vonage Verify v2 (email channel). Any work or institutional address is verified once its code is confirmed:
university domains (Hipo university-domains-list) show the university's name, other work domains show the domain;
free mail providers are refused.

The verifier record is the seed of a future user account: keep storage behind `Store` so it can move to a
database (GCP) without touching the endpoints.

Admin (optional): python3 verification.py pending | approve <id> [institution] | reject <id>  (reject revokes a badge)
"""
import base64
import hashlib
import json
import re
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
DOMAINS_FILE = HERE / "data" / "university_domains.json"
STORE_FILE = HERE / "deepzoom_data" / "verifications.json"
VERIFY_URL = "https://api.nexmo.com/v2/verify"
STATUSES = ("verified", "pending", "rejected")

EMAIL_RE = re.compile(r"^[a-z0-9._%+'-]+@([a-z0-9-]+(?:\.[a-z0-9-]+)+)$")
FREE_MAIL = {
    "gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "msn.com", "yahoo.com", "ymail.com",
    "icloud.com", "me.com", "mac.com", "aol.com", "proton.me", "protonmail.com", "pm.me", "gmx.de", "gmx.net",
    "gmx.com", "web.de", "t-online.de", "freenet.de", "posteo.de", "mailbox.org", "yandex.ru", "yandex.com",
    "mail.ru", "bk.ru", "inbox.ru", "list.ru", "qq.com", "163.com", "126.com", "zoho.com", "tutanota.com",
    "tuta.io", "fastmail.com", "hey.com", "mail.com", "seznam.cz", "wp.pl", "o2.pl", "libero.it", "orange.fr",
    "laposte.net", "free.fr", "naver.com", "daum.net", "rediffmail.com", "yahoo.co.uk", "yahoo.de", "hotmail.de",
    "outlook.de", "live.de",
}


class VerifyError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


# ------------------------------------------------------------------------------------------------ who qualifies
def load_domains(path=DOMAINS_FILE):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def classify(email, domains):
    """-> {"kind": "academic"|"work"|"rejected", "email", "domain", "institution", "reason"}"""
    out = {"kind": "rejected", "email": "", "domain": "", "institution": "", "reason": ""}
    if not isinstance(email, str):
        out["reason"] = "Enter your work or institutional email address."
        return out
    e = email.strip().lower()
    m = EMAIL_RE.match(e)
    if not m:
        out["reason"] = "Enter a valid work or institutional email address."
        return out
    host = m.group(1)
    out["email"] = e
    if host in FREE_MAIL:
        out.update(domain=host, reason="Personal email providers can't be verified. Use your work or institutional address.")
        return out
    labels = host.split(".")
    for i in range(len(labels) - 1):            # cs.tum.de -> tum.de; never a bare TLD
        cand = ".".join(labels[i:])
        if cand in domains:
            out.update(kind="academic", domain=cand, institution=domains[cand][0])
            return out
    out.update(kind="work", domain=host, institution=host)
    return out


# ------------------------------------------------------------------------------------------------ storage
def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


class Store:
    """Verifier records in one JSON file. Swap for a database later; keep these method names."""

    def __init__(self, path=STORE_FILE):
        self.path = Path(path)
        self.lock = threading.Lock()
        self.data = {"verifiers": {}, "codes": {}}
        if self.path.exists():
            self.data.update(json.loads(self.path.read_text(encoding="utf-8")))

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    @staticmethod
    def _public(rec):
        return {k: rec[k] for k in ("id", "domain", "institution", "status", "created", "updated")}

    def save_verified(self, email, domain, institution, status):
        """Creates or refreshes the record for this email; returns (public record, new token)."""
        if status not in STATUSES:
            raise ValueError(status)
        email, token, now = email.strip().lower(), secrets.token_urlsafe(32), time.time()
        with self.lock:
            rec = next((r for r in self.data["verifiers"].values() if r["email"] == email), None)
            if rec is None:
                rec = {"id": secrets.token_hex(8), "email": email, "created": now}
                self.data["verifiers"][rec["id"]] = rec
            keep = rec.get("status") == "verified" and status == "pending"   # an approved reviewer stays approved
            rec.update(domain=domain, updated=now, token_hash=_hash(token))
            if not keep:
                rec.update(status=status, institution=institution)
            self._save()
            return self._public(rec), token

    def by_token(self, token):
        if not isinstance(token, str) or not token:
            return None
        h = _hash(token)
        with self.lock:
            rec = next((r for r in self.data["verifiers"].values() if secrets.compare_digest(r.get("token_hash", ""), h)), None)
            return self._public(rec) if rec else None

    def pending(self):
        with self.lock:
            return [dict(self._public(r), email=r["email"]) for r in self.data["verifiers"].values() if r["status"] == "pending"]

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
            return self._public(rec)

    def allow_code(self, email, limit, now=None):
        """Records a code request; False when this email already asked `limit` times in the last hour."""
        now, key = time.time() if now is None else now, _hash(email.strip().lower())
        with self.lock:
            recent = [t for t in self.data["codes"].get(key, []) if now - t < 3600]
            if len(recent) >= limit:
                self.data["codes"][key] = recent
                return False
            self.data["codes"][key] = recent + [now]
            self._save()
            return True


# ------------------------------------------------------------------------------------------------ Vonage
class Vonage:
    """Vonage Verify v2 over HTTPS with Basic auth (API key + secret)."""

    def __init__(self, key, secret, brand="Deep Zoom", code_length=6, url=VERIFY_URL):
        self.auth = "Basic " + base64.b64encode(f"{key}:{secret}".encode()).decode()
        self.brand, self.code_length, self.url = brand[:16] or "Deep Zoom", int(code_length), url

    def _call(self, url, body):
        req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                     headers={"Authorization": self.auth, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if raw else {})
        except urllib.error.HTTPError as e:
            try:
                detail = json.loads(e.read() or b"{}")
            except ValueError:
                detail = {}
            return e.code, detail
        except Exception:   # network trouble: no detail that could carry headers
            raise VerifyError(504, "The verification service could not be reached. Try again in a minute.")

    def start(self, email):
        status, body = self._call(self.url, {"brand": self.brand, "code_length": self.code_length,
                                             "workflow": [{"channel": "email", "to": email}]})
        if status in (200, 202) and body.get("request_id"):
            return body["request_id"]
        if status == 409:
            raise VerifyError(409, "A code was already sent to this address. Enter it, or wait a few minutes and ask again.")
        if status == 429:
            raise VerifyError(429, "Too many codes requested. Wait a few minutes and try again.")
        if status == 422:
            raise VerifyError(400, "This email address can't receive a code. Check it and try again.")
        raise VerifyError(502, f"The verification service refused the request (status {status}).")

    def check(self, request_id, code):
        """-> "ok" | "wrong" | "expired" """
        status, _ = self._call(f"{self.url}/{request_id}", {"code": str(code).strip()})
        if status == 200:
            return "ok"
        if status == 400:
            return "wrong"
        if status in (404, 409, 410):
            return "expired"
        raise VerifyError(502, f"The verification service refused the check (status {status}).")


# ------------------------------------------------------------------------------------------------ admin CLI
def _cli(argv):
    store = Store()
    if argv[:1] == ["pending"]:
        rows = store.pending()
        for r in rows:
            print(f"{r['id']}  {r['email']:<40} {r['domain']}")
        print(f"{len(rows)} pending")
    elif argv[:1] in (["approve"], ["reject"]) and len(argv) >= 2:
        rec = store.set_status(argv[1], "verified" if argv[0] == "approve" else "rejected",
                               institution=" ".join(argv[2:]) or None)
        print(f"{rec['id']} -> {rec['status']} ({rec['institution']})")
    else:
        print(__doc__.strip().splitlines()[-1])
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(_cli(sys.argv[1:]))
