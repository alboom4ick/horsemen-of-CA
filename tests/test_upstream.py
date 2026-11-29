"""Upstream pacing in deepzoom.py: the shared queue per service, retries that honour the provider's own retry delay,
fail-fast on a used-up quota, and the spare Gemini model with its circuit breaker. No network: post is stubbed."""
import io, json, threading, time, unittest, urllib.error
from types import SimpleNamespace
from unittest import mock

import deepzoom

OK = (json.dumps({"candidates": [{"content": {"parts": [{"text": '{"a": 1}'}]}}]}).encode(), "application/json")


def busy(status=503, retry_after=None):
    return deepzoom.ApiError(status, "busy", retry_after)


class Clock:
    """deepzoom's clock in these tests: sleeping only moves the time forward and records how long."""
    def __init__(self):
        self.now, self.sleeps = 1000.0, []

    def monotonic(self):
        return self.now

    def sleep(self, s):
        self.sleeps.append(round(s, 3))
        self.now += s


class Paced(unittest.TestCase):
    def setUp(self):
        deepzoom.KEYS.update(gemini="test", espresso="test")
        c = Clock()
        self.sleeps = c.sleeps
        clock = SimpleNamespace(time=time.time, monotonic=c.monotonic, sleep=c.sleep)
        for p in (mock.patch.object(deepzoom, "time", clock), mock.patch.object(deepzoom, "log"),
                  mock.patch.object(deepzoom.random, "random", return_value=0.5),   # backoff without jitter: 1, 2, 4 s
                  mock.patch.object(deepzoom, "GEMINI_LIMIT", deepzoom.Limiter("Gemini", 4, 0)),
                  mock.patch.object(deepzoom, "ESPRESSO_LIMIT", deepzoom.Limiter("Espresso", 4, 0)),
                  mock.patch.object(deepzoom, "GEMINI_HEALTH", deepzoom.ModelHealth()),
                  mock.patch.dict(deepzoom.os.environ, {"GEMINI_MODEL": "main"}),
                  mock.patch.dict(deepzoom.NO_THINKING_LEVEL, clear=True)):
            p.start()
            self.addCleanup(p.stop)
        deepzoom.os.environ.pop("GEMINI_FALLBACK_MODEL", None)

    def models(self, p):
        return [c[0][0].split("/models/")[1].split(":")[0] for c in p.call_args_list]


class RetryDelay(unittest.TestCase):
    def test_gemini_retry_info(self):
        err = {"details": [{"@type": "type.googleapis.com/google.rpc.QuotaFailure"},
                           {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "37s"}]}
        self.assertEqual(deepzoom.retry_delay({}, err), 37.0)
        self.assertEqual(deepzoom.retry_delay({}, {"details": [{"retryDelay": "1.5s"}]}), 1.5)

    def test_retry_after_header_and_nothing(self):
        self.assertEqual(deepzoom.retry_delay({"Retry-After": "4"}, None), 4.0)
        for headers, err in (({}, None), ({"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}, {}), ({}, {"details": "x"}),
                             ({"Retry-After": "-3"}, {"details": [{"retryDelay": "soon"}]})):
            self.assertIsNone(deepzoom.retry_delay(headers, err))

    def test_post_carries_the_delay(self):
        body = json.dumps({"error": {"message": "Resource exhausted", "details": [{"retryDelay": "12s"}]}}).encode()
        e429 = urllib.error.HTTPError("u", 429, "Too Many Requests", {}, io.BytesIO(body))
        with mock.patch.object(deepzoom.urllib.request, "urlopen", side_effect=e429), \
                self.assertRaises(deepzoom.ApiError) as e:
            deepzoom.post("http://x", {}, {}, 5)
        self.assertEqual((e.exception.status, e.exception.retry_after, str(e.exception)), (429, 12.0, "Resource exhausted"))


class GeminiRetries(Paced):
    def test_waits_as_long_as_the_provider_asks(self):
        with mock.patch.object(deepzoom, "post", side_effect=[busy(429, 2.5), OK]) as p:
            self.assertEqual(deepzoom.gemini("sys", [{"text": "x"}]), {"a": 1})
        self.assertEqual((p.call_count, self.sleeps), (2, [2.5]))

    def test_backoff_without_a_spare_model(self):
        with mock.patch.object(deepzoom, "post", side_effect=[busy(), busy(500), busy(), OK]) as p:
            self.assertEqual(deepzoom.gemini("sys", [{"text": "x"}]), {"a": 1})
        self.assertEqual((p.call_count, self.sleeps), (4, [1.0, 2.0, 4.0]))

    def test_gives_up_after_three_retries(self):
        with mock.patch.object(deepzoom, "post", side_effect=busy()) as p, self.assertRaises(deepzoom.ApiError) as e:
            deepzoom.gemini("sys", [{"text": "x"}])
        self.assertEqual((e.exception.status, p.call_count), (503, 4))

    def test_used_up_quota_fails_at_once(self):   # a 60 s wait would hang the learner: say so instead
        with mock.patch.object(deepzoom, "post", side_effect=busy(429, 60)) as p, self.assertRaises(deepzoom.ApiError) as e:
            deepzoom.gemini("sys", [{"text": "x"}])
        self.assertEqual((e.exception.status, p.call_count, self.sleeps), (429, 1, []))
        self.assertIn("quota is used up", str(e.exception))
        self.assertIn("60 s", str(e.exception))

    def test_other_errors_are_not_retried(self):
        for status in (400, 401, 403, 404, 504):
            with self.subTest(status=status), mock.patch.object(deepzoom, "post", side_effect=busy(status)) as p, \
                    self.assertRaises(deepzoom.ApiError):
                deepzoom.gemini("sys", [{"text": "x"}])
            self.assertEqual(p.call_count, 1)

    def test_thinking_fallback_still_works(self):
        sent, answers = [], [deepzoom.ApiError(400, "thinking level is not supported for this model"), OK]

        def fake(url, body, headers, timeout):
            sent.append(json.loads(json.dumps(body["generationConfig"])))   # a copy: the body is reused
            a = answers.pop(0)
            if isinstance(a, Exception):
                raise a
            return a
        with mock.patch.object(deepzoom, "post", side_effect=fake):
            self.assertEqual(deepzoom.gemini("sys", [{"text": "x"}], "low"), {"a": 1})
        self.assertEqual([("thinkingConfig" in g) for g in sent], [True, False])
        self.assertTrue(deepzoom.NO_THINKING_LEVEL["main"])


class SpareModel(Paced):
    def setUp(self):
        super().setUp()
        deepzoom.os.environ["GEMINI_FALLBACK_MODEL"] = "spare"

    def test_switches_after_one_quick_retry(self):
        with mock.patch.object(deepzoom, "post", side_effect=[busy(), busy(), OK]) as p:
            self.assertEqual(deepzoom.gemini("sys", [{"text": "x"}]), {"a": 1})
        self.assertEqual(self.models(p), ["main", "main", "spare"])
        self.assertEqual(self.sleeps, [1.0])

    def test_quota_429_switches_without_waiting(self):   # quotas are per model: the spare one still has its own
        with mock.patch.object(deepzoom, "post", side_effect=[busy(429, 45), OK]) as p:
            self.assertEqual(deepzoom.gemini("sys", [{"text": "x"}]), {"a": 1})
        self.assertEqual((self.models(p), self.sleeps), (["main", "spare"], []))

    def test_a_bad_request_does_not_switch(self):
        with mock.patch.object(deepzoom, "post", side_effect=busy(400)) as p, self.assertRaises(deepzoom.ApiError):
            deepzoom.gemini("sys", [{"text": "x"}])
        self.assertEqual(self.models(p), ["main"])

    def test_a_failing_main_model_rests(self):
        with mock.patch.object(deepzoom, "post", side_effect=[busy(), busy(), OK] * 3) as p:   # overloaded, no quota pause
            for _ in range(3):
                deepzoom.gemini("sys", [{"text": "x"}])
        self.assertEqual(self.models(p), ["main", "main", "spare"] * 3)
        self.assertTrue(deepzoom.GEMINI_HEALTH.is_resting("main"))
        del self.sleeps[:]
        with mock.patch.object(deepzoom, "post", side_effect=[OK]) as p:
            deepzoom.gemini("sys", [{"text": "x"}])
        self.assertEqual((self.models(p), self.sleeps), (["spare"], []))   # straight to the spare: no time lost on the tired one
        self.assertEqual(deepzoom.gemini_models(), ["spare", "main"])

    def test_a_quota_pause_sends_the_next_calls_to_the_spare(self):
        with mock.patch.object(deepzoom, "post", side_effect=[busy(429, 30), OK, OK]) as p:
            deepzoom.gemini("sys", [{"text": "x"}])
            deepzoom.gemini("sys", [{"text": "x"}])
        self.assertEqual((self.models(p), self.sleeps), (["main", "spare", "spare"], []))

    def test_same_model_twice_is_one_model(self):
        deepzoom.os.environ["GEMINI_FALLBACK_MODEL"] = "main"
        self.assertEqual(deepzoom.gemini_models(), ["main"])

    def test_success_clears_the_failures(self):
        h = deepzoom.GEMINI_HEALTH
        h.failed("main"), h.failed("main"), h.ok("main"), h.failed("main"), h.failed("main")
        self.assertFalse(h.is_resting("main"))


class Espresso(Paced):
    def setUp(self):
        super().setUp()
        import tempfile
        from pathlib import Path
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = mock.patch.object(deepzoom, "CACHE", Path(tmp.name))
        p.start()
        self.addCleanup(p.stop)

    def test_retries_overload_through_the_queue(self):
        svg = (json.dumps({"choices": [{"message": {"content": "<svg></svg>"}}]}).encode(), "application/json")
        with mock.patch.object(deepzoom, "post", side_effect=[busy(429, 1.0), busy(502), svg]) as p:
            self.assertEqual(deepzoom.espresso("a lever")[1], False)
        self.assertEqual((p.call_count, self.sleeps), (3, [1.0, 2.0]))

    def test_does_not_retry_a_server_error(self):   # 500 from Espresso is a bad prompt, not an overload
        with mock.patch.object(deepzoom, "post", side_effect=busy(500)) as p, self.assertRaises(deepzoom.ApiError):
            deepzoom.espresso("a lever")
        self.assertEqual(p.call_count, 1)


class LimiterBehaviour(unittest.TestCase):
    def test_caps_calls_in_flight_across_threads(self):
        lim, lock, state = deepzoom.Limiter("X", 2, 0), threading.Lock(), {"now": 0, "max": 0}

        def work():
            lim.acquire(time.monotonic() + 5)
            try:
                with lock:
                    state["now"] += 1
                    state["max"] = max(state["max"], state["now"])
                time.sleep(0.02)
                with lock:
                    state["now"] -= 1
            finally:
                lim.release()
        threads = [threading.Thread(target=work) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(5)
        self.assertEqual(state["max"], 2)

    def test_keeps_starts_apart_and_cools_down(self):
        lim, starts = deepzoom.Limiter("X", 4, 0.05), []
        for _ in range(3):
            lim.acquire(time.monotonic() + 5)
            starts.append(time.monotonic())
            lim.release()
        self.assertGreaterEqual(min(b - a for a, b in zip(starts, starts[1:])), 0.045)
        lim.cool(0.1)
        t0 = time.monotonic()
        lim.acquire(t0 + 5)
        lim.release()
        self.assertGreaterEqual(time.monotonic() - t0, 0.09)

    def test_a_full_queue_answers_busy_by_the_deadline(self):
        lim = deepzoom.Limiter("Gemini", 1, 0)
        lim.acquire(time.monotonic() + 5)
        with self.assertRaises(deepzoom.ApiError) as e:
            lim.acquire(time.monotonic() + 0.05)
        lim.release()
        self.assertEqual(e.exception.status, 503)
        self.assertTrue(e.exception.queued)
        lim.cool(10)
        with self.assertRaises(deepzoom.ApiError):   # a cooldown past the deadline also answers at once
            lim.acquire(time.monotonic() + 1)
        self.assertTrue(lim.slots.acquire(blocking=False))   # the slot was given back


if __name__ == "__main__":
    unittest.main()
