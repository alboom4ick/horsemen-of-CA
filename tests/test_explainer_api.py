import json, tempfile, unittest
from pathlib import Path
from unittest import mock
import deepzoom
from explainer import SpecError, check_lock

ROOT = Path(__file__).resolve().parent.parent   # not the working directory: the suite runs from anywhere
EX, FX = ROOT / "docs" / "explainer-spec" / "examples", ROOT / "tests" / "fixtures"
RESP = json.loads((EX / "cellular-respiration.json").read_text())
SKEL = {k: RESP[k] for k in ("meta", "learning_goals", "scope")} | {
    "objects": [{k: o[k] for k in ("id", "label", "kind")} for o in RESP["objects"]],
    "processes": [{k: p[k] for k in ("id", "label", "type")} for p in RESP["processes"]],
    "controls": [{"id": "oxygen_on", "label": "Oxygen", "widget": "toggle"}]}

def fake(*answers):
    q = list(answers); return mock.patch.object(deepzoom, "gemini", side_effect=lambda *a, **k: q.pop(0))

class Api(unittest.TestCase):
    def setUp(self):   # never write to the real deepzoom_cache
        deepzoom.KEYS["gemini"] = "test"
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        p = mock.patch.object(deepzoom, "CACHE", Path(tmp.name)); p.start(); self.addCleanup(p.stop)
    def test_propose_returns_valid_skeleton(self):
        with fake(SKEL): r = deepzoom.api_explainer_propose({"topic": "respiration", "parts": [], "depth": "deep"})
        self.assertEqual([p["id"] for p in r["skeleton"]["processes"]], ["glycolysis", "krebs", "etc", "no_oxygen", "stages"])
    def test_propose_rejects_unknown_depth(self):
        with self.assertRaises(deepzoom.ApiError) as e: deepzoom.api_explainer_propose({"topic": "x", "parts": [], "depth": "extreme"})
        self.assertEqual(e.exception.status, 400)
    def test_propose_prompt_carries_depth(self):
        basic = json.loads((EX / "cellular-respiration-basic.json").read_text())
        sk = {k: basic[k] for k in ("meta", "learning_goals", "scope")} | {"objects": [{k: o[k] for k in ("id", "label", "kind")} for o in basic["objects"]], "processes": [{k: p[k] for k in ("id", "label", "type")} for p in basic["processes"]], "controls": [{"id": "oxygen_on", "label": "Oxygen", "widget": "toggle"}]}
        with fake(sk) as g: deepzoom.api_explainer_propose({"topic": "respiration", "parts": [], "depth": "basic"})
        self.assertIn("one overall idea", str(g.call_args_list[0]))
    def test_lock_blocks_depth_change(self):
        s = json.loads(json.dumps(RESP)); s["meta"]["depth"] = "basic"
        with self.assertRaisesRegex(SpecError, "depth"): check_lock(s, SKEL)
    def test_compile_ok(self):
        with fake(RESP): r = deepzoom.api_explainer_compile({"skeleton": SKEL, "parts": [], "key": "t1", "fresh": True})
        self.assertIn("n_atp", r["sim"]["equations"])
    def test_compile_repairs_once(self):
        bad = json.loads(json.dumps(RESP)); bad["processes"][0]["where"] = "nucleus"
        with fake(bad, RESP) as g: deepzoom.api_explainer_compile({"skeleton": SKEL, "parts": [], "key": "t2", "fresh": True})
        self.assertIn("nucleus", str(g.call_args_list[1]))   # errors were sent back
    def test_compile_gives_up_after_repair(self):
        bad = json.loads(json.dumps(RESP)); bad["processes"][0]["where"] = "nucleus"
        with fake(bad, bad), self.assertRaises(deepzoom.ApiError) as e:
            deepzoom.api_explainer_compile({"skeleton": SKEL, "parts": [], "key": "t3", "fresh": True})
        self.assertEqual(e.exception.status, 502)
    def test_compile_rejects_empty_skeleton(self):
        with self.assertRaises(deepzoom.ApiError) as e:
            deepzoom.api_explainer_compile({"skeleton": SKEL | {"processes": []}, "parts": []})
        self.assertEqual(e.exception.status, 400)
    def test_lock_blocks_new_object(self):
        s = json.loads(json.dumps(RESP)); s["objects"].append({"id": "nucleus", "label": "Nucleus", "kind": "organelle"})
        with self.assertRaisesRegex(SpecError, "nucleus"): check_lock(s, SKEL)
    def test_whatif_lock_reports_new_ids(self):
        sim = json.loads((FX / "cellular-respiration.simspec.json").read_text())
        ans = {"say": "Adding lactate.", "patch": {"state": [{"id": "n_lactate", "label": "Lactate", "init": 0}]}}
        with fake(ans): r = deepzoom.api_whatif({"spec": sim, "parts": [], "question": "add lactate", "locked": True})
        self.assertEqual(r["needs_approval"], ["n_lactate"])
        self.assertNotIn("n_lactate", {s["id"] for s in r["spec"]["state"]})

class PromptRules(unittest.TestCase):
    def test_compile_states_validator_rules(self):
        from explainer import SYSTEM_COMPILE as S
        for phrase in ("^[a-z][a-z0-9_]{0,19}$", "stage", "st_", "tm_", "24 characters", "'start'", "Presets may set only",
                       "drag needs a state", "key from PARTS", "formula", "'of'", "scope.excludes"):
            self.assertIn(phrase, S)
    def test_propose_states_skeleton_rules(self):
        from explainer import SYSTEM_PROPOSE as S, OBJECT_KINDS
        for phrase in ("^[a-z][a-z0-9_]{0,19}$", "stage, t, pi", "st_", "tm_") + OBJECT_KINDS:
            self.assertIn(phrase, S)
