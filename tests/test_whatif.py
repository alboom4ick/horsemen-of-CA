"""api_whatif (merge, slider widening, rejected-patch fallback, the locked explainer rules) and api_simulate (repair,
lenient fallback, cache). Gemini is faked; nothing touches the network or the real cache."""
import copy, json, tempfile, unittest
from pathlib import Path
from unittest import mock

import deepzoom

FX = Path(__file__).resolve().parent / "fixtures"
PENDULUM = json.loads((FX / "pendulum.simspec.json").read_text(encoding="utf-8"))
RESPIRATION = json.loads((FX / "cellular-respiration.simspec.json").read_text(encoding="utf-8"))
PARTS = ["pivot", "string", "bob"]
STILL = {**RESPIRATION, "particles": []}   # nothing animates: no bindings, particles, flows or vectors


def fake(*answers):
    q = [copy.deepcopy(a) for a in answers]
    return mock.patch.object(deepzoom, "gemini", side_effect=lambda *a, **k: q.pop(0))


def no_gemini():
    return mock.patch.object(deepzoom, "gemini", side_effect=AssertionError("Gemini must not be called"))


def sent(g, i):   # the text of the i-th Gemini call
    return str(g.call_args_list[i])


def repair(g, i):   # the (previous answer, what was wrong) the i-th Gemini call sent back, or None
    c = g.call_args_list[i]
    return c.kwargs.get("repair", c.args[4] if len(c.args) > 4 else None)


class Base(unittest.TestCase):
    def setUp(self):
        deepzoom.KEYS["gemini"] = "test"
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = Path(tmp.name)
        for p in (mock.patch.object(deepzoom, "CACHE", self.cache), mock.patch.object(deepzoom, "log")):
            p.start()
            self.addCleanup(p.stop)

    def whatif(self, *answers, spec=None, parts=PARTS, locked=False):
        with fake(*answers) as g:
            r = deepzoom.api_whatif({"spec": copy.deepcopy(spec or PENDULUM), "parts": parts, "question": "what if?",
                                     "locked": locked})
        return r, g

    @staticmethod
    def param(spec, i):
        return next(p for p in spec["params"] if p["id"] == i)


class Unlocked(Base):
    def test_value_beyond_the_range_widens_the_slider(self):
        r, _ = self.whatif({"say": "On a planet with twice Jupiter's gravity.", "params": {"g": 49.6, "len": 0.1}})
        g, ln = self.param(r["spec"], "g"), self.param(r["spec"], "len")
        self.assertEqual((g["value"], g["min"], g["max"]), (49.6, 1, 49.6))
        self.assertEqual((ln["value"], ln["min"], ln["max"]), (0.1, 0.1, 3))
        self.assertTrue(r["applied"])
        self.assertEqual(r["say"], "On a planet with twice Jupiter's gravity.")
        self.assertEqual(self.param(PENDULUM, "g")["value"], 9.81)   # the request's spec is not modified in place

    def test_unknown_or_non_numeric_values_are_ignored(self):
        r, _ = self.whatif({"say": "ok", "params": {"nope": 3, "g": "strong", "c": None}})
        self.assertEqual([p["value"] for p in r["spec"]["params"]], [p["value"] for p in PENDULUM["params"]])

    def test_patch_merges_ids_and_replaces_lists(self):
        r, _ = self.whatif({"say": "Added the bob's speed and a warning.", "patch": {
            "params": [{"id": "g", "label": "Gravity (changed)"}],
            "derived": [{"id": "speed", "label": "Speed", "unit": "m/s", "expr": "abs(omega)*len"}],
            "equations": {"omega": "-(g/len)*sin(theta) - 2*c*omega"},
            "events": [{"when": "abs(theta) > 1", "say": "Far out!"}]}})
        s = r["spec"]
        g = self.param(s, "g")
        self.assertEqual((g["label"], g["value"], g["min"], g["max"]), ("Gravity (changed)", 9.81, 1, 25))   # merged
        self.assertEqual([d["id"] for d in s["derived"]], ["period", "speed"])                             # appended
        self.assertEqual(s["equations"], {"theta": "omega", "omega": "-(g/len)*sin(theta) - 2*c*omega"})   # by state id
        self.assertEqual(s["events"], [{"when": "abs(theta) > 1", "say": "Far out!", "set": {}}])            # replaced
        self.assertEqual(s["bindings"], PENDULUM["bindings"])                                               # untouched
        self.assertTrue(r["applied"])

    def test_new_param_is_appended(self):
        r, _ = self.whatif({"say": "Air drag added.", "patch": {
            "params": [{"id": "k_air", "label": "Air drag", "unit": "1/s", "min": 0, "max": 2, "value": 0.4}],
            "equations": {"omega": "-(g/len)*sin(theta) - (c + k_air)*omega"}}})
        self.assertEqual([p["id"] for p in r["spec"]["params"]], ["g", "len", "c", "k_air"])
        self.assertIn("k_air", r["spec"]["equations"]["omega"])

    def test_odd_patch_items_are_ignored_not_a_500(self):
        r, _ = self.whatif({"say": "ok", "patch": {"state": [{"id": ["x"]}, {"id": ""}, {"id": 5}, "junk", None],
                                                  "params": "nope", "equations": ["x"]}})
        self.assertEqual([x["id"] for x in r["spec"]["state"]], ["theta", "omega"])
        self.assertTrue(r["applied"])

    def test_rejected_patch_keeps_the_slider_change_and_says_so(self):
        bad = {"say": "Gravity now follows fabs.", "params": {"g": 3}, "patch": {"equations": {"omega": "fabs(theta)"}}}
        r, g = self.whatif(bad, bad)
        self.assertEqual(g.call_count, 2)
        prev, fix = repair(g, 1)   # Gemini sees its own answer as its earlier turn, plus the validator's error
        self.assertEqual(prev, bad)
        self.assertIn("Your answer was rejected", fix)
        self.assertIn("fabs", fix)
        self.assertIsNone(repair(g, 0))
        self.assertFalse(r["applied"])
        self.assertTrue(r["say"].startswith("I couldn't build that change into the model (unknown function 'fabs'"), r["say"])
        self.assertTrue(r["say"].endswith("I only changed the slider values."), r["say"])
        self.assertNotIn("Gravity now follows", r["say"])   # Gemini's claim is gone
        self.assertEqual(self.param(r["spec"], "g")["value"], 3)
        self.assertEqual(r["spec"]["equations"], PENDULUM["equations"])

    def test_repaired_on_the_second_try(self):
        bad = {"say": "x", "patch": {"equations": {"omega": "fabs(theta)"}}}
        good = {"say": "Damping doubled.", "patch": {"equations": {"omega": "-(g/len)*sin(theta) - 2*c*omega"}}}
        r, g = self.whatif(bad, good)
        self.assertEqual(g.call_count, 2)
        self.assertTrue(r["applied"])
        self.assertEqual((r["say"], r["spec"]["equations"]["omega"]), ("Damping doubled.", "-(g/len)*sin(theta) - 2*c*omega"))

    def test_rejected_patch_without_values_changes_nothing(self):
        bad = {"say": "I removed the swinging.", "patch": {"bindings": []}}   # the picture would stop moving
        r, _ = self.whatif(bad, bad)
        self.assertFalse(r["applied"])
        self.assertTrue(r["say"].startswith("I couldn't build that change into the model (no valid binding"), r["say"])
        self.assertTrue(r["say"].endswith("Nothing changed."))
        self.assertEqual(r["spec"]["bindings"], PENDULUM["bindings"])

    def test_non_object_answers(self):
        r, g = self.whatif("just text", ["a list"])
        self.assertEqual(g.call_count, 2)
        self.assertFalse(r["applied"])
        self.assertTrue(r["say"].endswith("Nothing changed."))
        self.assertEqual(r["spec"], deepzoom.validate_spec(PENDULUM, PARTS))
        self.assertEqual((r["state"], r["restart"]), ({}, False))

    def test_state_values_are_filtered(self):
        r, _ = self.whatif({"say": "Pulled back.", "state": {"theta": 0.5, "omega": "fast", "len": 2, "nope": 1},
                            "restart": True})
        self.assertEqual(r["state"], {"theta": 0.5})   # state ids with numbers only; len is a param
        self.assertIs(r["restart"], True)

    def test_pure_question_changes_nothing(self):
        r, _ = self.whatif({"say": "Because gravity pulls the bob back."})
        self.assertEqual(r["spec"], deepzoom.validate_spec(PENDULUM, PARTS))
        self.assertTrue(r["applied"])
        self.assertNotIn("needs_approval", r)

    def test_bad_spec_is_400(self):
        for spec, parts in (("x", []), ({"state": []}, []), (STILL, ["cell"])):   # last: parts but nothing moves
            with self.subTest(spec=str(spec)[:30]), no_gemini(), self.assertRaises(deepzoom.ApiError) as e:
                deepzoom.api_whatif({"spec": copy.deepcopy(spec), "parts": parts, "question": "?"})
            self.assertEqual(e.exception.status, 400)


class Locked(Base):
    def test_events_survive_and_bindings_merge_per_part_and_attr(self):
        r, _ = self.whatif({"say": "More damping, and the bob glows with speed.", "params": {"c": 0.5}, "patch": {
            "events": [],
            "bindings": [{"part": "bob", "attr": "fill", "expr": "abs(omega)", "range": [0, 3], "colors": ["#000000", "#FF0000"]},
                         {"part": "string", "attr": "rotate", "expr": "deg(theta)*1", "origin": [0, 0]}]}}, locked=True)
        s = r["spec"]
        self.assertEqual(s["events"], PENDULUM["events"])   # approved events are never replaced by a patch
        self.assertEqual([(b["part"], b["attr"]) for b in s["bindings"]], [("string", "rotate"), ("bob", "rotate"), ("bob", "fill")])
        self.assertEqual(s["bindings"][0]["expr"], "deg(theta)*1")
        self.assertEqual(self.param(s, "c")["value"], 0.5)
        self.assertTrue(r["applied"])

    def test_equation_of_an_existing_state_applies(self):
        r, _ = self.whatif({"say": "Oxygen is never used up now.", "patch": {"equations": {"n_o2": "0"}}},
                           spec=RESPIRATION, parts=[], locked=True)
        self.assertEqual(r["spec"]["equations"]["n_o2"], "0")
        self.assertTrue(r["applied"])

    def test_new_param_needs_approval(self):
        ans = {"say": "Temperature added.", "params": {"oxygen_on": 0}, "patch": {
            "params": [{"id": "temp_c", "label": "Temperature", "unit": "C", "min": 0, "max": 50, "value": 37}]}}
        r, _ = self.whatif(ans, ans, spec=RESPIRATION, parts=[], locked=True)
        self.assertEqual(r["needs_approval"], ["temp_c"])
        self.assertFalse(r["applied"])
        for text in ("Temperature", "temp_c", "Rebuild model"):
            self.assertIn(text, r["say"])
        self.assertNotIn("Temperature added.", r["say"])   # never claims the change it could not make
        self.assertNotIn("temp_c", [p["id"] for p in r["spec"]["params"]])
        self.assertEqual(self.param(r["spec"], "oxygen_on")["value"], 0)   # the slider value itself is kept
        # C3: the 'Rebuild model' sentence is appended to the honest one, so the learner still hears that oxygen went off
        self.assertIn("only changed the slider values", r["say"])

    def test_new_state_needs_approval_even_when_the_patch_is_rejected(self):
        ans = {"say": "Lactate added.", "patch": {"state": [{"id": "n_lactate", "label": "Lactate", "init": 0}],
                                                  "equations": {"n_lactate": "1", "n_atp": "n_lactate*2"}}}
        r, g = self.whatif(ans, ans, spec=RESPIRATION, parts=[], locked=True)
        self.assertEqual(g.call_count, 2)   # n_atp uses the dropped id: rejected twice
        self.assertEqual(r["needs_approval"], ["n_lactate"])
        self.assertEqual(r["spec"]["equations"], deepzoom.validate_spec(RESPIRATION, [])["equations"])
        self.assertIn("Rebuild model", r["say"])

    def test_picture_with_parts_needs_no_binding_when_locked(self):
        r, _ = self.whatif({"say": "Oxygen off.", "params": {"oxygen_on": 0}}, spec=STILL, parts=["cell", "nucleus"],
                           locked=True)   # unlocked, the same request is a 400 (test_bad_spec_is_400)
        self.assertTrue(r["applied"])
        self.assertEqual((r["spec"]["bindings"], r["spec"]["particles"]), ([], []))
        self.assertEqual(self.param(r["spec"], "oxygen_on")["value"], 0)


PICTURE = {"parts": [{"key": k, "name": k.title()} for k in PARTS], "title": "Pendulum", "topic": "physics",
           "brief": "Swing it on the Moon.", "key": "level-1"}


class LockedFinalReview(Base):
    """Final-review regressions: a locked what-if never changes the approved model behind the learner's back."""
    def test_needs_approval_returns_only_slider_changes(self):
        ans = {"say": "Heat added.", "params": {"oxygen_on": 0}, "patch": {
            "state": [{"id": "heat", "label": "Heat", "init": 0}], "equations": {"heat": "1", "n_glucose": "0"}}}
        r, _ = self.whatif(ans, ans, spec=RESPIRATION, parts=[], locked=True)
        self.assertEqual(r["needs_approval"], ["heat"])
        self.assertFalse(r["applied"])
        self.assertEqual(r["spec"]["equations"]["n_glucose"], "-rt_glycolysis")   # the rest of the patch is not applied
        self.assertEqual(self.param(r["spec"], "oxygen_on")["value"], 0)
        self.assertIn("only changed the slider values", r["say"])

    def test_removing_an_approved_event_is_not_claimed(self):
        ans = {"say": "Done: I removed the stop event, so the cell keeps going.", "patch": {"events": []}}
        r, _ = self.whatif(ans, ans, spec=RESPIRATION, parts=[], locked=True)
        self.assertEqual([e["when"] for e in r["spec"]["events"]], [e["when"] for e in RESPIRATION["events"]])
        self.assertNotIn("I removed the stop event", r["say"])
        self.assertIn("Rebuild model", r["say"])
        self.assertFalse(r["applied"])


class SanitizeFinalReview(unittest.TestCase):
    def test_data_image_href_only_on_image(self):
        out = deepzoom.sanitize_svg('<svg><use href="data:image/svg+xml;base64,AAA#x"/><image href="data:image/png;base64,B"/>'
                                    '<g data-part="bob"><!--Bob--><circle onload="x()" r="1"/></g></svg>')
        self.assertNotIn("data:image/svg+xml", out)
        self.assertIn('href="data:image/png;base64,B"', out)
        self.assertIn('data-part="bob"', out)
        self.assertIn("<!--Bob-->", out)
        self.assertNotIn("onload", out)


class Simulate(Base):
    def simulate(self, *answers, **req):
        with fake(*answers) as g:
            return deepzoom.api_simulate({**copy.deepcopy(PICTURE), **req}), g

    def test_picture_without_parts_is_422(self):
        for parts in ([], [{"key": ""}, "bob", {"name": "no key"}], None):
            with self.subTest(parts=parts), no_gemini(), self.assertRaises(deepzoom.ApiError) as e:
                deepzoom.api_simulate({"parts": parts})
            self.assertEqual(e.exception.status, 422)

    def test_valid_answer_is_cached_and_reused(self):
        out, g = self.simulate(PENDULUM)
        self.assertEqual(out, deepzoom.validate_spec(PENDULUM, PARTS))
        text = sent(g, 0)
        for s in ("EXPERIMENT BRIEF: Swing it on the Moon.", "LEVEL: Pendulum", '"key": "bob"'):
            self.assertIn(s, text)
        self.assertEqual(len(list(self.cache.glob("sim_*.json"))), 1)
        with no_gemini():
            self.assertEqual(deepzoom.api_simulate(copy.deepcopy(PICTURE)), out)   # from the cache
        again, g = self.simulate(PENDULUM, fresh=True)                             # fresh: asks again
        self.assertEqual((g.call_count, again), (1, out))
        other, g = self.simulate(PENDULUM, parts=[{"key": k} for k in PARTS + ["floor"]])   # other parts: another entry
        self.assertEqual(g.call_count, 1)
        self.assertEqual(len(list(self.cache.glob("sim_*.json"))), 2)

    def test_broken_cache_entry_is_rebuilt(self):
        self.simulate(PENDULUM)
        f = next(self.cache.glob("sim_*.json"))
        f.write_text(json.dumps({"state": []}))   # valid JSON, but no model in it
        out, g = self.simulate(PENDULUM)
        self.assertEqual(g.call_count, 1)
        self.assertEqual(out["equations"], PENDULUM["equations"])

    def test_rejected_answer_is_repaired_with_the_error(self):
        bad = copy.deepcopy(PENDULUM)
        bad["bindings"].append({"part": "wheel", "attr": "rotate", "expr": "theta"})
        out, g = self.simulate(bad, PENDULUM)
        self.assertEqual(g.call_count, 2)
        prev, fix = repair(g, 1)
        self.assertEqual(prev, bad)   # the whole previous answer, not a truncated copy
        self.assertIn("Your SimSpec was rejected", fix)
        self.assertIn("wheel", fix)
        self.assertEqual(len(out["bindings"]), 2)

    def test_two_rejections_fall_back_to_the_valid_core(self):
        bad = copy.deepcopy(PENDULUM)
        bad["bindings"].append({"part": "wheel", "attr": "rotate", "expr": "theta"})
        out, g = self.simulate(bad, bad)
        self.assertEqual(g.call_count, 2)
        self.assertEqual([b["part"] for b in out["bindings"]], ["string", "bob"])   # the broken binding is dropped
        with no_gemini():
            self.assertEqual(deepzoom.api_simulate(copy.deepcopy(PICTURE)), out)   # and the result is cached

    def test_hopeless_answers_are_502(self):
        still = copy.deepcopy(PENDULUM)
        for k in ("bindings", "trails", "particles"):
            still[k] = []
        for answers in (({"state": []}, {"state": []}), ("text", ["list"]), (still, still)):   # last: nothing moves
            with self.subTest(answers=str(answers)[:40]), self.assertRaises(deepzoom.ApiError) as e:
                self.simulate(*answers)
            self.assertEqual(e.exception.status, 502)
        self.assertEqual(list(self.cache.glob("sim_*.json")), [])   # nothing broken is cached


if __name__ == "__main__":
    unittest.main()
