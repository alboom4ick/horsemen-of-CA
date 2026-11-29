import json, os, unittest
from pathlib import Path
import deepzoom
from explainer import compile_to_simspec

EX, FX = Path("docs/explainer-spec/examples"), Path("tests/fixtures")
def load(n): return json.loads((EX / f"{n}.json").read_text())
def golden(name, sim):
    f = FX / f"{name}.simspec.json"
    if os.environ.get("UPDATE_GOLDEN"): f.write_text(json.dumps(sim, indent=2, ensure_ascii=False) + "\n")
    return json.loads(f.read_text())

class CompilePhysics(unittest.TestCase):
    def test_pendulum(self):
        sim = compile_to_simspec(load("pendulum"))
        self.assertEqual(sim["equations"], {"theta": "omega", "omega": "-(g/len)*sin(theta) - c*omega"})
        self.assertEqual({p["id"] for p in sim["params"]}, {"g", "len", "c"})
        self.assertEqual(sim["derived"][0]["id"], "period")
        self.assertEqual(sim["presets"][1], {"label": "Moon", "set": {"g": 1.62}})
        deepzoom.validate_spec(sim, ["pivot", "string", "bob"], strict=True)
        self.assertEqual(sim, golden("pendulum", sim))
    def test_bool_becomes_toggle(self):
        sim = compile_to_simspec(load("cellular-respiration"))
        p = next(p for p in sim["params"] if p["id"] == "oxygen_on")
        self.assertEqual((p["min"], p["max"], p["value"], p["widget"]), (0, 1, 1, "toggle"))
    def test_derived_topological_order(self):
        s = load("pendulum")
        s["quantities"].insert(0, {"id": "freq", "label": "Frequency", "unit": "Hz", "role": "derived", "expr": "1/period"})
        ids = [d["id"] for d in compile_to_simspec(s)["derived"]]
        self.assertLess(ids.index("period"), ids.index("freq"))
    def test_validate_spec_keeps_new_keys(self):
        sim = compile_to_simspec(load("pendulum"))
        out = deepzoom.validate_spec(sim, ["pivot", "string", "bob"], strict=True)
        self.assertEqual(out["presets"], sim["presets"])
        self.assertTrue(all(p["widget"] == "slider" for p in out["params"]))
        self.assertEqual(deepzoom.SIM_VERSION, 10)

    def test_particles(self):
        sim = compile_to_simspec(load("cellular-respiration-basic"))
        self.assertEqual(sim["particles"], [{"part": None, "count_from": "n_atp", "color": "#D97757", "motion": "random_walk", "max": 30}])
    def test_preset_on_state_rejected(self):
        from explainer import SpecError
        s = load("pendulum"); s["presets"][0]["set"] = {"theta": 1}
        with self.assertRaisesRegex(SpecError, "theta"): compile_to_simspec(s)

    def test_validate_spec_malformed_presets_particles(self):
        keys = ["pivot", "string", "bob"]
        for key, bad in (("presets", [{"label": "x", "set": [1]}]),
                         ("particles", [{"part": None, "count_from": ["theta"]}]),
                         ("particles", [{"part": ["bob"], "count_from": "theta"}])):
            sim = compile_to_simspec(load("pendulum")); sim[key] = bad
            with self.assertRaises(ValueError): deepzoom.validate_spec(sim, keys, strict=True)
            self.assertEqual(deepzoom.validate_spec(sim, keys, strict=False)[key], [])
