import json, math, os, unittest
from pathlib import Path
import deepzoom
from explainer import compile_to_simspec

ROOT = Path(__file__).resolve().parent.parent   # not the working directory: the suite runs from anywhere
EX, FX = ROOT / "docs" / "explainer-spec" / "examples", ROOT / "tests" / "fixtures"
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
        self.assertEqual(deepzoom.SIM_VERSION, 12)

    def test_particles(self):
        sim = compile_to_simspec(load("cellular-respiration-basic"))
        self.assertEqual(sim["particles"], [{"part": None, "count_from": "n_atp", "color": "#D97757", "motion": "random_walk", "max": 30,
                                             "label": "ATP (energy)"}])   # the legend label (C1)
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


from tests.simrun import run, compile_expr   # helper: run(sim, seconds, h=0.01, set_params={}) -> env dict

class SimRunEvaluator(unittest.TestCase):
    def test_simrun_precedence(self):   # parity with expr.ts itself: tests/test_expr_corpus.py + web/src/live/expr.test.ts
        for src, want in (("1 + 2 * 3", 7), ("-2^2", -4), ("2^3^2", 512), ("(1 < 2) == 1", 1), ("0 || 1 && 0", 0),
                          ("1 ? 2 : 3 ? 4 : 5", 2), ("!0 + 1", 2), ("-7 % 3", -1), ("round(-2.5)", -2),
                          ("clamp(5, 0, 1) + step(0) + min(3, 1, 2)", 2), ("x + pi*0", 0)):
            self.assertAlmostEqual(compile_expr(src)({}), want, msg=src)
        with self.assertRaises(ValueError): compile_expr("foo(1)")
        with self.assertRaises(ValueError): compile_expr("1 +")
        with self.assertRaises(ValueError): compile_expr("1 < 2 == 1")   # comparisons do not chain in expr.ts
    def test_track_min_fails_on_a_runaway_state(self):
        sim = {"state": [{"id": "x", "init": 5}], "equations": {"x": "t > 1 ? sqrt(-1) : -0.1"}}
        with self.assertRaisesRegex(AssertionError, r"non-finite state x = nan at t = 1\.0"): run(sim, 3, track_min=True)
        self.assertAlmostEqual(run(sim, 0.5, track_min=True)["__min__"]["x"], 4.95)   # before the blow-up it still tracks
        self.assertTrue(math.isnan(run(sim, 3)["x"]))   # without track_min the caller checks the values itself

class CompileBiology(unittest.TestCase):
    def test_respiration_with_oxygen(self):
        sim = compile_to_simspec(load("cellular-respiration"))
        env = run(sim, 120, set_params={"stage": 2})
        self.assertAlmostEqual(env["n_atp"], 30, delta=0.5)
        self.assertAlmostEqual(env["n_co2"], 6, delta=0.2)
        self.assertAlmostEqual(env["n_h2o"], 12, delta=0.3)
        self.assertEqual(sim, golden("cellular-respiration", sim))
    def test_respiration_without_oxygen(self):
        env = run(compile_to_simspec(load("cellular-respiration")), 120, set_params={"stage": 2, "oxygen_on": 0})
        self.assertAlmostEqual(env["n_atp"], 2, delta=0.1)
    def test_stage_gates_later_steps(self):
        env = run(compile_to_simspec(load("cellular-respiration")), 60, set_params={"stage": 0})
        self.assertAlmostEqual(env["n_co2"], 0, delta=1e-6)
    def test_counts_never_negative(self):
        env = run(compile_to_simspec(load("photosynthesis")), 300, track_min=True)   # raises on a NaN/inf state
        self.assertGreaterEqual(min(env["__min__"].values()), -1e-6)
        self.assertTrue(all(math.isfinite(env[k]) for k in env["__min__"]))
    def test_photosynthesis_golden_and_valid(self):
        sim = compile_to_simspec(load("photosynthesis"))
        deepzoom.validate_spec(sim, [], strict=True)
        self.assertEqual(sim, golden("photosynthesis", sim))
    def test_transition_events(self):
        s = load("pendulum")
        s["processes"].append({"id": "gate", "label": "Gate", "type": "transition", "of": "bob",
                               "states": ["closed", "open"], "initial": "closed",
                               "transitions": [{"from": "closed", "to": "open", "after": 1}]})
        sim = compile_to_simspec(s)
        self.assertIn({"id": "st_gate", "init": 0}, [{k: x[k] for k in ("id", "init")} for x in sim["state"]])
        self.assertEqual(run(sim, 2)["st_gate"], 1)

    # --- beyond the brief: the exact compiled forms and the controller's rulings
    def test_respiration_stage_param_and_gated_atp(self):
        sim = compile_to_simspec(load("cellular-respiration"))
        stage = next(p for p in sim["params"] if p["id"] == "stage")
        self.assertEqual((stage["min"], stage["max"], stage["value"], stage["widget"]), (0, 2, 0, "stepper"))
        self.assertEqual(stage["options"], ["Glycolysis (cytoplasm)", "Krebs cycle (mitochondrial matrix)",
                                            "Electron transport chain (inner membrane)"])
        rt = {d["id"]: d["expr"] for d in sim["derived"]}
        for k, pid in enumerate(("glycolysis", "krebs", "etc")):
            self.assertIn(f"step(stage - {k} + 0.5)", rt[f"rt_{pid}"])
            self.assertIn(f"rt_{pid}", sim["equations"]["n_atp"])
        self.assertEqual(sim["equations"]["n_glucose"], "-rt_glycolysis")
        self.assertEqual(rt["rt_glycolysis"], "((1)*(clamp(n_glucose/1, 0, 1)))*step(stage - 0 + 0.5)")
        self.assertIn("min(clamp(n_pyruvate/2, 0, 1), clamp(n_h2o/6, 0, 1))", rt["rt_krebs"])
        says = {e["when"]: e["say"] for e in sim["events"]}
        self.assertTrue(says["stage == 2 && t > 0"].startswith("Finally, oxygen"))   # rises after load, on its own stage only
        self.assertTrue(says["!oxygen_on"].startswith("Without oxygen"))
    def test_auto_sequence_is_derived_from_time(self):
        sim = compile_to_simspec(load("photosynthesis"))
        self.assertIn({"id": "stage", "label": "Two stages", "unit": "", "expr": "min(floor(t/8), 1)"}, sim["derived"])   # 8 s per stage
        self.assertNotIn("stage", [p["id"] for p in sim["params"]])
        self.assertAlmostEqual(run(sim, 3)["n_glucose"], 0, delta=1e-9)   # the Calvin cycle waits for stage 1
    def test_narration_merges_into_silent_event(self):
        s = load("cellular-respiration"); ev = next(p for p in s["processes"] if p["id"] == "no_oxygen")
        del ev["say"]; s["narration"].append({"at": "no_oxygen", "say": "No oxygen now."})
        self.assertIn({"when": "!oxygen_on", "set": {"n_o2": "0"}, "say": "No oxygen now."}, compile_to_simspec(s)["events"])
    def test_examples_pass_strict_validate_spec(self):
        for name, keys in (("cellular-respiration", []), ("cellular-respiration-basic", []), ("photosynthesis", []),
                           ("pendulum", ["pivot", "string", "bob"])):
            sim = compile_to_simspec(load(name))
            out = deepzoom.validate_spec(sim, keys, strict=True)
            for k in ("state", "derived", "params", "events"):
                self.assertEqual(len(out[k]), len(sim.get(k, [])), f"{name}.{k}")
    def test_too_many_derived_rejected(self):
        from explainer import SpecError
        s = load("pendulum"); s["meta"]["depth"] = "deep"   # 4 transitions x 7 states -> 28 derived flags > 24
        s["processes"] += [{"id": f"g{i}", "label": "G", "type": "transition", "of": "bob", "states": list("abcdefg"),
                            "initial": "a", "transitions": [{"from": "a", "to": "b"}]} for i in range(4)]
        with self.assertRaisesRegex(SpecError, "derived"): compile_to_simspec(s)

    def _membrane(self, mode, rules=None):
        s = load("pendulum")
        s["objects"] += [{"id": "inside", "label": "Inside", "kind": "compartment"},
                         {"id": "outside", "label": "Outside", "kind": "compartment"},
                         {"id": "na", "label": "Sodium", "kind": "ion"}]
        s["quantities"] += [{"id": "na_in", "label": "Na in", "unit": "", "role": "count", "of": "na", "in": "inside", "init": 10},
                            {"id": "na_out", "label": "Na out", "unit": "", "role": "count", "of": "na", "in": "outside", "init": 0}]
        s["processes"].append({"id": "leak", "label": "Leak", "type": "transport", "species": "na",
                               "from": "inside", "to": "outside", "mode": mode, "rate": "0.5"})
        if rules:
            s["meta"]["depth"] = "deep"
            s["processes"].append({"id": "pop", "label": "Pop", "type": "agents", "of": "na", "count": "na_out", "rules": rules})
        return s
    def test_transport_passive_and_active(self):
        sim = compile_to_simspec(self._membrane("passive"))
        self.assertEqual(sim["equations"]["na_in"], "-rt_leak")
        self.assertEqual(sim["equations"]["na_out"], "rt_leak")
        self.assertEqual(next(d["expr"] for d in sim["derived"] if d["id"] == "rt_leak"), "(0.5)*(na_in - na_out)")
        env = run(sim, 30, track_min=True)
        self.assertAlmostEqual(env["na_in"], 5, delta=1e-3); self.assertAlmostEqual(env["na_in"] + env["na_out"], 10)
        self.assertGreaterEqual(min(env["__min__"]["na_in"], env["__min__"]["na_out"]), -1e-6)
        sim = compile_to_simspec(self._membrane("active"))
        self.assertEqual(next(d["expr"] for d in sim["derived"] if d["id"] == "rt_leak"), "(0.5)*clamp(na_in, 0, 1)")
        env = run(sim, 60, track_min=True)
        self.assertAlmostEqual(env["na_out"], 10, delta=1e-3); self.assertGreaterEqual(env["__min__"]["na_in"], -1e-6)
    def test_agents_per_capita(self):
        sim = compile_to_simspec(self._membrane("passive", rules=[
            {"kind": "birth", "rate": "0.2"}, {"kind": "death", "rate": "0.1"}, {"kind": "death", "rate": "0.3", "when": "t > 100"}]))
        self.assertEqual(sim["equations"]["na_out"], "(rt_leak) + (na_out*rt_pop)")
        self.assertEqual(next(d["expr"] for d in sim["derived"] if d["id"] == "rt_pop"),
                         "((0.2)) - ((0.1) + (0.3)*(t > 100 ? 1 : 0))")

    def test_equations_are_short_and_each_process_has_a_rate(self):
        sim = compile_to_simspec(load("cellular-respiration"))
        self.assertTrue(all(len(e) <= 120 for e in sim["equations"].values()), {k: len(e) for k, e in sim["equations"].items()})
        ids = {d["id"] for d in sim["derived"]}
        self.assertTrue({"rt_glycolysis", "rt_krebs", "rt_etc"} <= ids)
    def test_plot_against_time_becomes_series(self):
        s = load("pendulum"); s["views"]["plots"] = [{"title": "Angle", "x": "t", "y": "theta"}]
        self.assertEqual(compile_to_simspec(s)["plots"], [{"title": "Angle", "series": ["theta"]}])
    def test_rt_prefix_is_reserved(self):
        from explainer import SpecError
        s = load("pendulum"); s["quantities"].append({"id": "rt_x", "label": "X", "unit": "", "role": "derived", "expr": "1"})
        with self.assertRaisesRegex(SpecError, "reserved"): compile_to_simspec(s)

    def _gate(self, n):
        s = load("pendulum")   # 1 event of its own + n transitions on a two-state gate
        s["processes"].append({"id": "gate", "label": "Gate", "type": "transition", "of": "bob", "states": ["a", "b"],
                               "initial": "a", "transitions": [{"from": "a" if i % 2 == 0 else "b", "to": "b" if i % 2 == 0 else "a",
                                                                "after": i + 1} for i in range(n)]})
        return s
    def test_many_events_survive_validate_spec(self):
        sim = compile_to_simspec(self._gate(9))
        self.assertEqual(len(sim["events"]), 10)
        out = deepzoom.validate_spec(sim, ["pivot", "string", "bob"], strict=True)
        self.assertEqual(len(out["events"]), 10)
    def test_too_many_events_rejected(self):
        from explainer import SpecError
        with self.assertRaisesRegex(SpecError, "events: 25 > 24"): compile_to_simspec(self._gate(24))
