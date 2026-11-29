# ExplainerSpec Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every Deep Zoom LIVE explainer (physics, chemistry, biology), at the depth the learner chose (basic / moderate / deep), is proposed by Gemini as an `ExplainerSpec` skeleton, approved/edited by the learner, compiled by Gemini only inside the approved ids, validated, compiled by the server into the existing `SimSpec`, and run by the existing browser engine with particles, stages and new widgets.

**Architecture:** A new stdlib-only Python module `explainer.py` validates ExplainerSpecs and compiles them to `SimSpec` (reactions, transport, agents, stages and state machines become ODEs on counts plus events), so the existing RK4 engine in `web/src/live/` runs every explainer unchanged. Two new endpoints (`/api/explainer/propose`, `/api/explainer/compile`) wrap Gemini with role/context/task prompts and one repair retry. The web app gains a proposal card in the chat, a particle renderer, and toggle/select/stepper/preset controls.

**Tech Stack:** Python 3 stdlib (server, `unittest`), React 19 + TypeScript + Vite (web), `vitest` (new dev dependency, web tests), Gemini `gemini-4-neon`.

**Spec:** `docs/superpowers/specs/2026-11-29-explainer-spec-design.md` (with `docs/explainer-spec/explainer-spec.schema.json`, `docs/explainer-spec/examples/*.json`, `docs/explainer-spec/survey.md`).

## Global Constraints

- Server stays **Python 3 standard library only** ("Needs only Python 3 (no packages)", README). `jsonschema` may be used **only in tests**, skipped when missing.
- Expressions use exactly the `EXPR_HELP` grammar in `deepzoom.py`; nothing is ever evaluated with `eval`/`new Function`.
- `spec_version` is `"1.0"`. `meta.depth` ∈ `basic | moderate | deep`, default `moderate`. Size limits by depth (`LIMITS_BY_DEPTH` in `explainer.py`):

  | depth | objects | processes | controls | quantities | presets | plots | readouts | narration items / chars | learning_goals | picture labels | level narration words |
  |---|---|---|---|---|---|---|---|---|---|---|---|
  | basic | 6 | 2 | 2 | 8 | 2 | 0 | 2 | 3 / 160 | 1 | 3–4 | 30–50 |
  | moderate | 9 | 4 | 4 | 12 | 4 | 1 | 4 | 5 / 220 | 2 | 4–6 | 45–80 |
  | deep | 12 | 6 | 5 | 16 | 6 | 2 | 6 | 8 / 300 | 3 | 5–8 | 70–110 |
- Ids match `^[a-z][a-z0-9_]{0,19}$` (max 20 chars, so generated ids like `st_<id>` fit `IDENT` = 24 chars in `deepzoom.py`).
- Generated ExplainerSpecs may not add object, process or control ids that are not in the approved skeleton, nor change its `meta.depth`.
- `scope.excludes` terms may not appear in labels, narration or process names (case-insensitive substring).
- Default model `gemini-4-neon`; LIVE calls pass `LIVE_THINKING`.
- Bump `SIM_VERSION` in `deepzoom.py` from 9 to 10 (cached SimSpecs change shape).
- Python tests run from the repo root: `python3 -m unittest discover -s tests -t . -v`. Web tests: `cd web && npm test`.

## Review Focus

1. **A count runs out mid-reaction** (glucose reaches 0): counts must never go negative and the reaction must fade to a stop. Pinned in Task 4 (`test_counts_never_negative`).
2. **Gemini returns ids with capitals, spaces, duplicates or over 20 chars**: the validator must reject them with one readable message each, not crash. Pinned in Task 2 (`test_bad_ids_rejected`).
3. **A spec over its depth's limits** (a 'basic' answer with 4 processes): rejected with the limit named, then repaired once — never silently trimmed. Pinned in Task 2 (`test_depth_limits`).
4. **The learner removes every process or object in the proposal card**: the Build button is disabled and the server answers 400, never a half-built sim. Pinned in Task 5 (`test_compile_rejects_empty_skeleton`) and Task 9.
5. **Derived quantities in the wrong order or circular** (`a = b*2`, `b = a+1`): rejected by the validator; correct order is produced by the compiler. Pinned in Task 2 (`test_derived_cycle_rejected`) and Task 3 (`test_derived_topological_order`).
6. **Old sessions** (nodes saved in IndexedDB with a plain `sim` and no `explainer`, no depth): LIVE must start straight away as before, no proposal; levels default to moderate. Pinned in Task 9 (manual check step).

## File Structure

| File | Responsibility |
|---|---|
| `exprcheck.py` (new) | Expression grammar shared by `deepzoom.py` and `explainer.py`: `FUNCS`, `RESERVED`, `TOKEN`, `IDENT`, `check_expr` (moved out of `deepzoom.py`, unchanged) |
| `explainer.py` (new) | `SpecError`, `LIMITS_BY_DEPTH`, `atom_counts`, `validate_skeleton`, `validate_explainer`, `check_lock`, `compile_to_simspec`, prompts `SYSTEM_PROPOSE`, `SYSTEM_COMPILE`, `envelope` |
| `deepzoom.py` | imports from `exprcheck`/`explainer`; `validate_spec` keeps the new SimSpec keys; new handlers `api_explainer_propose`, `api_explainer_compile`; `api_whatif` lock |
| `docs/explainer-spec/explainer-spec.schema.json`, `examples/*.json` | schema/example fixes listed in Task 2 |
| `tests/test_exprcheck.py`, `tests/test_explainer_validate.py`, `tests/test_explainer_compile.py`, `tests/test_explainer_api.py` | Python tests |
| `tests/fixtures/*.simspec.json` | golden compiled SimSpecs, shared with the web tests |
| `web/src/lib/types.ts`, `web/src/lib/api.ts` | new types and API calls |
| `web/src/live/particles.ts` (new) | pure particle layout + motion |
| `web/src/live/engine.ts`, `web/src/components/LivePanel.tsx` | particles drawing, widgets, presets |
| `web/src/components/ProposalCard.tsx` (new), `web/src/components/Chat.tsx`, `web/src/store/store.ts`, `web/src/live/liveController.ts` | propose → approve → compile flow |
| `web/src/live/model.test.ts`, `web/src/live/particles.test.ts` (new) | web tests |

---

### Task 1: Shared expression checker + Python test harness

**Files:**
- Create: `exprcheck.py`, `tests/__init__.py` (empty), `tests/test_exprcheck.py`
- Modify: `deepzoom.py:486-610` (move `FUNCS`, `RESERVED`, `TOKEN`, `IDENT`, `check_expr` out; replace with `from exprcheck import FUNCS, RESERVED, TOKEN, IDENT, check_expr`)

**Interfaces:**
- Produces: `exprcheck.check_expr(src: str, names: set[str]) -> str` (cleaned source, raises `ValueError`), `exprcheck.FUNCS`, `exprcheck.RESERVED`, `exprcheck.IDENT`, plus `exprcheck.names_in(src: str) -> set[str]` (identifiers used that are not in `RESERVED`).

- [ ] **Step 1: Write the failing tests** in `tests/test_exprcheck.py`:

```python
import unittest
from exprcheck import check_expr, names_in

class ExprCheck(unittest.TestCase):
    def test_accepts_declared_names_and_ternary(self):
        self.assertEqual(check_expr("oxygen_on ? 1 : 0", {"oxygen_on"}), "oxygen_on ? 1 : 0")
    def test_rejects_undeclared_name(self):
        with self.assertRaises(ValueError):
            check_expr("foo*2", {"bar"})
    def test_rejects_code(self):
        with self.assertRaises(ValueError):
            check_expr("alert('x')", set())
    def test_names_in(self):
        self.assertEqual(names_in("2*pi*sqrt(len/g)"), {"len", "g"})

if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run** `python3 -m unittest discover -s tests -t . -v` — Expected: FAIL, `ModuleNotFoundError: No module named 'exprcheck'`.
- [ ] **Step 3: Move the code** into `exprcheck.py` verbatim, add `names_in` (tokenize with `TOKEN`, keep identifiers not in `RESERVED`), import it back in `deepzoom.py`.
- [ ] **Step 4: Run** the tests — Expected: 4 passed. Also `python3 -c "import deepzoom"` exits 0.
- [ ] **Step 5: Commit** `git add exprcheck.py deepzoom.py tests/ && git commit -m "Move expression checker to exprcheck.py; add Python tests"`

---

### Task 2: ExplainerSpec validator

**Files:**
- Create: `explainer.py`, `tests/test_explainer_validate.py`
- Modify: `docs/explainer-spec/explainer-spec.schema.json`, `docs/explainer-spec/examples/cellular-respiration.json`

**Interfaces:**
- Consumes: `exprcheck.check_expr`, `exprcheck.names_in`.
- Produces:
  - `class SpecError(ValueError)` with attribute `errors: list[str]`; `str(e)` = `"; ".join(errors)`.
  - `LIMITS_BY_DEPTH: dict[str, dict[str, int]]` with keys `objects, processes, controls, quantities, presets, plots, readouts, narration, narration_chars, learning_goals` and the values of the Global Constraints table
  - `DEPTHS = ("basic", "moderate", "deep")`
  - `atom_counts(formula: str) -> dict[str, int]` (`"C6H12O6"` → `{"C": 6, "H": 12, "O": 6}`)
  - `validate_explainer(spec: dict, part_keys: list[str] | None = None) -> dict` — returns a deep copy; raises `SpecError` with **all** errors found. `part_keys=None` skips SVG part checks.

**Schema/example changes:** already done in the repo — `meta.depth` (required), id pattern `^[a-z][a-z0-9_]{0,19}$`, quantity `in`, `depth` in every example, new `examples/cellular-respiration-basic.json`. Still to do in this task:
- Respiration `challenge.check` → `"!oxygen_on && abs(n_atp - 2) < 0.1"` (counts approach values smoothly, so exact `==` never fires).

**Rules `validate_explainer` enforces** (each a separate error string naming the offending path, e.g. `"processes[2].where: 'matrix' is not a declared object"`):
1. Required keys and `spec_version == "1.0"`; `meta.depth` ∈ `DEPTHS`; every limit of `LIMITS_BY_DEPTH[depth]` (error text: `"processes: 5 > 4 allowed at depth 'moderate'"`); ids match the pattern and are unique across objects, quantities and processes.
2. References: `objects[].inside`, `quantities[].of/in`, process `where/via/from/to/species/of/count`, reaction species, sequence `steps` (must be process ids), controls, presets keys, `views.readouts/plots/particles` (`of` object, `count_from` quantity, `in` object), `views.bindings[].part` and `objects[].part` ∈ `part_keys` when given.
3. Expressions (`expr`, `rate`, `when`, `equations`, `set`, `sets`, `challenge.check`) pass `check_expr` against all quantity ids; `equations` keys are `state` quantities; `set` keys are state/count quantities; `law.sets` keys are `derived` quantities.
4. Derived quantities (including `law.sets` targets) form no cycle (`a` uses `b`, `b` uses `a`).
5. Reactions: every species has a `count` quantity with `of == species`. The one a reaction uses is the count with `in == where`, else the count without `in`; none found is an error. Each element in `balance_check` balances using `atom_counts` of object `formula`s (missing formula on a checked species is an error).
6. Transport: `species` has a count quantity `in == from` and one `in == to`.
7. Agents: rule kinds `mutation`/`migration` → error `"not supported in v1"`.
8. At most one `sequence`.
9. Controls: widgets `slider|select|toggle|button` need a `param|enum|bool` quantity, `drag` needs a `state`; every `param|enum|bool` quantity appears in `controls`.
10. `narration[].at` is `"start"`, a sequence step id, or an event id.
11. No `scope.excludes` term (case-insensitive substring) in object/quantity/process labels or narration.
12. `challenge.check` is false at start values is **not** checked here (the browser already does it).

- [ ] **Step 1: Write failing tests** in `tests/test_explainer_validate.py`:

```python
import copy, json, unittest
from pathlib import Path
from explainer import SpecError, atom_counts, validate_explainer

EX = Path("docs/explainer-spec/examples")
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
    def test_matches_json_schema_when_available(self):
        try: from jsonschema import Draft202012Validator
        except ImportError: self.skipTest("jsonschema not installed")
        V = Draft202012Validator(json.loads(Path("docs/explainer-spec/explainer-spec.schema.json").read_text()))
        for n in ("pendulum", "cellular-respiration", "cellular-respiration-basic", "photosynthesis"):
            self.assertEqual(list(V.iter_errors(load(n))), [])
```

- [ ] **Step 2: Run** `python3 -m unittest tests.test_explainer_validate -v` — Expected: FAIL, `No module named 'explainer'`.
- [ ] **Step 3: Implement** `SpecError`, `LIMITS`, `atom_counts`, `validate_explainer` in `explainer.py` (collect errors in a list, raise once at the end). Apply the schema/example changes above.
- [ ] **Step 4: Run** — Expected: all pass (the jsonschema test passes with `.venv/bin/python`, skips with plain `python3`).
- [ ] **Step 5: Commit** `git add explainer.py tests/test_explainer_validate.py docs/explainer-spec && git commit -m "explainer.py: ExplainerSpec validator"`

---

### Task 3: Compile physics-style specs to SimSpec (quantities, dynamics, law, event, views, widgets)

**Files:**
- Modify: `explainer.py`, `deepzoom.py` (`validate_spec`, `SIM_VERSION`)
- Create: `tests/test_explainer_compile.py`, `tests/fixtures/pendulum.simspec.json`

**Interfaces:**
- Consumes: `validate_explainer`.
- Produces: `compile_to_simspec(spec: dict) -> dict` returning a SimSpec that `deepzoom.validate_spec(sim, part_keys, strict=True)` accepts. New SimSpec keys (TypeScript names in Task 7):
  - `params[].widget: "slider" | "toggle" | "select" | "stepper"`, `params[].options: list[str]` (select/stepper labels)
  - `presets: [{"label": str, "set": {id: number}}]`
  - `particles: [{"part": str | None, "count_from": id, "color": "#hex", "motion": "random_walk" | "drift" | "still", "max": int}]`

**Mapping (decisions the implementer cannot infer):**
- `role: param` → SimSpec param (`value/min/max`), widget from its control (`slider` default).
- `role: bool` → param `min 0, max 1, value 1 if value/init true else 0`, widget `toggle`.
- `role: enum` → param `min 0, max len(values)-1`, value = index of default, widget `select`, `options = values`.
- `role: state` → SimSpec state (`init`), equation from the `dynamics` process (`"0"` if none).
- `role: count` → SimSpec state (`init`), equation built in Task 4 (`"0"` if no process touches it).
- `role: derived` → SimSpec derived; `law.sets` entries fill `expr` of their target. Emit derived in topological order.
- `event` → SimSpec `events` entry `{when, set, say}`.
- `meta.title` → `title`; `explain` = first `narration` with `at == "start"`, else `learning_goals[0]`; `clock.time_scale` → `time_scale`.
- `views.bindings/attach/vectors/trails/flows/plots/readouts`, `challenge`, `what_if` pass through unchanged.
- `presets[].set`: bools → 0/1, enums → index.
- `deepzoom.validate_spec` keeps `widget` (one of the four), `options` (≤ 8 strings, ≤ 40 chars), `presets` (≤ 6, values numeric, keys must be param ids) and `particles` (≤ 6; `part` must be in part keys or `None`; `count_from` a state id). Bump `SIM_VERSION = 10`.

- [ ] **Step 1: Write failing tests** in `tests/test_explainer_compile.py`:

```python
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
```

- [ ] **Step 2: Run** `python3 -m unittest tests.test_explainer_compile -v` — Expected: FAIL (`compile_to_simspec` missing).
- [ ] **Step 3: Implement** `compile_to_simspec` for the mapping above (reaction/transport/agents/transition/sequence handled in Task 4 — leave a single dispatch point `_process_terms(spec) -> (equation_terms: dict[str, list[str]], extra_states, extra_params, extra_derived, extra_events)` that returns empty results for now), and extend `deepzoom.validate_spec`.
- [ ] **Step 4: Generate the golden file and run**: `UPDATE_GOLDEN=1 python3 -m unittest tests.test_explainer_compile -v`, inspect `tests/fixtures/pendulum.simspec.json` by eye (equations, params, presets as above), then run again without `UPDATE_GOLDEN` — Expected: 3 passed. Re-run all Python tests (Task 1 and 2 still pass; existing LIVE validation unaffected).
- [ ] **Step 5: Commit** `git add explainer.py deepzoom.py tests/ && git commit -m "Compile ExplainerSpec to SimSpec: quantities, dynamics, law, events, widgets, presets"`

---

### Task 4: Compile biology/chemistry processes (reaction, transport, agents, transition, sequence)

**Files:**
- Modify: `explainer.py`, `tests/test_explainer_compile.py`
- Create: `tests/fixtures/cellular-respiration.simspec.json`, `tests/fixtures/photosynthesis.simspec.json`

**Interfaces:**
- Consumes: `compile_to_simspec` dispatch point `_process_terms` from Task 3.
- Produces: golden SimSpecs consumed by the web test in Task 7; generated ids `stage`, `st_<pid>`, `tm_<pid>`, `<pid>_<state>`.

**Compilation rules (exact):**
- **Availability** of a reaction: `A = min(clamp(n_r1/c1, 0, 1), clamp(n_r2/c2, 0, 1), …)` over reactant count ids `n_ri` and coefficients `ci`; with one reactant, no `min`. **Rate** `R` = the process `rate` (default `"1"`). Each species count `q` gets the term `(prod_coef - react_coef)*(R)*(A)` (omit zero terms).
- **Gate** for processes inside the sequence: multiply by `step(stage - k + 0.5)` where `k` is the step's index. This makes step `k` run once `stage >= k`.
- **Sequence** `advance: "click"` → param `stage` (`min 0, max len(steps)-1, value 0, widget "stepper", options = step labels`). `advance: "auto"` → derived `stage = min(floor(t/4), <len-1>)` (4 s per stage, fixed). `narration` at a step id → event `{when: "stage >= k", say}`.
- **Transport** `flux`: passive/facilitated `(R)*(n_from - n_to)`; active `(R)*clamp(n_from, 0, 1)`; terms `-flux` on `n_from`, `+flux` on `n_to` (count ids found by `of == species` and `in == from/to`).
- **Agents**: per-capita rates; count `c` gets `c*(birth) - c*(death) - c*(selection)` (rules of the same kind are summed; a rule with `when` is multiplied by `(<when> ? 1 : 0)`).
- **Transition** `pid` over `states[0..m]`: state `st_<pid>` (init = index of `initial`, equation `"0"`), state `tm_<pid>` (init 0, equation `"1"`); each transition → event `when: "st_<pid> == i && (<when>)"` plus ` && tm_<pid> >= <after>` when given, `set: {st_<pid>: "j", tm_<pid>: "0"}`; derived `<pid>_<state> = st_<pid> == i ? 1 : 0` for every state.
- Counts must never go negative: the availability factor guarantees it for reactions; transport and agents add `max(…, 0)`-safe forms (active flux uses `clamp`, passive flux cannot overshoot with RK4 at `h ≤ 0.05`; assert in test).

- [ ] **Step 1: Write failing tests** appended to `tests/test_explainer_compile.py`. They integrate the compiled SimSpec with a test-only helper `tests/simrun.py` (described below the code):

```python
from tests.simrun import run   # helper: run(sim, seconds, h=0.01, set_params={}) -> env dict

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
        env = run(compile_to_simspec(load("photosynthesis")), 300, track_min=True)
        self.assertGreaterEqual(min(env["__min__"].values()), -1e-6)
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
```

  Create `tests/simrun.py` with `run(sim, seconds, h=0.01, set_params=None, track_min=False) -> dict`: Euler integration of `equations`, `derived` recomputed after every step, events applied every step (`set` when `when` is true), `t` advanced. Expressions are evaluated by a small recursive-descent evaluator that mirrors `web/src/live/expr.ts` (same precedence: ternary < `||` < `&&` < comparisons < `+ -` < `* / %` < unary `- !` < `^`; same function table). No `eval`. With `track_min`, `env["__min__"]` holds the minimum seen for every state id.
- [ ] **Step 2: Run** `python3 -m unittest tests.test_explainer_compile -v` — Expected: the 6 new tests FAIL.
- [ ] **Step 3: Implement** the rules in `_process_terms`.
- [ ] **Step 4: Generate goldens** with `UPDATE_GOLDEN=1`, inspect both files (respiration: `n_atp` equation has 3 terms gated by `step(stage - k + 0.5)`; param `stage` is a stepper with options "Glycolysis (cytoplasm)", "Krebs cycle (mitochondrial matrix)", "Electron transport chain (inner membrane)"), then run without — Expected: all pass.
- [ ] **Step 5: Commit** `git add explainer.py tests/ && git commit -m "Compile reactions, transport, agents, transitions and stages to SimSpec"`

---

### Task 5: Propose / compile endpoints, prompts, what-if lock

**Files:**
- Modify: `explainer.py` (prompts, `validate_skeleton`, `check_lock`, `envelope`), `deepzoom.py` (handlers, `ROUTES`, `api_whatif`)
- Create: `tests/test_explainer_api.py`

**Interfaces:**
- Consumes: `validate_explainer`, `compile_to_simspec`, `deepzoom.gemini`, `deepzoom.validate_spec`, `deepzoom.clean_parts`.
- Produces:
  - `validate_skeleton(sk: dict) -> dict` — skeleton = `{meta, learning_goals, scope, objects:[{id,label,kind}], processes:[{id,label,type}], controls:[{id,label,widget}]}`; `meta.depth` required; same id rules and the depth's limits for objects/processes/controls/learning_goals; ≥ 1 object and ≥ 1 process.
  - `check_lock(spec: dict, skeleton: dict) -> None` — raises `SpecError` if `spec.meta.depth` differs from the skeleton's, if `spec` has object/process ids not in the skeleton, a process `type` differing from the skeleton, or a `param|bool|enum` quantity whose id is not a skeleton control id. Quantities of other roles may be added.
  - `envelope(role: str, context: dict, task: str, output: str, constraints: list[str]) -> str` → text with sections `ROLE:`, `CONTEXT:` (JSON), `TASK:`, `OUTPUT:`, `CONSTRAINTS:` (bullets).
  - `POST /api/explainer/propose` `{topic, title, narration, brief, parts, depth}` → `{"skeleton": {...}}` (`depth` defaults to `"moderate"`; an unknown value is a 400; the returned skeleton's `meta.depth` is forced to the requested depth)
  - `POST /api/explainer/compile` `{topic, title, narration, skeleton, parts, viewBox, png, key}` → `{"explainer": {...}, "sim": {...}}`; 400 when the skeleton is invalid; 502 with the validator's errors after one failed repair.
  - `POST /api/whatif` accepts `"locked": true`; then a patch adding new `state`/`params` ids is not applied, and the answer has `"needs_approval": ["<id>", …]` and `say` explaining what would be added.

**Prompt content** (`SYSTEM_PROPOSE`, `SYSTEM_COMPILE` in `explainer.py`, both built with `envelope`):
- Both prompts include a `DEPTH` block: the depth's limits from `LIMITS_BY_DEPTH` and its meaning — basic: "one overall idea, everyday words, no formulas on screen"; moderate: "the main stages or mechanism with its key quantities"; deep: "stage-level detail, quantitative readouts, and the limits of the model in simplifications".
- Propose — role: "explainer designer for school/university students"; output: the skeleton only, no equations/bindings; constraints: object/process/control counts within the depth's limits, processes chosen from the 8 types with when-to-use hints from the survey (ODE for motion, reaction for chemistry/biochemistry, transport for membranes, transition for gated/attached states, agents for populations, law for static relations, sequence for staged processes), `scope.excludes` lists 2–5 tempting but off-topic items, `simplifications` states every illustrative number.
- Compile — role: "simulation compiler"; context includes the approved skeleton JSON, `PARTS`, `VIEWBOX`, `EXPR_HELP`; task: return a full ExplainerSpec 1.0 that uses **only** skeleton object/process/control ids; constraints: the schema summary (copy the field list from the design doc's "The structure" section), counts per molecule species, formulas for balance, units SI.
- Repair retry text (both): `"Your previous answer was rejected:\n- <error 1>\n- <error 2>…\nReturn the corrected, complete JSON."`

- [ ] **Step 1: Write failing tests** in `tests/test_explainer_api.py` with `deepzoom.gemini` replaced by a fake that returns queued answers:

```python
import json, unittest
from pathlib import Path
from unittest import mock
import deepzoom
from explainer import SpecError, check_lock

EX = Path("docs/explainer-spec/examples")
RESP = json.loads((EX / "cellular-respiration.json").read_text())
SKEL = {k: RESP[k] for k in ("meta", "learning_goals", "scope")} | {
    "objects": [{k: o[k] for k in ("id", "label", "kind")} for o in RESP["objects"]],
    "processes": [{k: p[k] for k in ("id", "label", "type")} for p in RESP["processes"]],
    "controls": [{"id": "oxygen_on", "label": "Oxygen", "widget": "toggle"}]}

def fake(*answers):
    q = list(answers); return mock.patch.object(deepzoom, "gemini", side_effect=lambda *a, **k: q.pop(0))

class Api(unittest.TestCase):
    def setUp(self): deepzoom.KEYS["gemini"] = "test"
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
        sim = json.loads(Path("tests/fixtures/cellular-respiration.simspec.json").read_text())
        ans = {"say": "Adding lactate.", "patch": {"state": [{"id": "n_lactate", "label": "Lactate", "init": 0}]}}
        with fake(ans): r = deepzoom.api_whatif({"spec": sim, "parts": [], "question": "add lactate", "locked": True})
        self.assertEqual(r["needs_approval"], ["n_lactate"])
        self.assertNotIn("n_lactate", {s["id"] for s in r["spec"]["state"]})
```

- [ ] **Step 2: Run** `python3 -m unittest tests.test_explainer_api -v` — Expected: FAIL (handlers missing).
- [ ] **Step 3: Implement** `validate_skeleton`, `check_lock`, `envelope`, prompts, `api_explainer_propose`, `api_explainer_compile` (cache file `CACHE / f"explainer_{sha1(SIM_VERSION, key, skeleton)[:20]}.json"` unless `fresh`; parts may be empty for explainers), add both to `ROUTES`, add the `locked` branch to `api_whatif` (`merge_patch` result compared with the old ids before validation).
- [ ] **Step 4: Run** all Python tests — Expected: all pass.
- [ ] **Step 5: Commit** `git add explainer.py deepzoom.py tests/ && git commit -m "Explainer propose/compile endpoints with role/context/task prompts and what-if lock"`

---

### Task 6: Depth for pictures and level narration

**Files:**
- Modify: `deepzoom.py` (`SYSTEM_LEVEL`, `api_level`, `api_experiment`)
- Create: `tests/test_level_depth.py`

**Interfaces:**
- Consumes: `explainer.LIMITS_BY_DEPTH`, `explainer.DEPTHS`.
- Produces: `/api/level` and `/api/experiment` accept `depth` (default `"moderate"`, unknown → 400). The user message gets a line `DEPTH: <depth> — label 3–4 parts, narration 30–50 words` (values from the Global Constraints table); `SYSTEM_LEVEL`'s fixed "45-80 words" and "4-7 parts" rules are replaced by "follow DEPTH". `api_level` trims `zoom_targets` to the depth's maximum label count.

- [ ] **Step 1: Write failing tests** in `tests/test_level_depth.py` (fake `gemini` as in Task 5):

```python
def test_level_prompt_and_trim(self):
    ans = {"title": "Cell", "narration": "n", "picture_prompt": "p", "picture_kind": "diagram",
           "zoom_targets": ["a", "b", "c", "d", "e", "f", "g"], "directions": [], "wider": []}
    with fake(ans) as g: r = deepzoom.api_level({"topic": "cell", "action": {"type": "start", "value": "cell"}, "depth": "basic"})
    self.assertIn("DEPTH: basic", str(g.call_args_list[0])); self.assertEqual(len(r["zoom_targets"]), 4)
def test_level_default_depth_is_moderate(self):
    # same answer, no depth → prompt says moderate, 6 targets kept
def test_level_rejects_unknown_depth(self):
    # depth "extreme" → ApiError 400
```

- [ ] **Step 2: Run** `python3 -m unittest tests.test_level_depth -v` — Expected: FAIL.
- [ ] **Step 3: Implement** the `depth` parameter in `api_level`/`api_experiment` and the prompt changes.
- [ ] **Step 4: Run** all Python tests — Expected: pass.
- [ ] **Step 5: Commit** `git add deepzoom.py tests/test_level_depth.py && git commit -m "Depth (basic/moderate/deep) for picture labels and level narration"`

---

### Task 7: Web types, API client, vitest, engine runs the compiled goldens

**Files:**
- Modify: `web/package.json` (`npm i -D vitest`; script `"test": "vitest run"`), `web/src/lib/types.ts`, `web/src/lib/api.ts`
- Create: `web/src/live/model.test.ts`

**Interfaces:**
- Produces (TypeScript):

```ts
export type Widget = "slider" | "toggle" | "select" | "stepper";
// SimParam gains: widget?: Widget; options?: string[];
export interface SimParticles { part: string | null; count_from: string; color: string; motion: "random_walk" | "drift" | "still"; max: number; }
// SimSpec gains: presets?: {label: string; set: Record<string, number>}[]; particles?: SimParticles[];
export interface SkeletonItem { id: string; label: string; kind?: string; type?: string; widget?: string; }
export interface ExplainerSkeleton {
  meta: {topic: string; title: string; domain: string; level: string; language?: string};
  learning_goals: string[];
  scope: {includes: string[]; excludes: string[]; simplifications: string[]};
  objects: SkeletonItem[]; processes: SkeletonItem[]; controls: SkeletonItem[];
}
export type ExplainerSpec = ExplainerSkeleton & Record<string, unknown>;
// api.explainerPropose(b: Record<string, unknown>) => Promise<{skeleton: ExplainerSkeleton}>   POST /api/explainer/propose
// api.explainerCompile(b: Record<string, unknown>) => Promise<{explainer: ExplainerSpec; sim: SimSpec}>   POST /api/explainer/compile
// LevelNode gains: skeleton?: ExplainerSkeleton | null; explainer?: ExplainerSpec | null;
export type Depth = "basic" | "moderate" | "deep";   // ExplainerSkeleton.meta gains depth: Depth
// api.level / api.experiment bodies gain depth?: Depth; store gains depth: Depth (default "moderate", saved with the session in lib/db.ts)
```

- [ ] **Step 1: Write the failing test** `web/src/live/model.test.ts` — loads `../../../tests/fixtures/cellular-respiration.simspec.json`, compiles it with `compileSpec(sim, {list: [], byKey: new Map()} as unknown as PartIndex)`, sets env from params (with `stage = 2`), runs `stepSim(C, env, 0.02, () => {})` for 120 s:

```ts
expect(env.n_atp).toBeCloseTo(30, 0);
// and with oxygen_on = 0:
expect(env.n_atp).toBeGreaterThan(1.9); expect(env.n_atp).toBeLessThan(2.1);
// pendulum fixture: period derived equals 2*pi*sqrt(1/9.81) within 1e-6
```

- [ ] **Step 2: Run** `cd web && npm test` — Expected: FAIL until vitest is installed and the types compile; then the assertions decide.
- [ ] **Step 3: Add** vitest, the types and the two API calls. (No engine change should be needed; if the test fails, fix the Python compiler, not the engine.)
- [ ] **Step 4: Run** `npm test` and `npm run typecheck` — Expected: tests pass, typecheck clean.
- [ ] **Step 5: Commit** `git add web/package.json web/package-lock.json web/src && git commit -m "Web: explainer types and API; vitest runs compiled explainers through the RK4 engine"`

---

### Task 8: Particles, widgets and presets in LIVE

**Files:**
- Create: `web/src/live/particles.ts`, `web/src/live/particles.test.ts`
- Modify: `web/src/live/engine.ts` (`loadSpec`, `render`, `clearVisuals`), `web/src/components/LivePanel.tsx`, `web/src/styles/live.css`

**Interfaces:**
- Consumes: `SimParticles`, `Widget`, `SimSpec.presets` (Task 7); `setParam(id, value)` in `engine.ts`.
- Produces:
  - `drawnCount(value: number, max: number): number` = `clamp(round(value), 0, max)`
  - `layoutParticles(n: number, box: [number, number, number, number], seed: number): P2[]` — deterministic (seeded PRNG), all points inside `box` inset by 4 % on each side.
  - `moveParticles(pts: P2[], box: [number, number, number, number], motion: SimParticles["motion"], dt: number, rnd: () => number): void` — random walk with step ∝ √dt, drift = slow upward drift that wraps to the bottom, still = no change; points stay inside the box.

- [ ] **Step 1: Write failing tests** `particles.test.ts`: `drawnCount(5.6, 30) === 6`, `drawnCount(60, 40) === 40`, `drawnCount(-1, 10) === 0`; `layoutParticles(20, [0,0,100,50], 1)` has 20 points all within `[4,2]..[96,48]` and equals a second call with the same seed; after 1000 `moveParticles(... "random_walk", 0.016 ...)` calls every point is still inside the box.
- [ ] **Step 2: Run** `npm test` — Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `particles.ts`; in `engine.ts` draw one `<circle r>` per drawn particle in the overlay group (`LIVE.ov`), box = the part's bbox when `part` is set, else the viewBox; add/remove circles when `drawnCount` changes; radius = 1.2 % of the box's smaller side. In `LivePanel.tsx` render by `widget`: `toggle` → checkbox (`setParam(id, checked ? 1 : 0)`), `select` → `<select>` of `options` (value = index), `stepper` → "◀ label ▶" buttons stepping by 1 within `min..max` and showing `options[value]`; `presets` → a row of buttons, each calling `setParam` for every entry in `set`.
- [ ] **Step 4: Run** `npm test && npm run typecheck` — Expected: pass.
- [ ] **Step 5: Commit** `git add web/src && git commit -m "LIVE: particles, toggle/select/stepper widgets and presets"`

---

### Task 9: Propose → approve → compile flow in the chat

**Files:**
- Create: `web/src/components/ProposalCard.tsx`
- Modify: `web/src/store/store.ts` (message type `{t: "proposal", nodeId: string, skeleton: ExplainerSkeleton}`; `depth` + `setDepth`), `web/src/components/Chat.tsx` (render it), `web/src/components/TopBar.tsx` and `web/src/components/StartScreen.tsx` (depth switch), `web/src/app/controller.ts` (send `depth` with `api.level`), `web/src/live/liveController.ts` (send `depth` with propose/experiment), `web/src/styles/live.css`

**Interfaces:**
- Consumes: `api.explainerPropose`, `api.explainerCompile`, `loadSpec`, `patchNode`, `LevelNode.skeleton/explainer`.
- Produces: `proposeExplainer(): Promise<void>` and `approveProposal(nodeId: string, skeleton: ExplainerSkeleton): Promise<void>` exported from `liveController.ts`; `bringToLife(fresh)` calls `proposeExplainer()` when the node has no `sim` (or `fresh`), and starts LIVE directly when `n.sim` exists (old sessions keep working).

**Depth switch:** a three-way segmented control "Basic · Moderate · Deep research" on the start screen and in the top bar, default Moderate, stored per session. Changing it affects the next level and the next proposal; it never rebuilds the current one.

**Card behaviour:**
- Shows the depth as a chip with a "change" menu (picking another depth calls `proposeExplainer()` again at that depth), title, learning goals, and three lists — Objects, Processes (with type tag), Controls — each item with a ✕ button; objects also have "leave out" which moves the label into `scope.excludes`. Excludes and simplifications are listed read-only.
- "Build it" is disabled when objects or processes are empty; clicking it calls `approveProposal` with the edited skeleton and shows the typing indicator; on success `patchNode(id, {skeleton, explainer, sim})` and LIVE starts as in `bringToLife`; on error the message shows the server's errors.
- `whatIf` sends `locked: !!n.explainer`; when the answer has `needs_approval`, show `msgNote("This needs new parts of the model: " + ids.join(", ") + ". Rebuild the explainer to add them.")`.

- [ ] **Step 1: Typecheck baseline** `cd web && npm run typecheck` — Expected: clean (proves the starting point).
- [ ] **Step 2: Implement** the store message, `ProposalCard`, `proposeExplainer`, `approveProposal`, the `bringToLife` branch and the `whatIf` lock.
- [ ] **Step 3: Run** `npm test && npm run typecheck && npm run build` — Expected: all pass.
- [ ] **Step 4: Manual check** — start `python3 deepzoom.py` and `cd web && npm run dev`; (a) open an **old** session from History that already had LIVE: ⚡ starts the sim immediately without a card; (b) new topic "cellular respiration" → ⚡ shows the card; remove every process → "Build it" is disabled; restore, remove the "ATP" object → build fails with a readable error naming `atp` (reaction species missing), rebuild with all items → particles appear, the stage stepper advances the stages, toggling Oxygen off ends at ≈ 2 ATP; (c) switch depth to Basic and propose again → the card has ≤ 6 objects and ≤ 2 processes; a new level at Basic shows ≤ 4 labels.
- [ ] **Step 5: Commit** `git add web/src && git commit -m "LIVE: learner approves the explainer before it is built"`

---

### Task 10: Live smoke test with gemini-4-neon + docs

**Files:**
- Create: `tests/live_smoke.py` (not part of `discover`: no `test_` prefix)
- Modify: `README.md` (LIVE section: depth switch, propose → approve → compile, how to run tests)

- [ ] **Step 1: Write** `tests/live_smoke.py`: loads `.env`, for topics `["cellular respiration", "photosynthesis", "a mass on a spring"]` × depths `basic, deep` calls `deepzoom.api_explainer_propose` then `api_explainer_compile` with `parts=[]`, `fresh=True`, prints for each: process types, number of quantities, seconds taken, and whether a repair retry was needed (count `gemini` calls).
- [ ] **Step 2: Run** `python3 tests/live_smoke.py` — Expected: 6 × "ok", each compile ≤ 2 Gemini calls. If a topic fails twice, paste the validator errors into the prompt constraints (Task 5) and re-run.
- [ ] **Step 3: Update README** (Run section: `python3 -m unittest discover -s tests -t . -v`, `cd web && npm test`; LIVE section: the approval card).
- [ ] **Step 4: Run** the full suites once more — Expected: all pass.
- [ ] **Step 5: Commit** `git add tests/live_smoke.py README.md && git commit -m "Explainer live smoke test and docs"`
