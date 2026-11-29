import copy, json, unittest
from pathlib import Path
from explainer import SpecError, atom_counts, validate_explainer

ROOT = Path(__file__).resolve().parent.parent   # not the working directory: the suite runs from anywhere
EX = ROOT / "docs" / "explainer-spec" / "examples"
def load(name): return json.loads((EX / f"{name}.json").read_text())

class Validate(unittest.TestCase):
    def test_examples_valid(self):
        for n in ("pendulum", "cellular-respiration", "cellular-respiration-basic", "photosynthesis"):
            validate_explainer(load(n))
    def test_depth_limits(self):
        s = load("cellular-respiration"); s["meta"]["depth"] = "moderate"
        with self.assertRaisesRegex(SpecError, "processes: 5 > 4 allowed at depth 'moderate'"): validate_explainer(s)
        s = load("pendulum"); s["meta"]["depth"] = "basic"
        with self.assertRaisesRegex(SpecError, "plots"): validate_explainer(s)
    def test_atom_counts(self):
        self.assertEqual(atom_counts("C6H12O6"), {"C": 6, "H": 12, "O": 6})
    def test_unbalanced_reaction(self):
        s = load("cellular-respiration")
        next(p for p in s["processes"] if p["id"] == "krebs")["products"][0]["n"] = 5
        with self.assertRaises(SpecError) as e: validate_explainer(s)
        self.assertIn("krebs", str(e.exception)); self.assertIn("C", str(e.exception))
    def test_bad_ids_rejected(self):
        s = load("pendulum"); s["objects"][0]["id"] = "Pivot Point"; s["objects"][1]["id"] = "bob"
        with self.assertRaises(SpecError) as e: validate_explainer(s)
        self.assertGreaterEqual(len(e.exception.errors), 2)   # bad pattern + duplicate 'bob'
    def test_undeclared_reference(self):
        s = load("cellular-respiration"); s["processes"][0]["where"] = "matrix"
        with self.assertRaisesRegex(SpecError, "matrix"): validate_explainer(s)
    def test_derived_cycle_rejected(self):
        s = load("pendulum")
        s["quantities"] += [{"id": "a", "label": "A", "unit": "1", "role": "derived", "expr": "b*2"},
                            {"id": "b", "label": "B", "unit": "1", "role": "derived", "expr": "a+1"}]
        with self.assertRaisesRegex(SpecError, "cycle"): validate_explainer(s)
    def test_excluded_term_rejected(self):
        s = load("cellular-respiration"); s["narration"][0]["say"] += " Then fermentation happens."
        with self.assertRaisesRegex(SpecError, "fermentation"): validate_explainer(s)
    def test_param_without_control_rejected(self):
        s = load("pendulum"); s["controls"] = [c for c in s["controls"] if c["quantity"] != "c"]
        with self.assertRaisesRegex(SpecError, "controls"): validate_explainer(s)
    def test_unknown_svg_part(self):
        with self.assertRaisesRegex(SpecError, "bob"): validate_explainer(load("pendulum"), part_keys=["pivot", "string"])
    def test_reserved_ids_rejected(self):
        for bad in ("stage", "t", "pi", "st_x", "tm_x"):
            s = load("pendulum"); s["objects"][0]["id"] = bad
            with self.assertRaisesRegex(SpecError, bad): validate_explainer(s)
    def test_transition_generated_ids_must_fit(self):
        s = load("pendulum")
        s["processes"].append({"id": "gate", "label": "Gate", "type": "transition", "of": "bob",
                               "states": ["open", "a_very_long_state_name"], "initial": "open",
                               "transitions": [{"from": "open", "to": "a_very_long_state_name", "after": 1}]})
        with self.assertRaisesRegex(SpecError, "gate_a_very_long_state_name"): validate_explainer(s)
    def test_limits_carry_label_and_word_ranges(self):
        from explainer import LIMITS_BY_DEPTH as L
        self.assertEqual((L["basic"]["labels_min"], L["basic"]["labels_max"], L["basic"]["words_min"],
                          L["basic"]["words_max"]), (3, 4, 30, 50))
        self.assertEqual((L["deep"]["narration"], L["deep"]["narration_chars"]), (8, 300))
    def test_matches_json_schema_when_available(self):
        try: from jsonschema import Draft202012Validator
        except ImportError: self.skipTest("jsonschema not installed")
        V = Draft202012Validator(json.loads((ROOT / "docs" / "explainer-spec" / "explainer-spec.schema.json").read_text()))
        for n in ("pendulum", "cellular-respiration", "cellular-respiration-basic", "photosynthesis"):
            self.assertEqual(list(V.iter_errors(load(n))), [])

class WrongTypes(unittest.TestCase):
    def check(self, s):
        with self.assertRaises(SpecError): validate_explainer(s)
    def test_wrong_types_raise_spec_error(self):
        def r(): return load("cellular-respiration")
        for key in ("where",):
            s = r(); s["processes"][0][key] = ["x"]; self.check(s)
        s = r(); s["processes"][0]["reactants"][0]["species"] = ["glucose"]; self.check(s)
        s = r(); s["controls"][0]["quantity"] = ["oxygen_on"]; self.check(s)
        s = r(); s["narration"][0]["at"] = ["start"]; self.check(s)
        for bad in ("2", None):
            s = r(); s["processes"][0]["reactants"][0]["n"] = bad; self.check(s)
        s = load("pendulum")
        s["processes"].append({"id": 5, "label": "Gate", "type": "transition", "of": "bob", "states": ["a", "b"],
                               "initial": "a", "transitions": [{"from": "a", "to": "b"}]})
        self.check(s)

class Presets(unittest.TestCase):
    def _spec(self, quantity, value):
        s = load("cellular-respiration"); s["quantities"].append(quantity)
        s["controls"].append({"quantity": quantity["id"], "widget": "slider", "label": "X"})
        s["presets"] = [{"label": "Normal Aerobic", "set": {quantity["id"]: value}}]
        return s
    def _bad(self, q, v):
        with self.assertRaises(SpecError) as e: validate_explainer(self._spec(q, v))
        msg = " ".join(e.exception.errors); self.assertIn("Normal Aerobic", msg); self.assertIn(q["id"], msg)
    def test_bad_param_bool_enum_values(self):
        self._bad({"id": "kx", "label": "K", "unit": "", "role": "param", "min": 0, "max": 2, "value": 1}, 5)
        self._bad({"id": "bx", "label": "B", "unit": "", "role": "bool", "value": True}, "on")
        self._bad({"id": "ex", "label": "E", "unit": "", "role": "enum", "values": ["a", "b"], "value": "a"}, "zzz")
    def test_true_and_enum_string_compile_and_pass_strict(self):
        import deepzoom
        from explainer import compile_to_simspec
        s = load("cellular-respiration"); s["meta"]["depth"] = "deep"
        s["quantities"] += [{"id": "bx", "label": "B", "unit": "", "role": "bool", "value": False},
                            {"id": "ex", "label": "E", "unit": "", "role": "enum", "values": ["a", "b"], "value": "a"}]
        s["controls"] += [{"quantity": "bx", "widget": "toggle", "label": "B"}, {"quantity": "ex", "widget": "select", "label": "E"}]
        s["presets"] = [{"label": "P", "set": {"bx": True, "ex": "b"}}]
        sim = compile_to_simspec(s)
        self.assertEqual(sim["presets"], [{"label": "P", "set": {"bx": 1, "ex": 1}}])
        self.assertEqual(len(deepzoom.validate_spec(sim, [], strict=True)["presets"]), 1)
