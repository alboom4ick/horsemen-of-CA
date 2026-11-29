"""Explainer validator/compiler fixes: chemistry formulas, numbers as expressions, generated ids, sequence gating and
narration, scope coverage, drawn pose, particle legend, plots and the law-only clock."""
import copy, json, math, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import deepzoom  # noqa: E402
import explainer  # noqa: E402
from explainer import SpecError, atom_counts, compile_to_simspec, validate_explainer  # noqa: E402
from tests.simrun import compile_expr  # noqa: E402

EX = ROOT / "docs" / "explainer-spec" / "examples"
PARTS = ["pivot", "string", "bob"]


def load(name):
    return json.loads((EX / f"{name}.json").read_text(encoding="utf-8"))


def neutralisation(balanced=True):
    """Ca(OH)2 + 2 HCl -> CaCl2 + 2 H2O on top of the basic respiration example's frame."""
    s = load("cellular-respiration")
    s["objects"] = [{"id": "limewater", "label": "Calcium hydroxide", "kind": "molecule", "formula": "Ca(OH)2"},
                    {"id": "hcl", "label": "Hydrochloric acid", "kind": "molecule", "formula": "HCl"},
                    {"id": "salt", "label": "Calcium chloride", "kind": "molecule", "formula": "CaCl2"},
                    {"id": "water", "label": "Water", "kind": "molecule", "formula": "H2O"}]
    s["quantities"] = [{"id": f"n_{o}", "label": o, "unit": "", "role": "count", "of": o, "init": 1}
                       for o in ("limewater", "hcl", "salt", "water")]
    s["processes"] = [{"id": "neut", "label": "Neutralisation", "type": "reaction", "rate": "1",
                       "reactants": [{"species": "limewater", "n": 1}, {"species": "hcl", "n": 2}],
                       "products": [{"species": "salt", "n": 1}, {"species": "water", "n": 2 if balanced else 1}],
                       "balance_check": ["Ca", "Cl", "O", "H"]}]
    s["controls"], s["presets"], s["narration"], s["views"] = [], [], [], {}
    s.pop("challenge", None)
    return s


class Formulas(unittest.TestCase):
    def test_groups_hydrates_and_charges(self):
        for f, want in (("C6H12O6", {"C": 6, "H": 12, "O": 6}), ("Ca(OH)2", {"Ca": 1, "O": 2, "H": 2}),
                        ("(NH4)2SO4", {"N": 2, "H": 8, "S": 1, "O": 4}), ("Al2(SO4)3", {"Al": 2, "S": 3, "O": 12}),
                        ("CuSO4·5H2O", {"Cu": 1, "S": 1, "O": 9, "H": 10}), ("CuSO4.5H2O", {"Cu": 1, "S": 1, "O": 9, "H": 10}),
                        ("K4[Fe(CN)6]", {"K": 4, "Fe": 1, "C": 6, "N": 6}), ("C₆H₁₂O₆", {"C": 6, "H": 12, "O": 6}),
                        ("SO4^2-", {"S": 1, "O": 4}), ("SO4²⁻", {"S": 1, "O": 4}), ("SO42-", {"S": 1, "O": 4}),
                        ("Fe3+", {"Fe": 1}), ("NH4+", {"N": 1, "H": 4}), ("NO3-", {"N": 1, "O": 3}), ("Cl-", {"Cl": 1}),
                        ("Pb(NO3)2", {"Pb": 1, "N": 2, "O": 6}), ("", {}), (None, {}),
                        # a complex ion's charge follows its ']': the digit is never a subscript there
                        ("[Cu(NH3)4]2+", {"Cu": 1, "N": 4, "H": 12}), ("[Fe(CN)6]4-", {"Fe": 1, "C": 6, "N": 6}),
                        ("[Ag(NH3)2]+", {"Ag": 1, "N": 2, "H": 6})):
            self.assertEqual(atom_counts(f), want, f)

    def test_balanced_reaction_with_a_group_passes(self):
        validate_explainer(neutralisation())
        with self.assertRaisesRegex(SpecError, "does not balance"):
            validate_explainer(neutralisation(balanced=False))


class NumbersAsExpressions(unittest.TestCase):
    def test_numeric_equation_and_derived_expr_compile(self):
        s = load("pendulum")
        s["processes"][0]["equations"]["omega"] = -9.81
        next(q for q in s["quantities"] if q["id"] == "period")["expr"] = 2.0
        sim = compile_to_simspec(s)
        self.assertEqual(sim["equations"]["omega"], "-9.81")
        self.assertEqual(next(d["expr"] for d in sim["derived"] if d["id"] == "period"), "2.0")
        deepzoom.validate_spec(sim, PARTS, strict=True)


def with_gate(states, extra_quantity=None):
    s = load("pendulum")
    s["processes"].append({"id": "gate", "label": "Gate", "type": "transition", "of": "bob", "states": states,
                           "initial": states[0], "transitions": [{"from": states[0], "to": states[-1], "after": 1}]})
    if extra_quantity:
        s["quantities"].append(extra_quantity)
    return s


class GeneratedIds(unittest.TestCase):
    def test_state_names_must_make_valid_ids(self):
        with self.assertRaisesRegex(SpecError, "half-open"):
            validate_explainer(with_gate(["closed", "half-open"]))
        with self.assertRaisesRegex(SpecError, "listed twice"):
            validate_explainer(with_gate(["closed", "open", "closed"]))

    def test_generated_id_may_not_replace_a_declared_quantity(self):
        q = {"id": "gate_open", "label": "Open?", "unit": "", "role": "derived", "expr": "theta > 0 ? 1 : 0"}
        with self.assertRaisesRegex(SpecError, "gate_open"):
            validate_explainer(with_gate(["closed", "open"], q))

    def test_two_transitions_may_not_generate_the_same_id(self):
        s = with_gate(["a_b", "c"])
        s["processes"].append({"id": "gate_a", "label": "Gate A", "type": "transition", "of": "bob", "states": ["b", "d"],
                               "initial": "b", "transitions": [{"from": "b", "to": "d", "after": 1}]})
        with self.assertRaisesRegex(SpecError, "gate_a_b"):
            validate_explainer(s)

    def test_sort_derived_refuses_duplicates(self):
        with self.assertRaisesRegex(SpecError, "used twice"):
            explainer._sort_derived([{"id": "a", "expr": "1"}, {"id": "a", "expr": "2"}])


def with_sequence(steps, advance="click", narration=None, time_scale=1):
    s = load("pendulum")
    s["meta"]["depth"] = "deep"
    s["processes"].append({"id": "coast", "label": "Coasting", "type": "event", "when": "abs(omega) < 0.01",
                           "say": "It stops for a moment."})
    s["processes"].append({"id": "stages", "label": "Stages", "type": "sequence", "steps": steps, "advance": advance})
    s["narration"] += narration or []
    s["clock"]["time_scale"] = time_scale
    return s


class Sequences(unittest.TestCase):
    def test_dynamics_and_event_steps_are_gated(self):
        sim = compile_to_simspec(with_sequence(["swing", "coast"]))
        self.assertEqual(sim["equations"]["omega"], "(-(g/len)*sin(theta) - c*omega)*step(stage - 0 + 0.5)")
        self.assertIn("(abs(omega) < 0.01) && stage >= 1", [e["when"] for e in sim["events"]])
        self.assertIn("abs(theta) > 1.5", [e["when"] for e in sim["events"]])   # not a step: ungated
        deepzoom.validate_spec(sim, PARTS, strict=True)

    def test_law_and_repeated_steps_rejected(self):
        s = with_sequence(["swing", "coast"])
        s["processes"].append({"id": "rule", "label": "Rule", "type": "law", "sets": {"period": "2*pi*sqrt(len/g)"}})
        s["processes"][-2]["steps"] = ["swing", "rule"]
        with self.assertRaisesRegex(SpecError, "a law holds at every stage"):
            validate_explainer(s)
        with self.assertRaisesRegex(SpecError, "listed twice"):
            validate_explainer(with_sequence(["swing", "swing"]))

    def test_step_narration_rises_after_load(self):
        """The browser takes ev.was = when(env) at load and speaks on a rising edge: step 0 must be false at t = 0."""
        n = [{"at": "swing", "say": "First it swings."}, {"at": "coast", "say": "Then it coasts."}]
        sim = compile_to_simspec(with_sequence(["swing", "coast"], narration=n))
        ev = {e["say"]: compile_expr(e["when"]) for e in sim["events"] if e["say"] in ("First it swings.", "Then it coasts.")}
        first, then = ev["First it swings."], ev["Then it coasts."]
        self.assertFalse(first({"stage": 0, "t": 0}))
        self.assertTrue(first({"stage": 0, "t": 0.02}))
        self.assertFalse(first({"stage": 1, "t": 5}))   # jumping ahead speaks only the stage you are on
        self.assertFalse(then({"stage": 0, "t": 5}))
        self.assertTrue(then({"stage": 1, "t": 5}))

    def test_fast_auto_sequence_speaks_step_zero(self):
        """At time_scale 0.001 stage 0 lasts 8 ms of simulated time: its line must rise inside that window."""
        n = [{"at": "swing", "say": "First it swings."}]
        sim = compile_to_simspec(with_sequence(["swing", "coast"], "auto", n, time_scale=0.001))
        stage = compile_expr(next(d["expr"] for d in sim["derived"] if d["id"] == "stage"))
        first = compile_expr(next(e["when"] for e in sim["events"] if e["say"] == "First it swings."))
        h = 0.05 * 0.001 / 16   # the browser's first substep: one 50 ms frame at this time_scale, 16 substeps
        self.assertFalse(first({"stage": stage({"t": 0}), "t": 0}))
        self.assertTrue(first({"stage": stage({"t": h}), "t": h}))
        self.assertEqual(stage({"t": 0.009}), 1)

    def test_auto_stages_last_long_enough_to_speak(self):
        short = [{"at": "swing", "say": "Swing."}]
        stage = lambda sim: next(d["expr"] for d in sim["derived"] if d["id"] == "stage")  # noqa: E731
        self.assertEqual(stage(compile_to_simspec(with_sequence(["swing", "coast"], "auto", short))), "min(floor(t/8), 1)")
        self.assertEqual(stage(compile_to_simspec(with_sequence(["swing", "coast"], "auto", short, time_scale=50))),
                         "min(floor(t/400), 1)")
        long = [{"at": "coast", "say": "x" * 280}]   # 280 chars at ~14 chars/s: 20 s
        self.assertEqual(stage(compile_to_simspec(with_sequence(["swing", "coast"], "auto", long))), "min(floor(t/20), 1)")


class Scope(unittest.TestCase):
    def test_every_visible_text_is_checked(self):
        for path, edit in (("what_if[0]", lambda s: s["what_if"].__setitem__(0, "What if there were double pendulum arms?")),
                           ("meta.title", lambda s: s["meta"].__setitem__("title", "A double pendulum")),
                           ("challenge.goal", lambda s: s["challenge"].__setitem__("goal", "Build a double pendulum")),
                           ("learning_goals[1]", lambda s: s["learning_goals"].__setitem__(1, "Unlike a double pendulum")),
                           ("presets[0].label", lambda s: s["presets"][0].__setitem__("label", "Double pendulum")),
                           ("views.plots[0].title", lambda s: s["views"]["plots"][0].__setitem__("title", "Double pendulum")),
                           ("views.vectors[0].label", lambda s: s["views"].__setitem__("vectors", [{"label": "Double pendulum"}]))):
            s = load("pendulum")
            edit(s)
            with self.assertRaises(SpecError) as e:
                validate_explainer(s)
            self.assertIn(f"{path}: contains the excluded term 'double pendulum'", e.exception.errors)

    def test_whole_words_in_any_script(self):
        s = load("pendulum")
        s["scope"]["excludes"] = ["соль", "o2"]
        s["objects"][2]["label"] = "Фасоль"   # 'соль' inside a longer Cyrillic word
        s["quantities"][0]["label"] = "CO2 level"
        validate_explainer(s)
        s["objects"][2]["label"] = "Соль"
        with self.assertRaisesRegex(SpecError, "соль"):
            validate_explainer(s)

    def test_proposed_skeleton_keeps_excludes_out_of_its_text(self):
        def skel():
            s = load("pendulum")
            return {"meta": dict(s["meta"]), "learning_goals": list(s["learning_goals"]), "scope": copy.deepcopy(s["scope"]),
                    "objects": [{k: o[k] for k in ("id", "label", "kind")} for o in s["objects"]],
                    "processes": [{k: p[k] for k in ("id", "label", "type")} for p in s["processes"]],
                    "controls": [{"id": "len", "label": "Length", "widget": "slider"}]}
        explainer.validate_skeleton(skel(), check_scope=True)
        for path, edit in (("meta.title", lambda k: k["meta"].__setitem__("title", "Not a Double Pendulum")),
                           ("learning_goals[0]", lambda k: k["learning_goals"].__setitem__(0, "Why string stretch is small")),
                           ("objects[1].label", lambda k: k["objects"][1].__setitem__("label", "String stretch")),
                           ("processes[0].label", lambda k: k["processes"][0].__setitem__("label", "Double pendulum swing")),
                           ("controls[0].label", lambda k: k["controls"][0].__setitem__("label", "String stretch"))):
            k = skel()
            edit(k)
            with self.assertRaises(SpecError) as e:
                explainer.validate_skeleton(k, check_scope=True)
            self.assertIn(path, str(e.exception))
            # An approved skeleton is not re-checked: removing an object adds its label to excludes, and the title may
            # still name it until the compile rephrases it.
            explainer.validate_skeleton(k)
        k = skel()
        k["meta"]["title"] = "Pendulums without stretchy strings"   # whole words only
        explainer.validate_skeleton(k, check_scope=True)

    def test_prompts_keep_excludes_out_of_title_and_goals(self):
        self.assertIn("in meta.title or in learning_goals", explainer.SYSTEM_PROPOSE)
        self.assertIn("rephrase a skeleton title, learning goal or label that contains one", explainer.SYSTEM_COMPILE)


def membrane(**transport):
    s = load("pendulum")
    s["meta"]["depth"] = "deep"
    s["objects"] += [{"id": "inside", "label": "Inside", "kind": "compartment"},
                     {"id": "outside", "label": "Outside", "kind": "compartment"},
                     {"id": "na", "label": "Sodium", "kind": "particle"}]
    s["quantities"] += [{"id": "na_in", "label": "Na in", "unit": "", "role": "count", "of": "na", "in": "inside", "init": 10},
                        {"id": "na_out", "label": "Na out", "unit": "", "role": "count", "of": "na", "in": "outside", "init": 0}]
    s["processes"].append({"id": "leak", "label": "Leak", "type": "transport", "species": "na", "mode": "active",
                           "rate": "0.5", **transport})
    return s


class Shapes(unittest.TestCase):
    def test_unknown_role_rejected(self):
        s = load("pendulum")
        s["quantities"].append({"id": "k_const", "label": "K", "unit": "", "role": "constant", "value": 1})
        with self.assertRaisesRegex(SpecError, r"quantities\[6\]\.role: 'constant'"):
            validate_explainer(s)

    def test_transport_needs_two_different_compartments(self):
        validate_explainer(membrane(**{"from": "inside", "to": "outside"}))
        for ends in ({}, {"from": "inside"}, {"from": "inside", "to": "inside"}):
            with self.assertRaisesRegex(SpecError, "two different compartment"):
                validate_explainer(membrane(**ends))

    def test_agents_kind_and_count(self):
        def agents(kind, count):
            s = membrane(**{"from": "inside", "to": "outside"})
            s["processes"].append({"id": "pop", "label": "Pop", "type": "agents", "of": "na", "count": count,
                                   "rules": [{"kind": kind, "rate": "0.1"}]})
            return s
        compile_to_simspec(agents("birth", "na_out"))
        with self.assertRaisesRegex(SpecError, "'growth' is not one of birth, death, selection"):
            validate_explainer(agents("growth", "na_out"))
        with self.assertRaisesRegex(SpecError, "period' is a derived quantity"):
            validate_explainer(agents("birth", "period"))


class Views(unittest.TestCase):
    def test_y_only_plot_is_a_time_plot(self):
        s = load("pendulum")
        s["views"]["plots"] = [{"title": "Angle", "y": "theta"}]
        sim = compile_to_simspec(s)
        self.assertEqual(sim["plots"], [{"title": "Angle", "series": ["theta"]}])
        deepzoom.validate_spec(sim, PARTS, strict=True)
        s["views"]["plots"] = [{"title": "Nothing"}]
        with self.assertRaisesRegex(SpecError, r"views\.plots\[0\]: needs 'series'"):
            validate_explainer(s)

    def test_plots_always_set(self):
        self.assertEqual(compile_to_simspec(load("cellular-respiration-basic"))["plots"], [])

    def test_particles_carry_a_legend_label(self):
        s = load("cellular-respiration-basic")
        sim = compile_to_simspec(s)
        self.assertEqual([p["label"] for p in sim["particles"]], ["ATP (energy)"])
        atp = next(o for o in s["objects"] if o["id"] == "atp")
        atp["label"] = "A" * 40
        self.assertEqual(len(compile_to_simspec(s)["particles"][0]["label"]), 40)
        del atp["label"]
        self.assertEqual(compile_to_simspec(s)["particles"][0]["label"], "atp")

    def test_drawn_pose_reaches_the_simspec(self):
        s = load("pendulum")
        s["views"]["drawn"] = {"theta": 0, "len": 1.2}
        sim = compile_to_simspec(s)
        self.assertEqual(sim["drawn"], {"theta": 0, "len": 1.2})
        out = deepzoom.validate_spec(sim, PARTS, strict=True)
        self.assertEqual((out["drawn"]["theta"], out["drawn"]["len"], out["drawn"]["omega"]), (0, 1.2, 0))
        self.assertNotIn("drawn", compile_to_simspec(load("pendulum")))

    def test_drawn_checked(self):
        for drawn, msg in (({"period": 1}, "'period' is not a state, count, param"), ({"nope": 1}, "'nope' is not a state, count, param"),
                           ({"theta": "0.3"}, "must be a finite number"), ({"theta": True}, "must be a finite number"),
                           ({"theta": math.inf}, "must be a finite number"), ([0.3], r"views\.drawn: must be an object")):
            s = load("pendulum")
            s["views"]["drawn"] = drawn
            with self.assertRaisesRegex(SpecError, msg):
                validate_explainer(s)


class LawOnly(unittest.TestCase):
    def test_compiler_adds_a_clock_state(self):
        s = load("pendulum")
        s["quantities"] = [q for q in s["quantities"] if q["role"] != "state"]
        s["processes"] = [{"id": "beat", "label": "Period law", "type": "law", "sets": {"period": "2*pi*sqrt(len/g)"}}]
        s["controls"] = [c for c in s["controls"] if c["widget"] != "drag"]
        s["views"] = {"readouts": ["period"]}
        s.pop("challenge")
        sim = compile_to_simspec(s)
        self.assertEqual(sim["state"], [{"id": "tm_clock", "label": "Time", "unit": "s", "init": 0}])
        self.assertEqual(sim["equations"], {"tm_clock": "1"})
        out = deepzoom.validate_spec(sim, [], strict=True)
        self.assertEqual(out["state"][0]["id"], "tm_clock")

    def test_examples_keep_their_own_states(self):
        for n in ("pendulum", "cellular-respiration", "photosynthesis"):
            self.assertNotIn("tm_clock", [x["id"] for x in compile_to_simspec(load(n))["state"]])


class DrawnRoles(unittest.TestCase):
    def test_drawn_accepts_every_role_the_engine_poses(self):   # counts become state, bool/enum become params
        s = load("cellular-respiration")
        counts = [q["id"] for q in s["quantities"] if q.get("role") == "count"][:1]
        flags = [q["id"] for q in s["quantities"] if q.get("role") in ("bool", "enum")][:1]
        s["views"]["drawn"] = {i: 1 for i in counts + flags}
        self.assertTrue(counts and flags)
        validate_explainer(s)


class Prompts(unittest.TestCase):
    def test_propose_takes_the_learners_wish(self):
        self.assertIn("When THE LEARNER ALSO WANTS is given, include the objects, processes and controls it needs",
                      explainer.SYSTEM_PROPOSE)

    def test_compile_teaches_drawn_and_attach(self):
        for phrase in ("views.drawn", "drawn {state, count, param, bool or enum id: number}", "the pose the picture shows", "increase_moves",
                       "INCREASES", "pivot", "views.attach", "rigid", "pin", "fixed end", "y grows DOWN"):
            self.assertIn(phrase, explainer.SYSTEM_COMPILE)


class Schema(unittest.TestCase):
    def test_schema_lists_drawn(self):
        schema = json.loads((ROOT / "docs" / "explainer-spec" / "explainer-spec.schema.json").read_text(encoding="utf-8"))
        drawn = schema["properties"]["views"]["properties"]["drawn"]
        self.assertEqual((drawn["type"], drawn["additionalProperties"]), ("object", {"type": "number"}))


if __name__ == "__main__":
    unittest.main()
