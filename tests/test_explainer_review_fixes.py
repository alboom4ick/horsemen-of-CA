"""Regression tests for the final whole-branch review of the ExplainerSpec feature."""
import copy, json, tempfile, unittest
from pathlib import Path
from unittest import mock
import deepzoom
import explainer
from explainer import SpecError, check_lock, compile_to_simspec, validate_explainer, validate_skeleton
from tests.test_explainer_api import EX, FX, RESP, SKEL, fake   # EX/FX: absolute, built from the file's location

def load(n): return json.loads((EX / f"{n}.json").read_text())
def sk(): return copy.deepcopy(SKEL)
def resp(): return copy.deepcopy(RESP)


class TempCache(unittest.TestCase):
    def setUp(self):
        deepzoom.KEYS["gemini"] = "test"
        self._tmp = tempfile.TemporaryDirectory()
        self._cache = mock.patch.object(deepzoom, "CACHE", Path(self._tmp.name))
        self._cache.start()
    def tearDown(self):
        self._cache.stop(); self._tmp.cleanup()


class SkeletonShape(TempCache):
    def test_skeleton_without_scope_and_goals_is_coerced(self):
        s = sk(); del s["scope"]; del s["learning_goals"]; del s["meta"]["title"]
        out = validate_skeleton(s)
        self.assertEqual(out["learning_goals"], [])
        self.assertEqual(out["scope"], {"includes": [], "excludes": [], "simplifications": []})
        self.assertEqual(out["meta"]["title"], "")
    def test_skeleton_scope_without_lists_is_coerced(self):
        s = sk(); s["scope"] = {"includes": ["x"]}
        self.assertEqual(validate_skeleton(s)["scope"], {"includes": ["x"], "excludes": [], "simplifications": []})
    def test_skeleton_wrong_shapes_rejected(self):
        for path, bad in ((("scope",), "nothing"), (("scope", "excludes"), "fermentation"), (("scope", "excludes"), [1]),
                          (("learning_goals",), "goal"), (("learning_goals",), [{"g": 1}]), (("meta", "title"), 5),
                          (("meta", "topic"), ["x"])):
            s = sk(); tgt = s
            for k in path[:-1]: tgt = tgt[k]
            tgt[path[-1]] = bad
            with self.assertRaisesRegex(SpecError, path[-1]): validate_skeleton(s)
    def test_skeleton_non_string_label_rejected(self):
        for key in ("objects", "processes", "controls"):
            for bad in (5, None, "", ["a"]):
                s = sk(); s[key][0]["label"] = bad
                with self.assertRaisesRegex(SpecError, rf"{key}\[0\]\.label"): validate_skeleton(s)
    def test_skeleton_label_too_long_rejected(self):
        s = sk(); s["objects"][0]["label"] = "x" * 41
        with self.assertRaisesRegex(SpecError, r"objects\[0\]\.label"): validate_skeleton(s)
        s = sk(); s["processes"][0]["label"] = "x" * 60
        validate_skeleton(s)   # process labels (stepper options) may be up to 60
        s["processes"][0]["label"] = "x" * 61
        with self.assertRaisesRegex(SpecError, r"processes\[0\]\.label"): validate_skeleton(s)
    def test_spec_label_limits_match_schema(self):
        s = load("cellular-respiration"); s["quantities"][0]["label"] = "q" * 41
        with self.assertRaisesRegex(SpecError, r"quantities\[0\]\.label"): validate_explainer(s)
        s = load("cellular-respiration"); s["processes"][0]["label"] = "p" * 61
        with self.assertRaisesRegex(SpecError, r"processes\[0\]\.label"): validate_explainer(s)
    def test_propose_repairs_bad_shape(self):
        bad = sk(); bad["scope"] = {"excludes": "fermentation"}
        with fake(bad, SKEL) as g: r = deepzoom.api_explainer_propose({"topic": "respiration", "parts": [], "depth": "deep"})
        self.assertIn("scope.excludes", str(g.call_args_list[1]))
        self.assertIsInstance(r["skeleton"]["scope"]["excludes"], list)

    def test_cross_list_duplicate_id_rejected(self):
        s = sk(); s["controls"].append({"id": "glucose", "label": "Glucose supply", "widget": "slider"})
        with self.assertRaisesRegex(SpecError, "'glucose'"): validate_skeleton(s)
        s = sk(); s["processes"][0]["id"] = "atp"
        with self.assertRaisesRegex(SpecError, "'atp'"): validate_skeleton(s)
    def test_propose_prompt_states_one_namespace(self):
        self.assertIn("never the same id", explainer.SYSTEM_PROPOSE)


class LockAndScope(TempCache):
    def test_learner_exclude_enforced_at_compile(self):
        s = sk(); s["scope"]["excludes"] = s["scope"]["excludes"] + ["lactate"]
        bad = resp(); bad["narration"][0]["say"] += " Lactate is not made here."
        with fake(bad, resp()) as g:
            r = deepzoom.api_explainer_compile({"skeleton": s, "parts": [], "key": "x1", "fresh": True})
        self.assertIn("lactate", str(g.call_args_list[1]))
        self.assertIn("lactate", r["explainer"]["scope"]["excludes"])
    def test_lock_scope_union_dedupes_case_insensitively(self):
        spec = {"scope": {"excludes": ["Fermentation", "lipids"]}}
        out = explainer.lock_scope(spec, {"scope": {"excludes": ["fermentation", "Lactate", "lactate"]}})
        self.assertEqual(out["scope"]["excludes"], ["fermentation", "Lactate", "lipids"])
        self.assertEqual(spec["scope"]["excludes"], ["Fermentation", "lipids"])   # input untouched
        self.assertEqual(explainer.lock_scope({}, {"scope": {"excludes": ["x"]}})["scope"]["excludes"], ["x"])
    def test_whole_word_exclude(self):
        s = load("cellular-respiration"); s["scope"]["excludes"].append("O2")
        s["objects"] = [o for o in s["objects"]]   # 'Carbon dioxide', ... ; put CO2 in a label
        next(o for o in s["objects"] if o["id"] == "co2")["label"] = "CO2"
        validate_explainer(s)   # 'O2' must not match inside 'CO2'
        next(o for o in s["objects"] if o["id"] == "o2")["label"] = "O2 gas"
        with self.assertRaisesRegex(SpecError, "excluded term 'o2'"): validate_explainer(s)
    def test_missing_approved_id_rejected(self):
        s = resp(); s["objects"] = [o for o in s["objects"] if o["id"] != "pyruvate"]
        with self.assertRaisesRegex(SpecError, "pyruvate"): check_lock(s, SKEL)
        s = resp(); s["processes"] = [p for p in s["processes"] if p["id"] != "no_oxygen"]
        with self.assertRaisesRegex(SpecError, "no_oxygen"): check_lock(s, SKEL)
        s = resp(); s["controls"] = []
        with self.assertRaisesRegex(SpecError, "oxygen_on"): check_lock(s, SKEL)
        check_lock(resp(), SKEL)   # the full answer is fine


class ShapesNeverCrash(TempCache):
    def _agents(self, rule):
        s = load("pendulum"); s["meta"]["depth"] = "deep"
        s["objects"].append({"id": "cells", "label": "Cells", "kind": "organism"})
        s["quantities"].append({"id": "n_cells", "label": "Cells", "unit": "", "role": "count", "of": "cells", "init": 10})
        s["processes"].append({"id": "pop", "label": "Growth", "type": "agents", "of": "cells", "count": "n_cells", "rules": [rule]})
        return s
    def test_agents_rule_without_rate_is_spec_error(self):
        with self.assertRaisesRegex(SpecError, r"rules\[0\]\.rate"): compile_to_simspec(self._agents({"kind": "birth"}))
        compile_to_simspec(self._agents({"kind": "birth", "rate": "0.1"}))
    def test_formula_must_be_string(self):
        s = load("cellular-respiration"); next(o for o in s["objects"] if o["id"] == "glucose")["formula"] = 6
        with self.assertRaisesRegex(SpecError, "formula"): validate_explainer(s)
    def test_reaction_n_must_be_positive(self):
        for n in (0, -2):
            s = load("cellular-respiration"); s["processes"][0]["reactants"][0]["n"] = n
            with self.assertRaisesRegex(SpecError, "n"): validate_explainer(s)
    def test_transition_after_must_be_nonnegative_number(self):
        for after in ("soon", -1, True):
            s = load("pendulum")
            s["processes"].append({"id": "gate", "label": "Gate", "type": "transition", "of": "bob", "states": ["a", "b"],
                                   "initial": "a", "transitions": [{"from": "a", "to": "b", "after": after}]})
            with self.assertRaisesRegex(SpecError, "after"): compile_to_simspec(s)
    def test_formula_6_is_repaired_not_500(self):
        bad = resp(); next(o for o in bad["objects"] if o["id"] == "glucose")["formula"] = 6
        with fake(bad, resp()) as g:
            r = deepzoom.api_explainer_compile({"skeleton": SKEL, "parts": [], "key": "x2", "fresh": True})
        self.assertIn("formula", str(g.call_args_list[1]))
        self.assertIn("n_atp", r["sim"]["equations"])
    def test_compile_repairs_on_type_and_key_error(self):
        real = explainer.compile_to_simspec
        for exc in (KeyError("rate"), TypeError("unsupported operand")):
            calls = [exc]
            def flaky(spec):
                if calls: raise calls.pop()
                return real(spec)
            with mock.patch.object(explainer, "compile_to_simspec", side_effect=flaky), fake(resp(), resp()) as g:
                r = deepzoom.api_explainer_compile({"skeleton": SKEL, "parts": [], "key": "x3", "fresh": True})
            self.assertEqual(len(g.call_args_list), 2)
            self.assertIn("rejected", str(g.call_args_list[1]))
            self.assertIn("n_atp", r["sim"]["equations"])
    def test_compile_type_error_twice_is_502(self):
        with mock.patch.object(explainer, "compile_to_simspec", side_effect=TypeError("boom")), fake(resp(), resp()), \
                self.assertRaises(deepzoom.ApiError) as e:
            deepzoom.api_explainer_compile({"skeleton": SKEL, "parts": [], "key": "x4", "fresh": True})
        self.assertEqual(e.exception.status, 502)


class CompileInputs(TempCache):
    def test_sim_brief_reaches_compile_prompt(self):
        with fake(resp()) as g:
            deepzoom.api_explainer_compile({"skeleton": SKEL, "parts": [], "key": "x5", "fresh": True,
                                            "brief": "Compare runners with and without oxygen." + "z" * 3000})
        text = str(g.call_args_list[0])
        self.assertIn("EXPERIMENT BRIEF: Compare runners with and without oxygen.", text)
        self.assertNotIn("z" * 2001, text)
    def test_compile_without_parts_ok(self):
        with fake(resp()):
            r = deepzoom.api_explainer_compile({"skeleton": SKEL, "parts": [], "key": "x6", "fresh": True})
        # no parts: no bindings, no particle pinned to a part, and the 'no valid binding' rule does not trip (C4)
        self.assertEqual(r["sim"]["bindings"], [])
        self.assertTrue(r["sim"]["particles"])
        self.assertTrue(all(p["part"] is None for p in r["sim"]["particles"]))
        self.assertIn("n_atp", r["sim"]["equations"])
    def test_compile_with_parts_but_nothing_bound_ok(self):
        # an explainer on a picture whose parts the model did not bind still compiles: need_binding=False (C4). Nothing
        # may animate here (no particles either), or the 'no valid binding' rule would never trip and the test pins nothing
        a = resp(); a["views"]["particles"] = []
        with fake(a, a):
            r = deepzoom.api_explainer_compile({"skeleton": SKEL, "parts": [{"key": "cell", "name": "Cell"}], "key": "x8", "fresh": True})
        self.assertEqual([r["sim"][k] for k in ("bindings", "particles", "flows", "vectors")], [[], [], [], []])
        self.assertIn("n_atp", r["sim"]["equations"])
    def test_compile_cache_goes_to_patched_dir(self):
        with fake(resp()):
            deepzoom.api_explainer_compile({"skeleton": SKEL, "parts": [], "key": "x7"})
        self.assertTrue(list(Path(self._tmp.name).glob("explainer_*.json")))


class Caps(unittest.TestCase):
    def test_stepper_option_41_plus_chars_intact(self):
        sim = compile_to_simspec(load("cellular-respiration"))
        out = deepzoom.validate_spec(sim, [], strict=True)
        stage = next(p for p in out["params"] if p["id"] == "stage")
        self.assertIn("Electron transport chain (inner membrane)", stage["options"])
        long = "x" * 80
        sim["params"][-1]["options"] = [long] * 3
        self.assertEqual(deepzoom.validate_spec(sim, [], strict=True)["params"][-1]["options"][0], long)
    def test_labels_fit_explainer_limit(self):
        sim = compile_to_simspec(load("cellular-respiration"))
        sim["state"][0]["label"] = "y" * 80
        self.assertEqual(deepzoom.validate_spec(sim, [], strict=True)["state"][0]["label"], "y" * 80)
    def test_event_say_300_chars_intact(self):
        sim = compile_to_simspec(load("cellular-respiration"))
        sim["events"][0]["say"] = "s" * 300
        self.assertEqual(deepzoom.validate_spec(sim, [], strict=True)["events"][0]["say"], "s" * 300)


class WhatIfWording(TempCache):
    def test_locked_whatif_names_the_real_button(self):
        sim = json.loads((FX / "cellular-respiration.simspec.json").read_text())
        ans = {"say": "Adding lactate.", "patch": {"state": [{"id": "n_lactate", "label": "Lactate", "init": 0}]}}
        with fake(ans): r = deepzoom.api_whatif({"spec": sim, "parts": [], "question": "add lactate", "locked": True})
        self.assertIn("Rebuild model", r["say"])
        self.assertNotIn("approve it to continue", r["say"])
        self.assertIn("n_lactate", r["say"])


if __name__ == "__main__":
    unittest.main()
