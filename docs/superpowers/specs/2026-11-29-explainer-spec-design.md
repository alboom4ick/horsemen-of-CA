# ExplainerSpec: one structure for every Deep Zoom explainer animation

Date: 2026-11-29 · Branch: `sims` · Status: design, approved for planning

Files: `docs/explainer-spec/explainer-spec.schema.json` (draft JSON Schema),
`docs/explainer-spec/examples/` (pendulum, cellular respiration, photosynthesis),
`docs/explainer-spec/survey.md` (the 40 simulations this is based on).

## Why

Deep Zoom LIVE turns a picture into a PhET-style simulation. Today Gemini writes a `SimSpec` (`deepzoom.py`,
`SYSTEM_SIM`) that only knows ODEs bound to SVG parts. That works for mechanics, but:

- **Biology and chemistry don't fit.** Photosynthesis or "the fireless burning of glucose" are made of compartments,
  reactions and stages, not equations of motion. The model improvises structure the schema doesn't give it, which is
  where hallucinations and "extra stuff" come from.
- **No scope control.** Nothing tells the model what *not* to include, and nothing lets the learner agree on the
  content before it is generated.

Goal: one standard JSON structure for all explainers, filled by the LLM only inside fixed slots, agreed with the
user before it is built, and checked by a validator before anything is rendered.

## Goals, non-goals, anti-goals

- **Goals:** one schema across physics, chemistry, biology, earth science; a propose → approve → compile flow; a
  validator that rejects undeclared names, unbalanced reactions and out-of-scope content; existing physics LIVE keeps
  working.
- **Non-goals (v1):** rigid-body collisions, circuit solving and wave PDEs (reserved, not built); real biochemical
  rate constants; 3D.
- **Anti-goals:** the LLM writing runnable code; the LLM adding objects or processes the user did not approve;
  numbers presented as measured when they are illustrative (those go in `scope.simplifications`).

## Basis: what 40 simulations share

See `survey.md`. All 25 PhET and 15 myPhysicsLab sims are built from six pieces — objects, quantities (unit + range),
one update rule, controls on quantities, presets, views — plus PhET's written scope ("what is simplified or left
out"). Only nine kinds of update rule occur across all 40. Biology/chemistry need three the current SimSpec lacks:
compartments with transport, reactions with stoichiometry, and state machines / ordered stages.

## Approaches considered

1. **Extend SimSpec with more templates** (add "reaction", "transport" templates to the existing list). Cheapest, but
   keeps everything as LLM-written equations: the model would still write chemistry rate equations by hand, which is
   the hallucination risk we want to remove. Rejected.
2. **New semantic spec that compiles to a numeric core** *(chosen)*. The LLM describes the science in typed slots
   (a reaction is reactants/products/coefficients/where; transport is species/from/to/mode). A compiler derives the
   equations; a validator checks balance and references. Physics keeps writing equations in `dynamics` processes,
   which map 1:1 onto today's SimSpec.
3. **Reuse an existing engine's format** (e.g. myPhysicsLab EasyScript, PhET-iO state). Both cover physics only
   (PhET-iO is also commercially licensed and PhET's source is no longer public), so neither covers biology.
   Rejected.

## The structure (`ExplainerSpec` 1.0)

Top level: `spec_version, meta, learning_goals, scope, objects, quantities, processes, controls, presets, clock,
views, narration, challenge, what_if`. Full definition in the schema file. Key decisions:

- **`scope`** = `includes / excludes / simplifications`, always required. Anything in `excludes` may not appear in the
  spec. Illustrative numbers are declared here (e.g. "about 30 ATP per glucose, modern estimate").
- **`objects`** have a `kind` (body, particle, molecule, compartment, membrane, organelle, organism, field, wave,
  path, instrument, source), optional `inside` (nesting: thylakoid inside chloroplast), optional SVG `part`, and a
  chemical `formula` for molecules.
- **`quantities`** always carry `unit` and `role` (state, param, derived, count, enum, bool), with ranges.
- **`processes`** are typed:

  | type | the LLM writes | the compiler/engine does |
  |---|---|---|
  | `dynamics` | one derivative expression per state | integrate (as SimSpec today) |
  | `reaction` | reactants/products with coefficients, `where`, `rate`, `balance_check` | checks atom balance from formulas; derives count/concentration changes; fires only while reactants are available |
  | `transport` | species, from, to, via, mode (passive/facilitated/active), rate | moves amounts between compartments; particles cross the membrane |
  | `transition` | states, initial, transitions (`when` / `after`) | state machine per object |
  | `agents` | population count + birth/death/selection/mutation rules | stochastic per clock unit |
  | `law` | `sets: {quantity: expr}` | evaluated directly, no time |
  | `event` | `when`, `set`, `say` | instant change + spoken remark |
  | `sequence` | ordered step ids, `advance` auto/click | runs stages one after another |

- **`views`** reuse SimSpec's `bindings`, `attach`, `vectors`, `trails`, `flows`, `plots` grammar, plus `particles`
  (drawn count follows a quantity) and `readouts`.
- **Expressions** use exactly the existing `EXPR_HELP` grammar (declared ids, `t`, `pi`, whitelisted functions,
  `cond ? a : b`). No strings, no code.
- **Size limits:** objects ≤ 12, quantities ≤ 16, processes ≤ 6, controls ≤ 5, presets ≤ 6, plots ≤ 2.
  (Objects was 8 in the first draft; biology examples list every molecule species, so 12.)

## Generation flow (agree with the user, stay in context)

Every Gemini call has the same shape, like a LangChain agent prompt:
`role` (fixed per step) · `context` (topic, path so far, SVG PARTS, the approved skeleton) · `task` (one action) ·
`output_schema` · `constraints` (scope, limits).

1. **Propose** (role: explainer designer). Output: `meta`, `learning_goals`, `scope`, `objects`, process *ids, types
   and labels*, controls — no equations, no bindings. Shown to the learner as a short checklist.
2. **Approve / edit** (user). Remove an object, add a slider, move an item to `excludes`. The result is the
   **locked skeleton**.
3. **Compile** (role: simulation compiler). Fills quantities, process details, views, narration, challenge —
   **only with the locked ids**. New object/process ids are rejected.
4. **Validate.** Schema + cross-reference checks (below). On failure, the errors go back for **one** repair attempt;
   a second failure is shown to the user instead of guessing.
5. **Render.** `dynamics`-only specs go through an adapter to today's SimSpec engine; others use the new engine parts.
6. **What-if** (role: lab partner) returns params/state changes or a patch; anything that adds an id needs the
   learner's approval, as in step 2.

## Validator rules

- JSON Schema (`explainer-spec.schema.json`).
- Every referenced id is declared: `of`, `inside`, `where`, `via`, `from`, `to`, `species`, sequence `steps`,
  controls, presets, readouts, plots, particles, narration `at`.
- Expressions use only declared ids + whitelisted functions; `equations` keys are state quantities.
- Reactions balance for every element in `balance_check`, computed from object `formula`s.
- `excludes` terms don't appear in labels, narration or process names.
- SVG `part` / binding `part` values exist in the picture's PARTS.
- Challenge `check` is false at the start values (reuse the existing LIVE check).

Verified on the three examples (schema + references + balance all pass); changing the Krebs cycle to make 5 CO2
instead of 6 is caught as `C 6≠5, O 12≠10`.

## Fit with existing code

- `SimSpec` = `dynamics` + `event` + `views` of an ExplainerSpec. Adapter `explainer_to_simspec()` keeps every current
  LIVE path working.
- New engine parts for biology/chemistry: compartments + particle display, reaction counters, stage stepper, state
  machines. Frontend is `web/` (React + TypeScript); engine code is in `web/src/engine` and `web/src/live`.
- Model: default switched to `gemini-4-neon` (verified: works with the existing client, accepts
  `thinkingLevel: low`; ~3 s for a small JSON answer at low, ~8 s at default thinking).

## Left to the builder

- Exact UI of the propose/approve checklist.
- How `reaction` rates map to visible speed (time scaling) and how `particles` are laid out in compartments.
- Whether `transport` and `reaction` compile to the existing ODE core or to a discrete event stepper (counts are
  small integers, so discrete is likely better).
- Prompt wording for the three roles.

## My calls (check these)

- PhET's public code is from before its 2026 sunset; we use it only as reference for structure, nothing is copied.
- Objects limit raised from 8 to 12 after the biology examples needed 9.
- ATP yield written as ~30 (modern estimate) with the older 36–38 noted in `simplifications`.
- Respiration water uses the textbook form C6H12O6 + 6 O2 + 6 H2O → 6 CO2 + 12 H2O so each stage balances on its own.
