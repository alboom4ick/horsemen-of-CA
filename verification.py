"""Educator verification for Deep Zoom (standard library only).

A professor or expert proves they control a work/institutional email address with a one-time code sent by
Vonage Verify v2 (email channel). Any work or institutional address is verified once its code is confirmed:
university domains (Hipo university-domains-list) show the university's name, other work domains show the domain;
free mail providers are refused.

The verifier record is the seed of a future user account. Records, pending code requests and hourly code counts
live in the storage backend (`storage.get()`: local files or GCP), so several server instances agree.

Admin (optional): python3 verification.py pending | approve <id> [institution] | reject <id>  (reject revokes a badge)
"""
import base64
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

import storage

HERE = Path(__file__).resolve().parent
DOMAINS_FILE = HERE / "data" / "university_domains.json"
DISPOSABLE_FILE = HERE / "data" / "disposable_domains.txt"   # disposable-email-domains blocklist (CC0), data/README.md
STORE_FILE = HERE / "deepzoom_data" / "verifications.json"
VERIFY_URL = "https://api.nexmo.com/v2/verify"
STATUSES = storage.STATUSES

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


_DISPOSABLE = {}


def load_disposable(path=DISPOSABLE_FILE):
    """-> set of throwaway-inbox domains (read once per path)."""
    path = str(path)
    if path not in _DISPOSABLE:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
        _DISPOSABLE[path] = frozenset(x.strip().lower() for x in lines if x.strip() and not x.startswith("#"))
    return _DISPOSABLE[path]


def mailbox(email):
    """The mailbox an address delivers to: lowercase, without a +tag (victim+1@uni.edu -> victim@uni.edu)."""
    local, _, host = str(email).strip().lower().rpartition("@")
    return f"{local.split('+', 1)[0]}@{host}" if local else str(email).strip().lower()


def classify(email, domains, disposable=None):
    """-> {"kind": "academic"|"work"|"rejected", "email", "domain", "institution", "reason"}
    Free mail providers and disposable inboxes (`disposable`, default the bundled list; subdomains too) are refused."""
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
    labels = host.split(".")
    parents = {".".join(labels[i:]) for i in range(len(labels) - 1)}   # cs.tum.de -> cs.tum.de, tum.de
    if host in FREE_MAIL or parents & (load_disposable() if disposable is None else disposable):
        out.update(domain=host, reason="Personal email providers can't be verified. Use your work or institutional address.")
        return out
    for i in range(len(labels) - 1):            # cs.tum.de -> tum.de; never a bare TLD
        cand = ".".join(labels[i:])
        if cand in domains:
            out.update(kind="academic", domain=cand, institution=domains[cand][0])
            return out
    out.update(kind="work", domain=host, institution=host)
    return out


# ------------------------------------------------------------------------------------------------ storage
class Store(storage.LocalBackend):
    """Verifier records in one JSON file: the local storage backend pointed at `path` (kept for old callers/tests).
    The server and the CLI use `storage.get()`."""

    def __init__(self, path=STORE_FILE):
        path = Path(path)
        super().__init__(path.parent, verifications=path)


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
    store = storage.get()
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
