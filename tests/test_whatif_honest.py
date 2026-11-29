import json, tempfile, unittest
from pathlib import Path
from unittest import mock
import deepzoom

SIM = Path(__file__).resolve().parent / "fixtures" / "cellular-respiration.simspec.json"   # works from any directory

def fake(*answers):
    q = list(answers); return mock.patch.object(deepzoom, "gemini", side_effect=lambda *a, **k: q.pop(0))

class LockedEvents(unittest.TestCase):
    """A locked what-if whose new events are dropped must not report a change that never happened (C3)."""
    def setUp(self):
        deepzoom.KEYS["gemini"] = "test"
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        p = mock.patch.object(deepzoom, "CACHE", Path(tmp.name)); p.start(); self.addCleanup(p.stop)
        self.sim = json.loads(SIM.read_text())
    def ask(self, ans):
        with fake(ans): return deepzoom.api_whatif({"spec": self.sim, "parts": [], "question": "stop at 30 ATP", "locked": True})
    def test_only_new_events_is_not_applied(self):
        r = self.ask({"say": "I added an event that stops the cell at 30 ATP.", "patch": {"events": [{"when": "n_atp > 30", "set": {}}]}})
        self.assertFalse(r["applied"])
        self.assertNotIn("I added", r["say"])
        self.assertIn("Nothing changed", r["say"])
        self.assertIn("Rebuild model", r["say"])   # the client sends the wish along with the next plan
        self.assertEqual([e["when"] for e in r["spec"]["events"]], [e["when"] for e in self.sim["events"]])
    def test_new_events_with_slider_change_is_not_applied(self):
        r = self.ask({"say": "Oxygen off and a new stop event.", "params": {"oxygen_on": 0},
                      "patch": {"events": [{"when": "n_atp > 30", "set": {}}]}})
        self.assertFalse(r["applied"])
        self.assertIn("only changed the slider values", r["say"])
        self.assertEqual(next(p for p in r["spec"]["params"] if p["id"] == "oxygen_on")["value"], 0)
    def test_new_events_with_a_real_change_is_applied(self):
        r = self.ask({"say": "New questions to try.", "patch": {"events": [{"when": "n_atp > 30", "set": {}}],
                                                                "what_if": ["What if glucose runs out?"]}})
        self.assertTrue(r["applied"])
        self.assertTrue(r["say"].startswith("New questions to try."))
        self.assertIn("Rebuild model", r["say"])
        self.assertEqual(r["spec"]["what_if"], ["What if glucose runs out?"])

class EnvelopeError(unittest.TestCase):
    """A Gemini answer without text explains why in readable form, not as an escaped bytes repr."""
    def setUp(self):
        deepzoom.KEYS["gemini"] = "test"
    def fail(self, raw):
        with mock.patch.object(deepzoom, "post", return_value=(raw, "application/json")), \
                self.assertRaises(deepzoom.ApiError) as e:
            deepzoom.gemini("sys", [{"text": "x"}])
        self.assertEqual(e.exception.status, 502)
        return str(e.exception)
    def test_finish_reason_is_visible(self):
        body = {"candidates": [{"finishReason": "SAFETY", "index": 0,
                                "safetyRatings": [{"category": "HARM_CATEGORY_X", "probability": "HIGH"}] * 4}]}
        msg = self.fail(json.dumps(body, indent=2).encode())
        self.assertIn("SAFETY", msg)
        self.assertNotIn("b'", msg)
        self.assertNotIn("\\n", msg)
    def test_non_json_is_decoded(self):
        msg = self.fail(b"<html>\n  <body>bad gateway</body>\n</html>")
        self.assertIn("<html> <body>bad gateway</body> </html>", msg)
        self.assertNotIn("b'", msg)


if __name__ == "__main__":
    unittest.main()
