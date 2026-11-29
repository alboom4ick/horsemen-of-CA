import copy
import hashlib
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import deepzoom
import flows
import storage

PIC = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><!--bob--><g data-part="bob"><circle r="2"/>' \
      '<text>Bob</text></g></svg>'
PIC2 = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="3" height="3"/></svg>'
FIXTURES = Path(__file__).parent / "fixtures"
EXAMPLES = Path(__file__).resolve().parent.parent / "docs" / "explainer-spec" / "examples"
EVIL = '<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"><script>alert(2)</script><rect/></svg>'


def session(**kw):
    s = {"id": "local-1", "topic": "Pendulum", "order": ["n2", "n1"], "cur": "n1", "seq": 3, "depth": "basic",
         "nodes": {"n1": {"id": "n1", "parent": "n2", "children": {}, "title": "Bob", "svg": PIC2,
                          "sim": {"vars": [1, 2]}},
                   "n2": {"id": "n2", "parent": None, "children": {"part:Bob": "n1", "part:String": "n3"},
                          "title": "Pendulum", "svg": PIC, "explainer": {"steps": []},
                          "sources": [{"title": "Wiki", "url": "https://en.wikipedia.org/wiki/Pendulum"}]},
                   "n3": {"id": "n3", "parent": "n2", "children": {}, "title": "No picture yet"}},
         "messages": [{"role": "user", "text": "<b>hi</b>"}]}
    s.update(kw)
    return s


class FlowsBase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"STORAGE": "local", "DATA_DIR": self.dir.name})
        self.env.start()
        storage.reset()
        flows.PUBLISH_HITS.clear()
        self.store = storage.get()

    def tearDown(self):
        self.env.stop()
        storage.reset()
        self.dir.cleanup()

    def educator(self, email="a@hu-berlin.de", institution="Humboldt Universität Berlin", status="verified"):
        return self.store.save_verified(email, email.split("@")[1], institution, status)[1]

    def publish(self, flow=None, title="Pendulums", subject="physics", ip="1.2.3.4", **kw):
        return flows.publish({"flow": session() if flow is None else flow,
                              "meta": {"title": title, "subject": subject}, **kw}, ip)

    def status_of(self, fn, *a):
        with self.assertRaises(flows.FlowError) as e:
            fn(*a)
        return e.exception.status


class Publish(FlowsBase):
    def test_publish_then_get_round_trips_pictures(self):
        r = self.publish()
        self.assertRegex(r["id"], r"^[a-z0-9]{10}$")
        self.assertEqual(r["url"], f"/w/{r['id']}")
        self.assertGreaterEqual(len(r["publisher_key"]), 40)
        g = flows.get(r["id"])
        self.assertEqual(g["id"], r["id"])
        self.assertEqual(g["flow"]["nodes"]["n2"]["svg"], flows.svgsafe.clean(PIC))
        self.assertEqual(g["flow"]["nodes"]["n1"]["svg"], flows.svgsafe.clean(PIC2))
        self.assertNotIn("svg", g["flow"]["nodes"]["n3"])
        self.assertNotIn("sim", g["flow"]["nodes"]["n1"])          # not a valid SimSpec: dropped (see below)
        self.assertEqual(g["flow"]["messages"], session()["messages"])
        self.assertEqual(g["meta"], {"title": "Pendulums", "subject": "physics", "depth": "basic", "levels": 3,
                                     "kind": "original"})
        self.assertEqual(g["author"], {"verified": False, "institution": None})
        self.assertNotIn("publisher_key_hash", g)
        self.assertNotIn("publisher_key", json.dumps(g))

    def test_stored_doc_has_hashes_not_pictures(self):
        r = self.publish()
        doc = self.store.get_flow(r["id"])
        sha = hashlib.sha256(flows.svgsafe.clean(PIC).encode()).hexdigest()
        self.assertEqual(doc["flow"]["nodes"]["n2"]["svg"], f"sha:{sha}")
        self.assertEqual(doc["cover"], sha)                     # first node in `order` with a picture
        self.assertEqual(doc["publisher_key_hash"], hashlib.sha256(r["publisher_key"].encode()).hexdigest())
        self.assertEqual(self.store.get_picture(sha).decode(), flows.svgsafe.clean(PIC))

    def test_malicious_svg_is_sanitized_before_storage(self):
        f = session()
        f["nodes"]["n1"]["svg"] = EVIL
        r = self.publish(f)
        doc = self.store.get_flow(r["id"])
        pic = self.store.get_picture(doc["flow"]["nodes"]["n1"]["svg"][4:]).decode()
        self.assertNotIn("alert", pic)
        self.assertNotIn("alert", flows.get(r["id"])["flow"]["nodes"]["n1"]["svg"])

    def test_bad_svg_refused(self):
        f = session()
        f["nodes"]["n1"]["svg"] = '<!DOCTYPE svg [<!ENTITY x "y">]><svg/>'
        self.assertEqual(self.status_of(self.publish, f), 400)
        f["nodes"]["n1"]["svg"] = 42
        self.assertEqual(self.status_of(self.publish, f), 400)

    def test_republish_with_key_keeps_id_and_created(self):
        r = self.publish()
        created = self.store.get_flow(r["id"])["created"]
        u = self.publish(session(topic="Pendulum 2"), title="New title", id=r["id"], publisher_key=r["publisher_key"])
        self.assertEqual((u["id"], u["url"]), (r["id"], r["url"]))
        self.assertNotIn("publisher_key", u)                     # the key isn't rotated
        doc = self.store.get_flow(r["id"])
        self.assertEqual((doc["meta"]["title"], doc["created"]), ("New title", created))
        self.assertEqual(doc["publisher_key_hash"], hashlib.sha256(r["publisher_key"].encode()).hexdigest())

    def test_wrong_key_or_unknown_id_is_403_with_same_message(self):
        r = self.publish()
        msgs = []
        for kw in ({"id": r["id"], "publisher_key": "nope"}, {"id": r["id"]}, {"id": "zzzzzzzzzz", "publisher_key": "x"},
                   {"id": "../etc", "publisher_key": r["publisher_key"]}, {"id": 5, "publisher_key": r["publisher_key"]}):
            with self.assertRaises(flows.FlowError) as e:
                self.publish(title="Hijacked", **kw)
            self.assertEqual(e.exception.status, 403)
            msgs.append(str(e.exception))
        self.assertEqual(len(set(msgs)), 1)
        self.assertEqual(self.store.get_flow(r["id"])["meta"]["title"], "Pendulums")

    def test_unpublish(self):
        r = self.publish()
        self.assertEqual(self.status_of(flows.unpublish, {"id": r["id"], "publisher_key": "wrong"}), 403)
        self.assertEqual(flows.unpublish({"id": r["id"], "publisher_key": r["publisher_key"]}), {"ok": True})
        self.assertEqual(self.status_of(flows.get, r["id"]), 404)
        self.assertEqual(self.status_of(flows.unpublish, {"id": r["id"], "publisher_key": r["publisher_key"]}), 403)

    def test_get_unknown_or_malformed_id_is_404(self):
        for fid in ("zzzzzzzzzz", "../../x", "", None):
            self.assertEqual(self.status_of(flows.get, fid), 404)

    def test_spoofed_author_ignored(self):
        f = session(author={"verified": True, "institution": "MIT"})
        r = self.publish(f, author={"verified": True, "institution": "MIT"}, verified=True, institution="MIT")
        g = flows.get(r["id"])
        self.assertEqual(g["author"], {"verified": False, "institution": None})
        self.assertNotIn("author", g["flow"])
        self.assertEqual(flows.gallery({})["items"], [])

    def test_educator_token_sets_author(self):
        r = self.publish(educator_token=self.educator())
        self.assertEqual(flows.get(r["id"])["author"], {"verified": True, "institution": "Humboldt Universität Berlin"})
        p = self.publish(educator_token=self.educator("b@x.de", "x.de", status="pending"))
        self.assertEqual(flows.get(p["id"])["author"], {"verified": False, "institution": None})
        bad = self.publish(educator_token="not-a-token")
        self.assertEqual(flows.get(bad["id"])["author"], {"verified": False, "institution": None})

    def test_publish_answers_with_the_author_it_stored(self):
        tok = self.educator()
        r = self.publish(educator_token=tok)
        self.assertEqual(r["author"], {"verified": True, "institution": "Humboldt Universität Berlin"})
        u = self.publish(id=r["id"], publisher_key=r["publisher_key"], educator_token="stale-device-token")
        self.assertEqual(u["author"], {"verified": False, "institution": None})   # the browser can warn about this
        self.assertEqual(flows.get(r["id"])["author"], u["author"])

    def test_two_devices_both_keep_the_badge(self):
        first = self.educator()
        second = self.educator()                                     # the same educator verifies a second browser
        self.assertTrue(self.publish(educator_token=first)["author"]["verified"])
        self.assertTrue(self.publish(educator_token=second)["author"]["verified"])

    def test_published_sim_is_validated(self):
        sim = json.loads((FIXTURES / "pendulum.simspec.json").read_text())
        sim["flows"] = [{"along": "string", "speed": "60", "count": 1e9}]     # would hang every viewer's tab
        f = session()
        f["nodes"]["n1"]["sim"] = sim
        f["nodes"]["n2"]["sim"] = {"vars": [1, 2]}                            # not a SimSpec at all
        f["nodes"]["n3"]["sim"] = {**sim, "equations": {"theta": "__import__('os')"}}
        g = flows.get(self.publish(f)["id"])["flow"]["nodes"]
        self.assertEqual(g["n1"]["sim"]["flows"][0]["count"], 40)
        self.assertEqual([b["part"] for b in g["n1"]["sim"]["bindings"]], ["string", "bob"])   # bindings survive
        self.assertEqual(g["n1"]["sim"], deepzoom.validate_spec(sim, ["string", "bob"], strict=False, need_binding=False))
        self.assertNotIn("sim", g["n2"])
        self.assertNotIn("sim", g["n3"])

    def test_published_explainer_is_validated(self):
        good = json.loads((EXAMPLES / "pendulum.json").read_text())
        f = session()
        f["nodes"]["n1"]["explainer"] = good
        f["nodes"]["n2"]["explainer"] = {"steps": []}
        f["nodes"]["n3"]["explainer"] = None
        g = flows.get(self.publish(f)["id"])["flow"]["nodes"]
        self.assertEqual(g["n1"]["explainer"], good)
        self.assertNotIn("explainer", g["n2"])
        self.assertIsNone(g["n3"]["explainer"])

    def test_validation_400(self):
        for req in ({}, {"flow": [], "meta": {"title": "t", "subject": "physics"}},
                    {"flow": session(), "meta": "x"},
                    {"flow": session(), "meta": {"title": "", "subject": "physics"}},
                    {"flow": session(), "meta": {"title": "t", "subject": "history"}},
                    {"flow": session(), "meta": {"title": ["t"], "subject": "physics"}},
                    {"flow": session(nodes=[]), "meta": {"title": "t", "subject": "physics"}},
                    {"flow": session(nodes={"a": "x"}), "meta": {"title": "t", "subject": "physics"}},
                    {"flow": session(depth="huge"), "meta": {"title": "t", "subject": "physics"}},
                    {"flow": session(order="n1"), "meta": {"title": "t", "subject": "physics"}},
                    {"flow": session(), "meta": {"title": "x" * 81, "subject": "physics"}}):
            self.assertEqual(self.status_of(flows.publish, req, "1.1.1.1"), 400, req)

    def test_node_ids_validated(self):
        """Review fix: ids are spliced into the viewer's HTML (stage.ts scopeIds prefix) -> plain ids only."""
        xss = '"><img src=x onerror=alert(document.domain)>'
        cases = []
        f = session(); f["nodes"]["n1"]["id"] = xss; cases.append(f)                       # node.id
        f = session(); f["nodes"][xss] = {"id": xss}; cases.append(f)                        # key == id, both bad
        f = session(); f["nodes"]["n1"]["id"] = "n9"; cases.append(f)                        # id != key
        f = session(); del f["nodes"]["n3"]["id"]; cases.append(f)                           # missing id
        f = session(); f["nodes"]["n1"]["parent"] = xss; cases.append(f)
        f = session(); f["nodes"]["n2"]["children"]["part:x"] = xss; cases.append(f)
        f = session(); f["nodes"]["n2"]["children"] = ["n1"]; cases.append(f)
        f = session(order=["n2", xss]); cases.append(f)
        f = session(order=["n2", 7]); cases.append(f)
        f = session(cur=xss); cases.append(f)
        f = session(cur=["n1"]); cases.append(f)
        f = session(); f["nodes"]["n1"]["id"] = "n" * 33; cases.append(f)                     # too long
        f = session(); f["nodes"]["n1"]["id"] = "n1\n"; cases.append(f)                     # trailing newline
        f = session(); f["nodes"]["n1\n"] = {"id": "n1\n"}; cases.append(f)
        f = session(order=["n2\n"]); cases.append(f)
        f = session(cur="n1\n"); cases.append(f)
        for i, f in enumerate(cases):
            self.assertEqual(self.status_of(self.publish, f, "T", "physics", f"7.7.7.{i}"), 400, i)
        self.assertEqual(list(self.store.list_flows(verified=False)[0]), [])

    def test_sources_keep_http_links_and_drop_the_rest(self):
        f = session()
        good = [{"title": "Hooke", "url": "https://en.wikipedia.org/wiki/Hooke's_law"},
                {"title": "Space", "url": "HTTP://example.org/a b?q=\"x\""}]
        f["nodes"]["n2"]["sources"] = good + [{"title": "x", "url": "javascript:alert(1)"},
                                              {"title": "y", "url": " https://lead.space"}, {"title": "z"}, "junk",
                                              {"title": "d", "url": "data:text/html,x"}]
        f["nodes"]["n1"]["sources"] = "https://not-a-list"
        g = flows.get(self.publish(f)["id"])
        self.assertEqual(g["flow"]["nodes"]["n2"]["sources"], good)
        self.assertEqual(g["flow"]["nodes"]["n1"]["sources"], [])
        self.assertNotIn("sources", g["flow"]["nodes"]["n3"])

    def test_trailing_newline_ids_refused(self):
        r = self.publish()
        self.assertEqual(self.status_of(flows.get, r["id"] + "\n"), 404)
        self.assertEqual(self.status_of(flows.unpublish, {"id": r["id"] + "\n", "publisher_key": r["publisher_key"]}), 403)
        sha = self.store.get_flow(r["id"])["cover"]
        self.assertEqual(self.status_of(flows.picture, sha + "\n"), 404)
        self.assertEqual(flows.picture(sha), self.store.get_picture(sha))

    def test_web_style_flow_passes(self):
        f = session(nodes={f"n{i}": {"id": f"n{i}", "parent": f"n{i - 1}" if i > 1 else None,
                                     "children": {"part:Next": f"n{i + 1}"} if i < 12 else {}, "title": f"L{i}"}
                           for i in range(1, 13)},
                    order=[f"n{i}" for i in range(1, 13)], cur="n12", seq=12)
        g = flows.get(self.publish(f)["id"])
        self.assertEqual(g["flow"]["nodes"]["n12"]["parent"], "n11")
        self.assertEqual(g["flow"]["cur"], "n12")
        self.assertEqual(flows.get(self.publish(session(cur=None))["id"])["flow"]["cur"], None)

    def test_missing_depth_defaults_to_moderate(self):
        f = session()
        del f["depth"]
        self.assertEqual(flows.get(self.publish(f)["id"])["meta"]["depth"], "moderate")

    def test_size_limits_413(self):
        many = session(nodes={f"n{i}": {"id": f"n{i}"} for i in range(61)}, order=[])
        self.assertEqual(self.status_of(self.publish, many), 413)
        big = '<svg xmlns="http://www.w3.org/2000/svg"><text>' + "x" * (1536 * 1024) + "</text></svg>"
        self.assertEqual(self.status_of(self.publish, session(nodes={"a": {"id": "a", "svg": big}}, order=[], cur=None)), 413)
        part = '<svg xmlns="http://www.w3.org/2000/svg"><text>' + "x" * (1400 * 1024) + "</text></svg>"
        total = session(nodes={f"n{i}": {"id": f"n{i}", "svg": part.replace("x", chr(97 + i), 1)} for i in range(6)})
        self.assertEqual(self.status_of(self.publish, total), 413)            # > 8 MB of pictures in total
        text = session(messages=[{"role": "user", "text": "x" * (1024 * 1024)}])
        self.assertEqual(self.status_of(self.publish, text), 413)             # the document itself stays small
        self.assertEqual(list(Path(self.dir.name, "pictures").glob("*")) if Path(self.dir.name, "pictures").exists() else [], [])

    def test_rate_limit_429_per_client(self):
        for _ in range(20):
            self.publish(ip="9.9.9.9")
        self.assertEqual(self.status_of(self.publish, None, "Pendulums", "physics", "9.9.9.9"), 429)
        self.publish(ip="8.8.8.8")

    def test_forked_from_stored_from_the_source_flow(self):
        src = self.publish(title="Original", educator_token=self.educator())
        r = self.publish(title="My fork", educator_token=self.educator(),
                         forked_from={"id": src["id"], "title": "Fake title", "institution": "MIT"})
        g = flows.get(r["id"])
        self.assertEqual(g["forked_from"], {"id": src["id"], "title": "Original",
                                            "institution": "Humboldt Universität Berlin"})
        self.assertEqual(g["meta"]["kind"], "fork")
        self.assertEqual(g["author"], {"verified": False, "institution": None})    # forks never carry the badge
        nf = self.publish(forked_from={"id": "zzzzzzzzzz", "title": "Ghost"})
        self.assertNotIn("forked_from", flows.get(nf["id"]))
        self.assertNotIn("forked_from", flows.get(self.publish(forked_from="junk")["id"]))


class Gallery(FlowsBase):
    def test_only_verified_with_filters(self):
        tok = self.educator()
        a = self.publish(title="Bio basic", subject="biology", educator_token=tok)
        b = self.publish(session(depth="deep"), title="Phys deep", subject="physics", educator_token=tok)
        self.publish(title="Anon", subject="biology")
        g = flows.gallery({})
        self.assertEqual([c["id"] for c in g["items"]], [b["id"], a["id"]])
        card = g["items"][1]
        sha = self.store.get_flow(a["id"])["cover"]
        self.assertEqual(card, {"id": a["id"], "title": "Bio basic", "subject": "biology", "depth": "basic",
                                "institution": "Humboldt Universität Berlin", "levels": 3,
                                "cover": f"/api/pictures/{sha}", "published": card["published"]})
        self.assertIsInstance(card["published"], float)
        self.assertEqual([c["id"] for c in flows.gallery({"subject": "biology"})["items"]], [a["id"]])
        self.assertEqual([c["id"] for c in flows.gallery({"depth": "deep"})["items"]], [b["id"]])
        self.assertEqual(flows.gallery({"subject": "biology", "depth": "deep"})["items"], [])

    def test_cursor_pages(self):
        tok = self.educator()
        ids = [self.publish(title=f"F{i}", educator_token=tok, ip=f"10.0.0.{i}")["id"] for i in range(26)]
        p1 = flows.gallery({})
        self.assertEqual(len(p1["items"]), 24)
        p2 = flows.gallery({"cursor": p1["next"]})
        self.assertEqual(len(p2["items"]), 2)
        self.assertIsNone(p2["next"])
        self.assertEqual({c["id"] for c in p1["items"] + p2["items"]}, set(ids))

    def test_invalid_params_400(self):
        for q in ({"subject": "history"}, {"depth": "3"}, {"cursor": "!!!"}):
            self.assertEqual(self.status_of(flows.gallery, q), 400, q)

    def test_cover_none_without_pictures(self):
        r = self.publish(session(nodes={"a": {"id": "a"}}, order=["a"]), educator_token=self.educator())
        self.assertIsNone(flows.gallery({})["items"][0]["cover"])
        self.assertEqual(r["id"], flows.gallery({})["items"][0]["id"])


class Server(FlowsBase):
    def setUp(self):
        super().setUp()
        self.web = tempfile.TemporaryDirectory()
        Path(self.web.name, "index.html").write_text("<!doctype html><title>app</title>", encoding="utf-8")
        self.patches = [mock.patch.object(deepzoom, "WEB_DIST", Path(self.web.name)),
                        mock.patch.object(deepzoom, "print", create=True)]
        for p in self.patches:
            p.start()
        deepzoom.RATE["hits"].clear()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), deepzoom.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        for p in self.patches:
            p.stop()
        self.web.cleanup()
        super().tearDown()

    def req(self, path, body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(self.base + path, data=data, headers={"Content-Type": "application/json",
                                                                         **(headers or {})})
        try:
            with urllib.request.urlopen(r) as resp:
                return resp.status, resp.headers, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read()

    def test_spa_fallback(self):
        for path in ("/w/abc123", "/verified", "/"):
            status, h, body = self.req(path)
            self.assertEqual(status, 200, path)
            self.assertIn(b"<title>app</title>", body)
            self.assertTrue(h["Content-Type"].startswith("text/html"))
        self.assertEqual(self.req("/w/../../etc/passwd")[0], 404)
        self.assertEqual(self.req("/w/")[0], 404)

    def test_publish_get_pictures_gallery_over_http(self):
        tok = self.educator()
        s, _, b = self.req("/api/flows/publish", {"flow": session(), "meta": {"title": "T", "subject": "physics"},
                                                  "educator_token": tok})
        self.assertEqual(s, 200)
        pub = json.loads(b)
        s, _, b = self.req(f"/api/flows/{pub['id']}")
        self.assertEqual(s, 200)
        self.assertEqual(json.loads(b)["flow"]["nodes"]["n2"]["svg"], flows.svgsafe.clean(PIC))
        s, _, b = self.req("/api/flows?subject=physics&depth=basic")
        card = json.loads(b)["items"][0]
        s, h, b = self.req(card["cover"])
        self.assertEqual(s, 200)
        self.assertEqual(h["Content-Type"], "image/svg+xml")
        self.assertEqual(h["Content-Security-Policy"], "default-src 'none'; style-src 'unsafe-inline'")
        self.assertEqual(h["X-Content-Type-Options"], "nosniff")
        self.assertEqual(h["Cache-Control"], "public, max-age=31536000, immutable")
        self.assertEqual(b.decode(), flows.svgsafe.clean(PIC))
        self.assertEqual(self.req("/api/pictures/" + "0" * 64)[0], 404)
        self.assertEqual(self.req("/api/pictures/../../x")[0], 404)
        self.assertEqual(self.req("/api/flows?subject=history")[0], 400)
        self.assertEqual(self.req("/api/flows/zzzzzzzzzz")[0], 404)
        s, _, b = self.req("/api/flows/publish", {"flow": session(), "meta": {"title": "T", "subject": "physics"},
                                                  "id": pub["id"], "publisher_key": "wrong"})
        self.assertEqual(s, 403)
        self.assertIn("error", json.loads(b))
        s, _, b = self.req("/api/flows/unpublish", {"id": pub["id"], "publisher_key": pub["publisher_key"]})
        self.assertEqual((s, json.loads(b)), (200, {"ok": True}))
        self.assertEqual(self.req(f"/api/flows/{pub['id']}")[0], 404)

    def test_trust_proxy(self):
        seen = []
        with mock.patch.object(deepzoom, "rate_ok", side_effect=lambda ip: seen.append(ip) or True):
            hdr = {"X-Forwarded-For": "1.2.3.4, 9.9.9.9"}          # fake first entry, real one appended last
            with mock.patch.dict(os.environ, {"TRUST_PROXY": ""}):
                self.req("/api/flows", headers=hdr)
            with mock.patch.dict(os.environ, {"TRUST_PROXY": "1"}):
                self.req("/api/flows", headers=hdr)
                self.req("/api/flows", headers={"X-Forwarded-For": "5.5.5.5, 9.9.9.9"})
                self.req("/api/flows", headers={"X-Forwarded-For": " 9.9.9.9 "})
                self.req("/api/flows")
                self.req("/api/flows", headers={"X-Forwarded-For": ""})
        self.assertEqual(seen, ["127.0.0.1", "9.9.9.9", "9.9.9.9", "9.9.9.9", "127.0.0.1", "127.0.0.1"])

    def test_pictures_are_rate_limited(self):
        with mock.patch.object(deepzoom, "rate_ok", return_value=False):
            for path in ("/api/pictures/" + "0" * 64, "/api/flows", "/api/flows/abcdefghij"):
                self.assertEqual(self.req(path)[0], 429, path)

    def test_publish_rate_limit_uses_client_ip(self):
        with mock.patch.dict(os.environ, {"TRUST_PROXY": "1"}):
            body = {"flow": session(), "meta": {"title": "T", "subject": "physics"}}
            for _ in range(20):
                self.assertEqual(self.req("/api/flows/publish", body, {"X-Forwarded-For": f"10.9.9.{_}, 198.51.100.1"})[0], 200)
            self.assertEqual(self.req("/api/flows/publish", body, {"X-Forwarded-For": "7.7.7.7, 198.51.100.1"})[0], 429)
            self.assertEqual(self.req("/api/flows/publish", body, {"X-Forwarded-For": "198.51.100.2"})[0], 200)

    def test_host_env(self):
        with mock.patch.dict(os.environ, {"HOST": "0.0.0.0"}):
            self.assertEqual(deepzoom.bind_host(), "0.0.0.0")
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("HOST", None)
            self.assertEqual(deepzoom.bind_host(), "127.0.0.1")


if __name__ == "__main__":
    unittest.main()
