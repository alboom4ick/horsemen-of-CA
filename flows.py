"""Published wonderflows: publish / get / unpublish / gallery (standard library only).

A published wonderflow is the browser's SessionData (`{id, topic, nodes, order, cur, seq, messages, depth}`).
Every node picture is sanitized (svgsafe) and stored once by its sha256 (`storage.put_picture`); the stored
document keeps `"sha:<hex>"` in place of the SVG and is restored inline on `get`.
Errors raise `FlowError(status, message)`; the server maps it to an HTTP error.
"""
import hashlib
import json
import re
import secrets
import threading
import time

import explainer
import storage
import svgsafe

SUBJECTS = ("biology", "chemistry", "physics", "earth", "maths", "other")
DEPTHS = ("basic", "moderate", "deep")
MAX_LEVELS = 60
MAX_TITLE = 80
MAX_PICTURE = svgsafe.MAX_BYTES                 # 1.5 MB each
MAX_PICTURES = 8 * 1024 * 1024                 # 8 MB per wonderflow
MAX_DOC = 900 * 1024                           # the stored document without pictures (Firestore limit is 1 MiB)
PUBLISH_LIMIT, PUBLISH_WINDOW = 20, 3600.0     # publishes per client per hour (per process)
PAGE = 24
NODE_ID = re.compile(r"[A-Za-z0-9_-]{1,32}")      # used with fullmatch (a trailing newline can't pass)   # the web app makes "n<seq>"; ids are spliced into SVG id="…"
SOURCE_URL = re.compile(r"https?://", re.I)   # node.sources[].url becomes an <a href>: only the scheme matters
SHA_REF = re.compile(r"^sha:([0-9a-f]{64})$")
DENIED = "This wonderflow can't be changed from this browser."
CLAIMS = ("author", "verified", "institution", "forked_from", "forkedFrom", "published")   # only the server sets these

PUBLISH_HITS = {}
_PUBLISH_LOCK = threading.Lock()


class FlowError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def _publish_allowed(ip, now=None):
    now = time.time() if now is None else now
    with _PUBLISH_LOCK:
        for k in [k for k, v in PUBLISH_HITS.items() if not v or now - v[-1] >= PUBLISH_WINDOW]:
            del PUBLISH_HITS[k]                  # forget idle clients so the table can't grow forever
        hits = [t for t in PUBLISH_HITS.get(ip, []) if now - t < PUBLISH_WINDOW]
        if len(hits) >= PUBLISH_LIMIT:
            PUBLISH_HITS[ip] = hits
            return False
        PUBLISH_HITS[ip] = hits + [now]
        return True


def _key_hash(key):
    return storage.hash_token(key)


def _owned(store, fid, key):
    """-> the stored doc when `key` is its publisher key, else None (unknown and wrong look the same)."""
    if not isinstance(fid, str) or not storage.FLOW_ID_RE.fullmatch(fid) or not isinstance(key, str) or not key:
        return None
    doc = store.get_flow(fid)
    if not doc or not secrets.compare_digest(str(doc.get("publisher_key_hash", "")), _key_hash(key)):
        return None
    return doc


def _author(store, token):
    rec = store.by_token(token) if isinstance(token, str) and token else None
    if rec and rec.get("status") == "verified":
        return {"verified": True, "institution": rec.get("institution") or None}
    return {"verified": False, "institution": None}


def _forked_from(store, ref):
    if not isinstance(ref, dict) or not isinstance(ref.get("id"), str) or not storage.FLOW_ID_RE.fullmatch(ref["id"]):
        return None
    src = store.get_flow(ref["id"])
    if not src:
        return None
    out = {"id": src["id"], "title": src["meta"]["title"]}
    if src.get("author", {}).get("verified") and src["author"].get("institution"):
        out["institution"] = src["author"]["institution"]
    return out


def _is_id(v):
    return isinstance(v, str) and bool(NODE_ID.fullmatch(v))


def _check_ids(flow, nodes, order):
    """Every level id the viewer uses (keys, node.id, parent, children, order, cur) must be a plain id: the web app
    puts them into HTML (stage.ts: scopeIds prefix). -> FlowError 400."""
    bad = FlowError(400, "Bad level id in the wonderflow.")
    for key, node in nodes.items():
        if not _is_id(key) or not isinstance(node, dict) or node.get("id") != key:
            raise bad
        if node.get("parent") is not None and not _is_id(node["parent"]):
            raise bad
        children = node.get("children", {})
        if not isinstance(children, dict) or not all(_is_id(c) for c in children.values()):
            raise bad
    if not all(_is_id(o) for o in order) or (flow.get("cur") is not None and not _is_id(flow["cur"])):
        raise bad


SIM_PART_FIELDS = (("bindings", "part"), ("bindings", "origin"), ("attach", "part"), ("attach", "to"),
                   ("vectors", "at"), ("trails", "part"), ("flows", "along"), ("particles", "part"))


def _sim_parts(sim):
    """The part keys a SimSpec refers to, so validating it against them keeps its bindings."""
    keys = set()
    for field, key in SIM_PART_FIELDS:
        for x in sim.get(field) if isinstance(sim.get(field), list) else ():
            if isinstance(x, dict) and isinstance(x.get(key), str) and x[key]:
                keys.add(x[key])
    return sorted(keys)


def _live(node):
    """A shared view runs node.sim and node.explainer, so they pass the same checks as fresh model output
    (deepzoom.validate_spec non-strict: sizes clamped, broken expressions dropped; explainer.validate_explainer);
    one that fails is dropped from the published copy."""
    import deepzoom   # lazy: deepzoom imports this module
    sim = node.get("sim")
    if isinstance(sim, dict):
        try:
            node["sim"] = deepzoom.validate_spec(sim, _sim_parts(sim), strict=False, need_binding=False)
        except deepzoom.SPEC_ERRORS + (RecursionError,):
            node.pop("sim")
    elif sim is not None:
        node.pop("sim", None)
    spec = node.get("explainer")
    if isinstance(spec, dict):
        try:
            node["explainer"] = explainer.validate_explainer(spec)
        except (explainer.SpecError, RecursionError) + deepzoom.SPEC_ERRORS:
            node.pop("explainer")
    elif spec is not None:
        node.pop("explainer", None)


def _pictures(store, nodes, order):
    """Sanitizes every node picture; -> (stored nodes, {sha: bytes}, cover sha | None). Stores nothing."""
    out, pics, total = {}, {}, 0
    for nid, node in nodes.items():
        if not isinstance(node, dict):
            raise FlowError(400, "Each level must be an object.")
        node = dict(node)
        _live(node)
        if "sources" in node:   # keep only http(s) links (React escapes the rest of the URL); drop anything else
            src = node["sources"] if isinstance(node["sources"], list) else []
            node["sources"] = [x for x in src if isinstance(x, dict) and isinstance(x.get("url"), str)
                               and SOURCE_URL.match(x["url"])]
        svg = node.pop("svg", None)
        if svg is None or svg == "":
            out[nid] = node
            continue
        if not isinstance(svg, str):
            raise FlowError(400, "A level picture must be SVG text.")
        ref = SHA_REF.fullmatch(svg)
        if ref and store.get_picture(ref.group(1)) is not None:   # already published (sanitized) picture
            node["svg"] = svg
            out[nid] = node
            continue
        size = len(svg.encode("utf-8"))
        total += size
        if size > MAX_PICTURE:
            raise FlowError(413, "A picture is larger than 1.5 MB.")
        if total > MAX_PICTURES:
            raise FlowError(413, "The pictures are larger than 8 MB in total.")
        try:
            clean = svgsafe.clean(svg).encode("utf-8")
        except ValueError as e:
            raise FlowError(400, f"A picture couldn't be accepted: {e}.")
        sha = hashlib.sha256(clean).hexdigest()
        pics[sha] = clean
        node["svg"] = f"sha:{sha}"
        out[nid] = node
    cover = None
    for nid in list(order) + list(out):
        m = SHA_REF.fullmatch(str((out.get(nid) or {}).get("svg", "")))
        if m:
            cover = m.group(1)
            break
    return out, pics, cover


def publish(req, client_ip):
    """{flow, meta: {title, subject}, id?, publisher_key?, educator_token?, forked_from?}
    -> new: {id, url, publisher_key, author}; update (id + matching key): {id, url, updated: true, author}.
    `author` ({verified, institution}) is what the server stored, so the browser can tell when its badge didn't apply."""
    if not _publish_allowed(str(client_ip)):
        raise FlowError(429, "Too many publishes from here; try again in an hour.")
    flow, meta = req.get("flow"), req.get("meta")
    if not isinstance(flow, dict) or not isinstance(meta, dict):
        raise FlowError(400, "Send the wonderflow as {flow, meta}.")
    title = meta.get("title")
    if not isinstance(title, str) or not title.strip():
        raise FlowError(400, "Give the wonderflow a title.")
    title = " ".join(title.split())
    if len(title) > MAX_TITLE:
        raise FlowError(400, f"The title can be at most {MAX_TITLE} characters.")
    subject = meta.get("subject")
    if subject not in SUBJECTS:
        raise FlowError(400, f"Subject must be one of: {', '.join(SUBJECTS)}.")
    depth = flow.get("depth") or "moderate"
    if depth not in DEPTHS:
        raise FlowError(400, f"Depth must be one of: {', '.join(DEPTHS)}.")
    nodes, order = flow.get("nodes"), flow.get("order", [])
    if not isinstance(nodes, dict):
        raise FlowError(400, "The wonderflow has no levels.")
    if not isinstance(order, list) or not all(isinstance(o, str) for o in order):
        raise FlowError(400, "Bad level order.")
    if len(nodes) > MAX_LEVELS:
        raise FlowError(413, f"A published wonderflow can have at most {MAX_LEVELS} levels.")
    _check_ids(flow, nodes, order)

    store = storage.get()
    fid, key = req.get("id"), req.get("publisher_key")
    old = None
    if fid is not None or key is not None:
        old = _owned(store, fid, key)
        if old is None:
            raise FlowError(403, DENIED)

    stored_nodes, pics, cover = _pictures(store, nodes, order)
    forked = _forked_from(store, req.get("forked_from"))
    if forked and old and forked["id"] == old["id"]:
        forked = None
    author = {"verified": False, "institution": None} if forked else _author(store, req.get("educator_token"))
    doc = {"meta": {"title": title, "subject": subject, "depth": depth, "levels": len(stored_nodes),
                    "kind": "fork" if forked else "original"},
           "flow": {**{k: v for k, v in flow.items() if k not in CLAIMS}, "nodes": stored_nodes, "depth": depth},
           "author": author, "cover": cover}
    if forked:
        doc["forked_from"] = forked
    try:
        size = len(json.dumps(doc, ensure_ascii=False).encode("utf-8"))
    except (TypeError, ValueError):
        raise FlowError(400, "The wonderflow isn't valid JSON data.")
    if size > MAX_DOC:
        raise FlowError(413, "The wonderflow's text is too large to publish.")

    for sha, data in pics.items():
        store.put_picture(sha, data)
    if old:
        doc["publisher_key_hash"] = old["publisher_key_hash"]
        try:
            store.update_flow(old["id"], doc)
        except KeyError:                         # unpublished meanwhile
            raise FlowError(403, DENIED)
        return {"id": old["id"], "url": f"/w/{old['id']}", "updated": True, "author": dict(author)}
    key = secrets.token_urlsafe(32)
    doc["publisher_key_hash"] = _key_hash(key)
    new_id = store.create_flow(doc)
    return {"id": new_id, "url": f"/w/{new_id}", "publisher_key": key, "author": dict(author)}


def get(fid):
    """-> {id, meta, flow (pictures inline), author, forked_from?, created, updated}."""
    store = storage.get()
    doc = store.get_flow(fid) if isinstance(fid, str) and storage.FLOW_ID_RE.fullmatch(fid) else None
    if not doc:
        raise FlowError(404, "This wonderflow doesn't exist (or was unpublished).")
    nodes = {}
    for nid, node in (doc["flow"].get("nodes") or {}).items():
        node = dict(node)
        m = SHA_REF.fullmatch(str(node.get("svg", "")))
        if m:
            data = store.get_picture(m.group(1))
            if data is None:
                node.pop("svg")
            else:
                node["svg"] = data.decode("utf-8")
        nodes[nid] = node
    out = {"id": doc["id"], "meta": doc["meta"], "flow": {**doc["flow"], "nodes": nodes}, "author": doc["author"],
           "created": doc["created"], "updated": doc["updated"]}
    if doc.get("forked_from"):
        out["forked_from"] = doc["forked_from"]
    return out


def unpublish(req):
    """{id, publisher_key} -> {ok: true}; 403 when the key doesn't match (or the id is unknown)."""
    store = storage.get()
    doc = _owned(store, req.get("id"), req.get("publisher_key"))
    if doc is None:
        raise FlowError(403, DENIED)
    store.delete_flow(doc["id"])
    return {"ok": True}


def gallery(query):
    """{subject?, depth?, cursor?} -> {items: [card], next: cursor | None}; verified authors only."""
    subject, depth, cursor = query.get("subject") or None, query.get("depth") or None, query.get("cursor") or None
    if subject is not None and subject not in SUBJECTS:
        raise FlowError(400, f"Subject must be one of: {', '.join(SUBJECTS)}.")
    if depth is not None and depth not in DEPTHS:
        raise FlowError(400, f"Depth must be one of: {', '.join(DEPTHS)}.")
    if cursor is not None and (not isinstance(cursor, str) or len(cursor) > 512):
        raise FlowError(400, "Bad cursor.")
    try:
        docs, nxt = storage.get().list_flows(verified=True, subject=subject, depth=depth, limit=PAGE, cursor=cursor)
    except ValueError:
        raise FlowError(400, "Bad cursor.")
    items = [{"id": d["id"], "title": d["meta"]["title"], "subject": d["meta"]["subject"],
              "depth": d["meta"]["depth"], "institution": d["author"].get("institution"),
              "levels": d["meta"].get("levels", 0),
              "cover": f"/api/pictures/{d['cover']}" if d.get("cover") else None,
              "published": d["updated"]} for d in docs if d.get("author", {}).get("verified")]
    return {"items": items, "next": nxt}


def picture(sha):
    """-> sanitized SVG bytes; 404 for a malformed or unknown hash."""
    data = storage.get().get_picture(sha) if isinstance(sha, str) and storage.SHA_RE.fullmatch(sha) else None
    if data is None:
        raise FlowError(404, "No such picture.")
    return data
