"""The HTTP layer of deepzoom.py through a real socket: static-file containment, the request guard (Host, Origin,
Content-Type), body limits, the rate limit and the error mapping. No network: gemini, espresso and post are stubbed,
and the routes under test are swapped for small fakes."""
import http.client, json, os, tempfile, threading, time, unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import deepzoom

KEY = "gemini-test-key-123"   # >= 8 characters, so scrub() hides it


class Http(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.keys = dict(deepzoom.KEYS)
        deepzoom.KEYS.update(gemini=KEY, espresso="espresso-test-key-456", gradium="")
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        dist = root / "dist"
        (dist / "assets").mkdir(parents=True)
        (dist / "index.html").write_text("<!doctype html><title>react app</title>")
        (dist / "assets" / "app.js").write_text("console.log('app')")
        (dist / "assets" / "clip.mp4").write_bytes(bytes(range(100)))
        (root / "secret.txt").write_text("SECRET")                    # next to web/dist: must never be served
        (root / "dist-old").mkdir()
        (root / "dist-old" / "x.js").write_text("OLD")                # a sibling whose name starts with 'dist'
        (root / "cache").mkdir()
        cls.dist, cls.root = dist, root
        cls.log = []
        cls.patches = [mock.patch.object(deepzoom, "WEB_DIST", dist), mock.patch.object(deepzoom, "CACHE", root / "cache"),
                       mock.patch.object(deepzoom, "gemini", side_effect=AssertionError("gemini must be stubbed per test")),
                       mock.patch.object(deepzoom, "espresso", side_effect=AssertionError("no Espresso in tests")),
                       mock.patch.object(deepzoom, "post", side_effect=AssertionError("no network in tests")),
                       mock.patch.object(deepzoom, "log", side_effect=cls.log.append)]
        for p in cls.patches:
            p.start()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), deepzoom.Handler)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        for p in reversed(cls.patches):
            p.stop()
        deepzoom.KEYS.clear()
        deepzoom.KEYS.update(cls.keys)
        cls.tmp.cleanup()

    def setUp(self):
        self.reset_rate()
        self.addCleanup(self.reset_rate)
        del self.log[:]

    @staticmethod
    def reset_rate():
        with deepzoom.RATE["lock"]:
            deepzoom.RATE["hits"].clear()

    def request(self, method, path, body=None, headers=None, skip_host=False):
        """Returns (status, headers, body bytes). Paths go out exactly as written (no normalisation)."""
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        hs = dict(headers or {})
        skip_host = skip_host or any(k.lower() == "host" for k in hs)   # a given Host replaces http.client's own
        try:
            c.putrequest(method, path, skip_host=skip_host, skip_accept_encoding=True)
            if body is not None:
                body = body if isinstance(body, bytes) else json.dumps(body).encode()
                hs.setdefault("Content-Length", str(len(body)))
            for k, v in hs.items():
                c.putheader(k, v)
            c.endheaders(body)
            r = c.getresponse()
            return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read()
        finally:
            c.close()

    def get(self, path, **kw):
        return self.request("GET", path, **kw)

    def post(self, path, body=None, headers=None, **kw):
        return self.request("POST", path, {} if body is None else body, {"Content-Type": "application/json", **(headers or {})}, **kw)

    def error(self, r):
        return json.loads(r[2])["error"]

    # ---------- static files
    def test_react_index_and_assets(self):
        st, hs, body = self.get("/")
        self.assertEqual((st, body), (200, b"<!doctype html><title>react app</title>"))
        self.assertIn("script-src 'self'", hs["content-security-policy"])
        self.assertEqual((hs["x-content-type-options"], hs["cache-control"]), ("nosniff", "no-store"))
        st, hs, body = self.get("/assets/app.js")
        self.assertEqual((st, body), (200, b"console.log('app')"))
        self.assertIn("javascript", hs["content-type"])
        self.assertEqual(self.get("/assets/missing.js")[0], 404)

    def test_video_byte_ranges(self):   # Safari plays <video> only when the server answers byte ranges
        st, hs, body = self.get("/assets/clip.mp4")
        self.assertEqual((st, hs["content-type"], hs["accept-ranges"], len(body)), (200, "video/mp4", "bytes", 100))
        for rng, want, cr in (("bytes=0-1", bytes([0, 1]), "bytes 0-1/100"), ("bytes=98-", bytes([98, 99]), "bytes 98-99/100"),
                              ("bytes=-3", bytes([97, 98, 99]), "bytes 97-99/100"), ("bytes=90-500", bytes(range(90, 100)), "bytes 90-99/100")):
            with self.subTest(rng=rng):
                st, hs, body = self.get("/assets/clip.mp4", headers={"Range": rng})
                self.assertEqual((st, body, hs["content-range"]), (206, want, cr))
        st, hs, _ = self.get("/assets/clip.mp4", headers={"Range": "bytes=100-"})
        self.assertEqual((st, hs["content-range"]), (416, "bytes */100"))

    def test_static_paths_never_leave_web_dist(self):
        for path in ("/assets/../../secret.txt", "/assets/../../dist-old/x.js", "/assets/%2e%2e/%2e%2e/secret.txt",
                     "/assets/..%2f..%2fsecret.txt", "/assets/../../../../../../etc/passwd", "/assets/", "/assets/.."):
            with self.subTest(path=path):
                st, _, body = self.get(path)
                self.assertEqual(st, 404)
                self.assertNotIn(b"SECRET", body)
                self.assertNotIn(b"OLD", body)

    def test_symlink_out_of_web_dist_is_not_served(self):
        link = self.dist / "assets" / "link.txt"
        try:
            os.symlink(self.root / "secret.txt", link)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not available here")
        self.addCleanup(link.unlink)
        st, _, body = self.get("/assets/link.txt")
        self.assertEqual(st, 404)
        self.assertNotIn(b"SECRET", body)

    def test_classic_page_and_fallback_without_react(self):
        st, hs, body = self.get("/classic")
        self.assertEqual(st, 200)
        self.assertTrue(hs["content-type"].startswith("text/html"))
        self.assertTrue(body.lower().startswith(b"<!doctype html>"))
        with mock.patch.object(deepzoom, "WEB_DIST", self.root / "no-build"):   # no React build: / is the classic page
            st, _, body2 = self.get("/")
            self.assertEqual((st, body2), (200, body))
            self.assertEqual(self.get("/assets/app.js")[0], 404)

    def test_unknown_get_and_config(self):
        self.assertEqual(self.get("/nope")[0], 404)
        st, _, body = self.get("/api/config")
        self.assertEqual(st, 200)
        self.assertIs(json.loads(body)["gradium"], False)
        self.assertNotIn(KEY.encode(), body)

    # ---------- the guard: Host, Origin, Content-Type
    def test_host_must_be_local(self):
        for host in ("evil.example", "evil.example:8020", "localhost.evil.example", "127.0.0.1.nip.io", "", "10.0.0.5:8020"):
            with self.subTest(host=host):
                r = self.get("/classic", headers={"Host": host})
                self.assertEqual((r[0], self.error(r)), (403, "Forbidden host"))
                self.assertEqual(self.post("/api/level", {}, headers={"Host": host})[0], 403)
        for host in ("localhost", "localhost:8020", "127.0.0.1:1", "[::1]:8020", "app.localhost:5173", "LOCALHOST."):
            with self.subTest(host=host):
                self.assertEqual(self.get("/classic", headers={"Host": host})[0], 200)

    def test_allowed_hosts_admits_the_deployed_name(self):   # Cloud Run: ALLOWED_HOSTS=<service domain>
        echo = mock.patch.dict(deepzoom.ROUTES, {"/api/level": lambda req: {"ok": True}})
        with echo, mock.patch.dict(os.environ, {"ALLOWED_HOSTS": "wonder.example, other.example."}):
            for host in ("wonder.example", "WONDER.example:443", "other.example"):
                with self.subTest(host=host):
                    self.assertEqual(self.get("/classic", headers={"Host": host})[0], 200)
            hs = {"Host": "wonder.example", "Origin": "https://wonder.example"}
            self.assertEqual(self.post("/api/level", {}, headers=hs)[0], 200)
            self.assertEqual(self.post("/api/level", {}, headers={**hs, "Origin": "https://evil.example"})[0], 403)
            self.assertEqual(self.get("/classic", headers={"Host": "evil.example"})[0], 403)
            self.assertEqual(self.get("/classic", headers={"Host": "sub.wonder.example"})[0], 403)
        self.assertEqual(self.get("/classic", headers={"Host": "wonder.example"})[0], 403)   # unset again: local only

    def test_spa_routes_serve_the_app_with_its_csp(self):   # /w/<id> (shared wonderflow) and /verified
        for path in ("/w/abc123", "/w/abc_DEF-9/", "/verified"):
            with self.subTest(path=path):
                st, hs, body = self.get(path)
                self.assertEqual((st, body), (200, b"<!doctype html><title>react app</title>"))
                self.assertIn("script-src 'self'", hs["content-security-policy"])
        self.assertEqual(self.get("/w/../secret.txt")[0], 404)

    def test_missing_host_is_refused(self):
        self.assertEqual(self.get("/classic", skip_host=True)[0], 403)

    def test_origin_must_be_local(self):
        echo = mock.patch.dict(deepzoom.ROUTES, {"/api/level": lambda req: {"ok": True}})
        with echo:
            for origin in ("http://evil.example", "https://localhost.evil.example", "null", "file://", "http://[::1"):
                with self.subTest(origin=origin):
                    r = self.post("/api/level", {}, headers={"Origin": origin})
                    self.assertEqual((r[0], self.error(r)), (403, "Forbidden origin"))
                    self.assertEqual(self.get("/classic", headers={"Origin": origin})[0], 403)
            for origin in ("http://localhost:5173", "http://127.0.0.1:8020", "https://app.localhost"):
                with self.subTest(origin=origin):
                    self.assertEqual(self.post("/api/level", {}, headers={"Origin": origin})[0], 200)

    def test_post_must_declare_json(self):
        with mock.patch.dict(deepzoom.ROUTES, {"/api/level": lambda req: {"ok": True}}):
            for ctype in ("text/plain", "text/plain;charset=UTF-8", "application/x-www-form-urlencoded", "multipart/form-data"):
                with self.subTest(ctype=ctype):
                    r = self.request("POST", "/api/level", b"{}", {"Content-Type": ctype})
                    self.assertEqual((r[0], self.error(r)), (415, "Content-Type must be application/json"))
            self.assertEqual(self.request("POST", "/api/level", b"{}")[0], 415)   # no Content-Type at all
            self.assertEqual(self.request("POST", "/api/tts", b"{}", {"Content-Type": "text/plain"})[0], 415)
            for ctype in ("application/json; charset=utf-8", "Application/JSON"):
                with self.subTest(ctype=ctype):
                    self.assertEqual(self.request("POST", "/api/level", b"{}", {"Content-Type": ctype})[0], 200)

    def test_speech_route_takes_wav_only(self):   # /api/stt (Gradium speech recognition) posts a raw WAV, not JSON
        wav = b"RIFF" + b"\0" * 300_000   # ~9 s of 16 kHz speech: over the small-route limit
        with mock.patch.object(deepzoom, "api_stt", return_value={"text": "what is magma"}) as stt:
            r = self.request("POST", "/api/stt?kw=Magma,Crater", wav, {"Content-Type": "audio/wav"})
            self.assertEqual((r[0], json.loads(r[2])), (200, {"text": "what is magma"}))
            self.assertEqual(stt.call_args[0][1], ["Magma", "Crater"])
            r = self.request("POST", "/api/stt", wav, {"Content-Type": "text/plain"})
            self.assertEqual((r[0], self.error(r)), (415, "Content-Type must be audio/wav"))
        with mock.patch.object(deepzoom, "api_stt", side_effect=RuntimeError("secret detail")):
            r = self.request("POST", "/api/stt", b"RIFF", {"Content-Type": "audio/wav"})
            self.assertEqual(r[0], 500)
            self.assertNotIn("secret detail", self.error(r))

    # ---------- body parsing and limits
    def test_unknown_post_route(self):
        r = self.post("/api/nope", {})
        self.assertEqual((r[0], self.error(r)), (404, "not found"))

    def test_body_must_be_a_json_object(self):
        with mock.patch.dict(deepzoom.ROUTES, {"/api/level": lambda req: {"got": req}}):
            for raw, msg in ((b"not json", "Body must be JSON"), (b"{'a': 1}", "Body must be JSON"),
                             (b"[1]", "Body must be a JSON object"), (b'"text"', "Body must be a JSON object"),
                             (b"null", "Body must be a JSON object"), (b"3", "Body must be a JSON object")):
                with self.subTest(raw=raw):
                    r = self.post("/api/level", raw)
                    self.assertEqual((r[0], self.error(r)), (400, msg))
            st, _, body = self.post("/api/level", b"")   # an empty body is an empty request
            self.assertEqual((st, json.loads(body)), (200, {"got": {}}))

    def test_bad_content_length(self):
        r = self.post("/api/level", b"{}", headers={"Content-Length": "abc"})
        self.assertEqual((r[0], self.error(r)), (400, "Bad Content-Length"))
        self.assertEqual(self.post("/api/level", b"", headers={"Content-Length": "-1"})[0], 413)

    def test_too_large_is_refused_before_the_body_is_read(self):
        # only the headers go out: a server that tried to read 13 MB would hang here until the client timeout
        for path, size in (("/api/simulate", deepzoom.MAX_BODY + 1), ("/api/level", deepzoom.SMALL_BODY + 1),
                           ("/api/draw", deepzoom.SMALL_BODY + 1), ("/api/tts", 13000000)):
            with self.subTest(path=path):
                r = self.request("POST", path, None, {"Content-Type": "application/json", "Content-Length": str(size)})
                self.assertEqual((r[0], self.error(r)), (413, "Request is too large"))

    def test_big_routes_take_more_than_the_small_limit(self):
        body = json.dumps({"pad": "x" * deepzoom.SMALL_BODY}).encode()
        self.assertGreater(len(body), deepzoom.SMALL_BODY)
        r = self.post("/api/simulate", body)   # read and parsed: api_simulate then refuses a picture without parts
        self.assertEqual(r[0], 422)
        self.assertEqual(self.post("/api/level", body)[0], 413)

    # ---------- error mapping
    def test_api_error_status_mapping(self):
        for status, want in ((400, 400), (422, 422), (429, 429), (504, 504), (599, 599), (200, 502), (302, 502), (600, 502),
                             (0, 502)):
            def boom(req, status=status):
                raise deepzoom.ApiError(status, f"upstream said no ({KEY})")
            with self.subTest(status=status), mock.patch.dict(deepzoom.ROUTES, {"/api/level": boom}):
                r = self.post("/api/level", {})
                self.assertEqual(r[0], want)
                self.assertEqual(self.error(r), "upstream said no (***)")   # the key never reaches the browser
                self.assertNotIn(KEY.encode(), r[2])

    def test_unexpected_error_is_a_500_without_internals(self):
        def crash(req):
            raise RuntimeError(f"/Users/someone/deepzoom.py line 42 with {KEY}")
        with mock.patch.dict(deepzoom.ROUTES, {"/api/level": crash}):
            st, _, body = self.post("/api/level", {})
        self.assertEqual((st, json.loads(body)), (500, {"error": "Internal error (see the server log)"}))
        for leak in (b"RuntimeError", b"/Users", KEY.encode(), b"Traceback"):
            self.assertNotIn(leak, body)
        logged = " ".join(map(str, self.log))
        self.assertIn("RuntimeError", logged)   # the details stay in the server log, scrubbed
        self.assertNotIn(KEY, logged)

    def test_reply_survives_a_lone_surrogate(self):
        with mock.patch.dict(deepzoom.ROUTES, {"/api/level": lambda req: {"say": "café \ud800 " + req["q"]}}):
            st, _, body = self.post("/api/level", {"q": "über"})
        self.assertEqual(st, 200)
        self.assertTrue(json.loads(body)["say"].startswith("café"))

    def test_real_route_end_to_end(self):
        ans = {"title": "Cell", "narration": "n", "picture_prompt": "p", "picture_kind": "nope",
               "zoom_targets": list("abcdefgh"), "directions": [], "wider": []}
        with mock.patch.object(deepzoom, "gemini", return_value=ans) as g:
            st, _, body = self.post("/api/level", {"topic": "cell", "action": {"type": "start", "value": "cell"}, "depth": "basic"})
        self.assertEqual(st, 200)
        out = json.loads(body)
        self.assertEqual((out["picture_kind"], len(out["zoom_targets"])), ("diagram", 4))
        self.assertEqual(g.call_count, 1)
        with mock.patch.object(deepzoom, "gemini", return_value={"title": "x"}):   # a missing field is a 502, not a 500
            r = self.post("/api/level", {"topic": "cell"})
        self.assertEqual((r[0], self.error(r)), (502, "Gemini answer is missing 'narration'"))

    # ---------- rate limit
    def test_rate_limit(self):
        with mock.patch.dict(deepzoom.RATE, {"limit": 3}), \
                mock.patch.dict(deepzoom.ROUTES, {"/api/level": lambda req: {"ok": True}}):
            for _ in range(4):   # refused and unknown requests do not use up the shared bucket
                self.assertEqual(self.request("POST", "/api/level", b"{}", {"Content-Type": "text/plain"})[0], 415)
                self.assertEqual(self.post("/api/level", {}, headers={"Origin": "http://evil.example"})[0], 403)
                self.assertEqual(self.post("/api/nope", {})[0], 404)
            self.assertEqual([self.post("/api/level", {})[0] for _ in range(3)], [200, 200, 200])
            r = self.post("/api/level", {})
            self.assertEqual((r[0], self.error(r)), (429, "Too many requests, slow down a little"))
            self.assertEqual(self.get("/classic")[0], 200)   # pages are not rate limited
            self.reset_rate()
            self.assertEqual(self.post("/api/level", {})[0], 200)
        self.assertEqual(deepzoom.RATE["limit"], 240)   # restored for the rest of the suite

    def test_rate_ok_sliding_window(self):
        now = [1000.0]
        clock = SimpleNamespace(time=lambda: now[0], monotonic=time.monotonic, sleep=time.sleep)   # deepzoom's clock only
        with mock.patch.dict(deepzoom.RATE, {"limit": 2, "window": 60.0}), mock.patch.object(deepzoom, "time", clock):
            self.assertEqual([deepzoom.rate_ok("1.2.3.4") for _ in range(3)], [True, True, False])
            self.assertTrue(deepzoom.rate_ok("5.6.7.8"))   # per address
            now[0] = 1061.0                                 # the window has passed
            self.assertTrue(deepzoom.rate_ok("1.2.3.4"))

    def test_rate_ok_forgets_idle_clients(self):
        now = [1000.0]
        clock = SimpleNamespace(time=lambda: now[0], monotonic=time.monotonic, sleep=time.sleep)
        with mock.patch.dict(deepzoom.RATE, {"limit": 2, "window": 60.0}), mock.patch.object(deepzoom, "time", clock):
            for i in range(50):
                deepzoom.rate_ok(f"10.0.0.{i}")
            now[0] = 1000.0 + 61
            deepzoom.rate_ok("10.1.1.1")
            self.assertEqual(set(deepzoom.RATE["hits"]), {"10.1.1.1"})

    def test_rate_ok_keys_ipv6_by_slash_64(self):
        with mock.patch.dict(deepzoom.RATE, {"limit": 2, "window": 60.0}):
            self.assertTrue(deepzoom.rate_ok("2001:db8:1:2::1"))
            self.assertTrue(deepzoom.rate_ok("2001:db8:1:2:ffff::9"))
            self.assertFalse(deepzoom.rate_ok("2001:db8:1:2:aaaa:bbbb:cccc:dddd"))   # same /64
            self.assertTrue(deepzoom.rate_ok("2001:db8:1:3::1"))                       # next /64
        self.assertEqual(deepzoom.ip_key("2001:db8:1:2::1"), "2001:db8:1:2::/64")
        self.assertEqual(deepzoom.ip_key("1.2.3.4"), "1.2.3.4")
        self.assertEqual(deepzoom.ip_key("::ffff:1.2.3.4"), "1.2.3.4")
        self.assertEqual(deepzoom.ip_key("not an ip"), "not an ip")


if __name__ == "__main__":
    unittest.main()
