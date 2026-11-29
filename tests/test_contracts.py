"""The server's side of the cross-group contracts that no other module pins: particle legend labels (C1), the learner's
wish in the propose prompt (C2), the default plot (C6), SVG sanitising (C8) and upstream timeouts (C9). No network."""
import copy, hashlib, json, tempfile, threading, time, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import deepzoom
from tests.test_explainer_api import SKEL

FX = Path(__file__).resolve().parent / "fixtures"
RESPIRATION = json.loads((FX / "cellular-respiration.simspec.json").read_text(encoding="utf-8"))


class TempCache(unittest.TestCase):
    def setUp(self):
        deepzoom.KEYS.update(gemini="test", espresso="test")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = Path(tmp.name)
        clock = SimpleNamespace(time=time.time, monotonic=time.monotonic, sleep=lambda s: None)   # deepzoom's pauses only
        for p in (mock.patch.object(deepzoom, "CACHE", self.cache), mock.patch.object(deepzoom, "log"),
                  mock.patch.object(deepzoom, "time", clock)):
            p.start()
            self.addCleanup(p.stop)


class ParticleLegend(unittest.TestCase):   # C1
    def test_label_kept_trimmed_and_capped(self):
        sim = copy.deepcopy(RESPIRATION)
        sim["particles"][0]["label"] = "  " + "G" * 50 + "  "
        sim["particles"][1]["label"] = ["Pyruvate"]
        sim["particles"][2]["label"] = "   "
        out = deepzoom.validate_spec(sim, [], strict=True)["particles"]
        self.assertEqual(out[0]["label"], "G" * 40)
        self.assertNotIn("label", out[1])
        self.assertNotIn("label", out[2])
        self.assertEqual(out[3]["label"], "ATP")


class LearnerWish(TempCache):   # C2
    def propose(self, **extra):
        with mock.patch.object(deepzoom, "gemini", return_value=copy.deepcopy(SKEL)) as g:
            deepzoom.api_explainer_propose({"topic": "respiration", "parts": [], "depth": "deep", **extra})
        return g.call_args[0][1][0]["text"]

    def test_want_is_appended_to_the_user_message(self):
        text = self.propose(want="  show   lactate\n when oxygen runs out  " + "x" * 400)
        self.assertIn("\nTHE LEARNER ALSO WANTS: show lactate when oxygen runs out ", text)
        line = text.split("THE LEARNER ALSO WANTS: ", 1)[1]
        self.assertEqual(len(line), 300)
        self.assertTrue(text.endswith(line))

    def test_no_want_no_line(self):
        for extra in ({}, {"want": ""}, {"want": "   "}, {"want": None}):
            self.assertNotIn("THE LEARNER ALSO WANTS", self.propose(**extra))


class DefaultPlot(unittest.TestCase):   # C6
    def test_default_only_when_the_key_is_absent(self):
        sim = copy.deepcopy(RESPIRATION)
        del sim["plots"]
        self.assertEqual(deepzoom.validate_spec(sim, [], strict=True)["plots"], [{"title": "Glucose vs time", "series": ["n_glucose"]}])
        sim["plots"] = []
        self.assertEqual(deepzoom.validate_spec(sim, [], strict=True)["plots"], [])


UNSAFE = """<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" onload="alert(1)">
<!--bob--><style>.a{fill:red}</style>
<script>alert(1)</script><foreignObject><div>x</div></foreignObject><iframe src="x"></iframe><object data="x"></object>
<embed src="x"/><set attributeName="href" to="javascript:alert(3)"/><animate attributeName="x" values="1"/>
<animateTransform attributeName="transform" type="rotate"/>
<a href="javascript:alert(4)"><text id="t1" data-label="Bob">Bob</text></a>
<g data-part="bob" data-role="mass" style="fill:blue" onclick="x()" ONMOUSEOVER='y()'><use href="#c1"/>
<use xlink:href="javascript:alert(2)"/><image href="data:image/png;base64,AAAA"/><image href="https://evil.example/x.png"/></g>
</svg>"""


class SvgSafety(TempCache):   # C8
    def check(self, svg):
        low = svg.lower()
        for bad in ("<script", "foreignobject", "<iframe", "<object", "<embed", "<set", "<animate", "onload", "onclick",
                    "onmouseover", "javascript:", "evil.example", "<a ", "</a>", "alert("):
            self.assertNotIn(bad, low)
        for good in ("<!--bob-->", "<style>.a{fill:red}</style>", 'data-part="bob"', 'data-role="mass"', 'data-label="Bob"',
                     'id="t1"', 'style="fill:blue"', 'href="#c1"', 'href="data:image/png;base64,AAAA"', ">Bob</text>",
                     'xmlns:xlink="http://www.w3.org/1999/xlink"'):
            self.assertIn(good, svg)

    def test_sanitize_svg(self):
        self.check(deepzoom.sanitize_svg(UNSAFE))
        self.assertEqual(deepzoom.sanitize_svg(deepzoom.sanitize_svg(UNSAFE)), deepzoom.sanitize_svg(UNSAFE))

    def test_espresso_sanitizes_fresh_answers_before_caching(self):
        raw = json.dumps({"choices": [{"message": {"content": UNSAFE}}]}).encode()
        with mock.patch.object(deepzoom, "post", return_value=(raw, "application/json")):
            svg, cached = deepzoom.espresso("a pendulum")
        self.assertFalse(cached)
        self.check(svg)
        self.check(next(self.cache.glob("*.svg")).read_text(encoding="utf-8"))

    def test_espresso_sanitizes_cache_hits(self):   # files cached by an older version may hold anything
        (self.cache / (hashlib.sha1(b"old prompt").hexdigest()[:20] + ".svg")).write_text(UNSAFE, encoding="utf-8")
        with mock.patch.object(deepzoom, "post", side_effect=AssertionError("cache hit expected")):
            svg, cached = deepzoom.espresso("old prompt")
        self.assertTrue(cached)
        self.check(svg)


GEMINI_OK = (json.dumps({"candidates": [{"content": {"parts": [{"text": '{"a": 1}'}]}}]}).encode(), "application/json")


class Timeouts(TempCache):   # C9
    def test_gemini_never_retries_a_local_timeout(self):
        with mock.patch.object(deepzoom, "post", side_effect=deepzoom.ApiError(504, "timed out")) as p, \
                self.assertRaises(deepzoom.ApiError) as e:
            deepzoom.gemini("sys", [{"text": "x"}])
        self.assertEqual((e.exception.status, p.call_count), (504, 1))
        self.assertEqual(p.call_args[0][3], 120)   # the timeout in seconds

    def test_gemini_retries_an_overloaded_upstream(self):
        with mock.patch.object(deepzoom, "post", side_effect=[deepzoom.ApiError(503, "busy"), GEMINI_OK]) as p:
            self.assertEqual(deepzoom.gemini("sys", [{"text": "x"}]), {"a": 1})
        self.assertEqual(p.call_count, 2)

    def test_espresso_never_retries_a_local_timeout(self):
        with mock.patch.object(deepzoom, "post", side_effect=deepzoom.ApiError(504, "timed out")) as p, \
                self.assertRaises(deepzoom.ApiError) as e:
            deepzoom.espresso("a pendulum")
        self.assertEqual((e.exception.status, p.call_count), (504, 1))
        self.assertEqual(p.call_args[0][3], 120)
        self.assertEqual(list(self.cache.glob("*.svg")), [])

    def test_draw_has_an_overall_deadline(self):
        self.assertLess(deepzoom.DRAW_DEADLINE, 150)   # answers before the browser gives up on /api/draw
        release = threading.Event()
        self.addCleanup(release.set)
        stuck = lambda prompt: (release.wait(10), ("<svg/>", False))[1]  # noqa: E731  (an Espresso call that hangs)
        t0 = time.monotonic()
        with mock.patch.object(deepzoom, "DRAW_DEADLINE", 0.3), mock.patch.object(deepzoom, "espresso", side_effect=stuck), \
                self.assertRaises(deepzoom.ApiError) as e:
            deepzoom.api_draw({"prompt": "a pendulum", "subject": "pendulum", "kind": "diagram"})
        self.assertEqual(e.exception.status, 504)
        self.assertIn("too slow", str(e.exception))
        self.assertLess(time.monotonic() - t0, 2)


if __name__ == "__main__":
    unittest.main()
