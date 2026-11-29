"""ExplainerSpec: validator (stdlib only). Later tasks add the compiler and endpoints to this module."""
import copy
import re

from exprcheck import RESERVED, check_expr, names_in

SPEC_VERSION = "1.0"
DEPTHS = ("basic", "moderate", "deep")
ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,19}$")
IDENT_MAX = 24  # deepzoom.py IDENT length; generated ids must fit
RESERVED_IDS = {"stage", "t", "pi"}
RESERVED_PREFIXES = ("st_", "tm_")
REQUIRED_TOP = ("spec_version", "meta", "scope", "objects", "quantities", "processes")
PROCESS_TYPES = ("dynamics", "reaction", "transport", "transition", "agents", "law", "event", "sequence")

# Size limits by depth. labels_*/words_* are for picture labels and level narration (used by a later task).
LIMITS_BY_DEPTH = {
    "basic": dict(objects=6, processes=2, controls=2, quantities=8, presets=2, plots=0, readouts=2, narration=3,
                  narration_chars=160, learning_goals=1, labels_min=3, labels_max=4, words_min=30, words_max=50),
    "moderate": dict(objects=9, processes=4, controls=4, quantities=12, presets=4, plots=1, readouts=4, narration=5,
                     narration_chars=220, learning_goals=2, labels_min=4, labels_max=6, words_min=45, words_max=80),
    "deep": dict(objects=12, processes=6, controls=5, quantities=16, presets=6, plots=2, readouts=6, narration=8,
                 narration_chars=300, learning_goals=3, labels_min=5, labels_max=8, words_min=70, words_max=110),
}


class SpecError(ValueError):
    def __init__(self, errors):
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


def atom_counts(formula):
    """'C6H12O6' -> {'C': 6, 'H': 12, 'O': 6}. Plain formulas only (no parentheses)."""
    out = {}
    for el, n in re.findall(r"([A-Z][a-z]?)(\d*)", formula or ""):
        out[el] = out.get(el, 0) + (int(n) if n else 1)
    return out


def _list(x):
    return x if isinstance(x, list) else []


def _dicts(x):
    return [i for i in _list(x) if isinstance(i, dict)]


def _dict(x):
    return x if isinstance(x, dict) else {}


class _Ctx:
    """Shared lookup tables built once from the spec."""

    def __init__(self, spec, part_keys, errs):
        self.spec, self.part_keys, self.errs = spec, part_keys, errs
        self.objects = {o["id"]: o for o in _dicts(spec.get("objects")) if isinstance(o.get("id"), str)}
        self.quantities = {q["id"]: q for q in _dicts(spec.get("quantities")) if isinstance(q.get("id"), str)}
        self.processes = {p["id"]: p for p in _dicts(spec.get("processes")) if isinstance(p.get("id"), str)}
        self.names = set(self.quantities)

    def err(self, msg):
        self.errs.append(msg)

    def ref(self, path, value, table, what):
        if not isinstance(value, str) or value not in table:
            self.err(f"{path}: '{value}' is not a declared {what}")

    def expr(self, path, src):
        try:
            check_expr(src, self.names)
        except ValueError as e:
            self.err(f"{path}: {e}")


def _check_ids(c):
    seen = {}
    for kind in ("objects", "quantities", "processes"):
        for i, item in enumerate(_list(c.spec.get(kind))):
            iid = item.get("id") if isinstance(item, dict) else None
            path = f"{kind}[{i}].id"
            if not isinstance(iid, str) or not ID_RE.match(iid):
                c.err(f"{path}: {iid!r} must match ^[a-z][a-z0-9_]{{0,19}}$")
                continue
            if iid in seen:
                c.err(f"{path}: '{iid}' is already used by {seen[iid]}")
            seen[iid] = f"{kind}[{i}]"
            if iid in RESERVED_IDS or iid in RESERVED or iid.startswith(RESERVED_PREFIXES):
                c.err(f"{path}: '{iid}' is reserved (stage, t, pi, function names, st_*, tm_*)")


def _check_limits(c):
    s = c.spec
    depth = _dict(s.get("meta")).get("depth")
    if depth not in DEPTHS:
        c.err(f"meta.depth: {depth!r} is not one of {', '.join(DEPTHS)}")
        return
    lim, views = LIMITS_BY_DEPTH[depth], _dict(s.get("views"))
    counts = {k: len(_list(s.get(k))) for k in ("objects", "processes", "controls", "quantities", "presets")}
    counts.update(plots=len(_list(views.get("plots"))), readouts=len(_list(views.get("readouts"))),
                  narration=len(_list(s.get("narration"))), learning_goals=len(_list(s.get("learning_goals"))))
    for k, n in counts.items():
        if n > lim[k]:
            c.err(f"{k}: {n} > {lim[k]} allowed at depth '{depth}'")
    for i, n in enumerate(_dicts(s.get("narration"))):
        if len(str(n.get("say", ""))) > lim["narration_chars"]:
            c.err(f"narration[{i}].say: {len(n['say'])} chars > {lim['narration_chars']} allowed at depth '{depth}'")


def _check_objects_quantities(c):
    for i, o in enumerate(_dicts(c.spec.get("objects"))):
        if o.get("inside") is not None:
            c.ref(f"objects[{i}].inside", o["inside"], c.objects, "object")
        if c.part_keys is not None and o.get("part") is not None and o["part"] not in c.part_keys:
            c.err(f"objects[{i}].part: '{o['part']}' is not a part of the picture")
    for i, q in enumerate(_dicts(c.spec.get("quantities"))):
        for key in ("of", "in"):
            if q.get(key) is not None:
                c.ref(f"quantities[{i}].{key}", q[key], c.objects, "object")
        if q.get("role") == "derived":
            if "expr" in q:
                c.expr(f"quantities[{i}].expr", q["expr"])
            else:
                c.err(f"quantities[{i}]: derived quantity '{q.get('id')}' needs an expr")


def _count_for(c, species, where):
    """The count quantity of `species` a reaction in `where` uses: in == where, else the one without `in`."""
    counts = [q for q in c.quantities.values() if q.get("role") == "count" and q.get("of") == species]
    for q in counts:
        if where and q.get("in") == where:
            return q
    return next((q for q in counts if not q.get("in")), None)


def _formula(c, species):
    return _dict(c.objects.get(species) if isinstance(species, str) else None).get("formula")


def _check_reaction(c, path, p):
    where = p.get("where")
    if where is not None:
        c.ref(f"{path}.where", where, c.objects, "object")
    terms = [(side, j, t) for side in ("reactants", "products") for j, t in enumerate(_dicts(p.get(side)))]
    for side, j, t in terms:
        sp = t.get("species")
        tp = f"{path}.{side}[{j}].species"
        if not isinstance(sp, str) or sp not in c.objects:
            c.err(f"{tp}: '{sp}' is not a declared object")
        elif _count_for(c, sp, where) is None:
            c.err(f"{tp}: no count quantity with of='{sp}' (in '{where}' or without 'in')")
    if p.get("rate") is not None:
        c.expr(f"{path}.rate", p["rate"])
    for _, _, t in terms:
        n = t.get("n")
        if isinstance(n, bool) or not isinstance(n, (int, float)):
            c.err(f"{path}: coefficient n {n!r} of '{t.get('species')}' must be a number")
    for el in _list(p.get("balance_check")):
        sums = {}
        for side in ("reactants", "products"):
            total = 0
            for t in _dicts(p.get(side)):
                f = _formula(c, t.get("species"))
                n = t.get("n")
                if not f or isinstance(n, bool) or not isinstance(n, (int, float)):
                    continue  # energy carriers such as ATP have no formula and carry no checked atoms
                total += atom_counts(f).get(el, 0) * n
            sums[side] = total
        if sums["reactants"] != sums["products"]:
            c.err(f"{path}: {p.get('id')} does not balance {el}: {sums['reactants']}≠{sums['products']}")
    if p.get("balance_check") and not any(
            _formula(c, t.get("species")) for _, _, t in terms):
        c.err(f"{path}.balance_check: no species of '{p.get('id')}' has a formula")


def _check_transport(c, path, p):
    for key in ("from", "to", "via"):
        if p.get(key) is not None:
            c.ref(f"{path}.{key}", p[key], c.objects, "object")
    sp = p.get("species")
    c.ref(f"{path}.species", sp, c.objects, "object")
    for key in ("from", "to"):
        if not any(q.get("role") == "count" and q.get("of") == sp and q.get("in") == p.get(key)
                   for q in c.quantities.values()):
            c.err(f"{path}.{key}: no count quantity with of='{sp}' in='{p.get(key)}'")
    if p.get("rate") is not None:
        c.expr(f"{path}.rate", p["rate"])


def _check_transition(c, path, p):
    pid = p.get("id")
    if not isinstance(pid, str):
        return  # reported by _check_ids
    c.ref(f"{path}.of", p.get("of"), c.objects, "object")
    if len("st_" + pid) > IDENT_MAX:
        c.err(f"{path}: generated id 'st_{pid}' is longer than {IDENT_MAX} characters")
    states = [s for s in _list(p.get("states")) if isinstance(s, str)]
    for s in states:
        if len(pid) + 1 + len(s) > IDENT_MAX:
            c.err(f"{path}: generated id '{pid}_{s}' is longer than {IDENT_MAX} characters")
    if p.get("initial") not in states:
        c.err(f"{path}.initial: '{p.get('initial')}' is not one of the states")
    for j, t in enumerate(_dicts(p.get("transitions"))):
        for key in ("from", "to"):
            if t.get(key) not in states:
                c.err(f"{path}.transitions[{j}].{key}: '{t.get(key)}' is not one of the states")
        if t.get("when") is not None:
            c.expr(f"{path}.transitions[{j}].when", t["when"])


def _check_agents(c, path, p):
    c.ref(f"{path}.of", p.get("of"), c.objects, "object")
    c.ref(f"{path}.count", p.get("count"), c.quantities, "quantity")
    for j, r in enumerate(_dicts(p.get("rules"))):
        if r.get("kind") in ("mutation", "migration"):
            c.err(f"{path}.rules[{j}].kind: '{r['kind']}' is not supported in v1")
        for key in ("rate", "when"):
            if r.get(key) is not None:
                c.expr(f"{path}.rules[{j}].{key}", r[key])


def _check_dynamics(c, path, p):
    for k, e in _dict(p.get("equations")).items():
        q = c.quantities.get(k)
        if q is None or q.get("role") != "state":
            c.err(f"{path}.equations.{k}: '{k}' is not a state quantity")
        c.expr(f"{path}.equations.{k}", e)


def _check_law(c, path, p):
    for k, e in _dict(p.get("sets")).items():
        if _dict(c.quantities.get(k)).get("role") != "derived":
            c.err(f"{path}.sets.{k}: '{k}' is not a derived quantity")
        c.expr(f"{path}.sets.{k}", e)


def _check_event(c, path, p):
    c.expr(f"{path}.when", p.get("when", ""))
    for k, e in _dict(p.get("set")).items():
        if _dict(c.quantities.get(k)).get("role") not in ("state", "count"):
            c.err(f"{path}.set.{k}: '{k}' is not a state or count quantity")
        c.expr(f"{path}.set.{k}", e)


def _check_sequence(c, path, p):
    for j, s in enumerate(_list(p.get("steps"))):
        c.ref(f"{path}.steps[{j}]", s, c.processes, "process")


_PROCESS_CHECKS = {"reaction": _check_reaction, "transport": _check_transport, "transition": _check_transition,
                   "agents": _check_agents, "dynamics": _check_dynamics, "law": _check_law, "event": _check_event,
                   "sequence": _check_sequence}


def _check_processes(c):
    seqs = 0
    for i, p in enumerate(_dicts(c.spec.get("processes"))):
        t = p.get("type")
        if t not in PROCESS_TYPES:
            c.err(f"processes[{i}].type: '{t}' is not one of {', '.join(PROCESS_TYPES)}")
            continue
        seqs += t == "sequence"
        _PROCESS_CHECKS[t](c, f"processes[{i}]", p)
    if seqs > 1:
        c.err(f"processes: {seqs} sequences, at most 1 allowed")


def _check_derived_cycles(c):
    exprs = {}
    for q in c.quantities.values():
        if q.get("role") == "derived" and "expr" in q:
            exprs.setdefault(q["id"], []).append(str(q["expr"]))
    for p in _dicts(c.spec.get("processes")):
        if p.get("type") == "law":
            for k, e in _dict(p.get("sets")).items():
                if _dict(c.quantities.get(k)).get("role") == "derived":
                    exprs.setdefault(k, []).append(str(e))
    deps = {k: {n for e in v for n in names_in(e) if n in exprs} for k, v in exprs.items()}
    state, stack = {}, []

    def visit(n):
        state[n] = 1
        stack.append(n)
        for m in sorted(deps[n]):
            if state.get(m) == 1:
                c.err("derived quantities form a cycle: " + " -> ".join(stack[stack.index(m):] + [m]))
            elif m not in state:
                visit(m)
        stack.pop()
        state[n] = 2

    for n in sorted(deps):
        if n not in state:
            visit(n)


def _check_controls_presets(c):
    s, controlled = c.spec, set()
    for i, ctl in enumerate(_dicts(s.get("controls"))):
        qid, w = ctl.get("quantity"), ctl.get("widget")
        q = c.quantities.get(qid) if isinstance(qid, str) else None
        if q is None:
            c.err(f"controls[{i}].quantity: '{qid}' is not a declared quantity")
            continue
        controlled.add(qid)
        need = ("state",) if w == "drag" else ("param", "enum", "bool")
        if w in ("slider", "select", "toggle", "button", "drag") and q.get("role") not in need:
            c.err(f"controls[{i}]: widget '{w}' needs a {'/'.join(need)} quantity, '{qid}' is {q.get('role')}")
    for qid, q in c.quantities.items():
        if q.get("role") in ("param", "enum", "bool") and qid not in controlled:
            c.err(f"controls: {q.get('role')} quantity '{qid}' has no entry in controls")
    for i, pr in enumerate(_dicts(s.get("presets"))):
        for k, v in _dict(pr.get("set")).items():
            c.ref(f"presets[{i}].set.{k}", k, c.quantities, "quantity")
            if k in c.quantities and c.quantities[k].get("role") not in ("param", "bool", "enum"):
                c.err(f"presets[{i}].set.{k}: '{k}' is a {c.quantities[k].get('role')} quantity; presets may only set param, bool or enum")


def _check_views(c):
    v = _dict(c.spec.get("views"))
    for i, r in enumerate(_list(v.get("readouts"))):
        c.ref(f"views.readouts[{i}]", r, c.quantities, "quantity")
    for i, p in enumerate(_dicts(v.get("plots"))):
        for key in ("x", "y"):
            if p.get(key) is not None:
                c.ref(f"views.plots[{i}].{key}", p[key], c.quantities, "quantity")
        for j, sname in enumerate(_list(p.get("series"))):
            c.ref(f"views.plots[{i}].series[{j}]", sname, c.quantities, "quantity")
    for i, p in enumerate(_dicts(v.get("particles"))):
        c.ref(f"views.particles[{i}].of", p.get("of"), c.objects, "object")
        c.ref(f"views.particles[{i}].count_from", p.get("count_from"), c.quantities, "quantity")
        if p.get("in") is not None:
            c.ref(f"views.particles[{i}].in", p["in"], c.objects, "object")
    if c.part_keys is not None:
        for i, b in enumerate(_dicts(v.get("bindings"))):
            if b.get("part") not in c.part_keys:
                c.err(f"views.bindings[{i}].part: '{b.get('part')}' is not a part of the picture")


def _check_narration_challenge(c):
    ok = {"start"} | {e["id"] for e in c.processes.values() if e.get("type") == "event"}
    for p in c.processes.values():
        if p.get("type") == "sequence":
            ok |= {s for s in _list(p.get("steps")) if isinstance(s, str)}
    for i, n in enumerate(_dicts(c.spec.get("narration"))):
        if not isinstance(n.get("at"), str) or n["at"] not in ok:
            c.err(f"narration[{i}].at: '{n.get('at')}' is not 'start', a sequence step or an event")
    ch = c.spec.get("challenge")
    if isinstance(ch, dict) and "check" in ch:
        c.expr("challenge.check", ch["check"])


def _check_excludes(c):
    terms = [str(t).lower() for t in _list(_dict(c.spec.get("scope")).get("excludes")) if str(t).strip()]
    texts = []
    for kind in ("objects", "quantities", "processes"):
        texts += [(f"{kind}[{i}].label", x.get("label")) for i, x in enumerate(_dicts(c.spec.get(kind)))]
    texts += [(f"narration[{i}].say", n.get("say")) for i, n in enumerate(_dicts(c.spec.get("narration")))]
    texts += [(f"processes[{i}].say", p.get("say")) for i, p in enumerate(_dicts(c.spec.get("processes")))]
    for path, text in texts:
        for term in terms:
            if isinstance(text, str) and term in text.lower():
                c.err(f"{path}: contains the excluded term '{term}'")


def validate_explainer(spec, part_keys=None):
    """Checks an ExplainerSpec; returns a deep copy or raises SpecError listing every problem found."""
    if not isinstance(spec, dict):
        raise SpecError(["spec: must be a JSON object"])
    spec = copy.deepcopy(spec)
    errs = [f"{k}: required" for k in REQUIRED_TOP if k not in spec]
    if spec.get("spec_version", SPEC_VERSION) != SPEC_VERSION:
        errs.append(f"spec_version: must be '{SPEC_VERSION}'")
    c = _Ctx(spec, part_keys, errs)
    for check in (_check_limits, _check_ids, _check_objects_quantities, _check_processes, _check_derived_cycles,
                  _check_controls_presets, _check_views, _check_narration_challenge, _check_excludes):
        check(c)
    if errs:
        raise SpecError(errs)
    return spec


# ----------------------------------------------------------------------------------------------
# Compiler: ExplainerSpec -> SimSpec (the format deepzoom.validate_spec accepts and the browser runs)
# ----------------------------------------------------------------------------------------------
WIDGETS = ("slider", "toggle", "select", "stepper")
_PASSTHROUGH_VIEWS = ("bindings", "attach", "vectors", "trails", "flows", "plots", "readouts")


MAX_STATE, MAX_DERIVED, MAX_PARAMS, MAX_EVENTS, MAX_EXPR = 24, 24, 8, 24, 400   # deepzoom.validate_spec limits


def _fmt(n):
    return str(int(n)) if float(n).is_integer() else repr(float(n))


def _reaction(c, p):
    """Mass-action-like term per species: (net coefficient)*(rate)*(availability of the scarcest reactant)."""
    where, rate = p.get("where"), str(p.get("rate", "1"))
    avail = [f"clamp({_count_for(c, t['species'], where)['id']}/{_fmt(t['n'])}, 0, 1)" for t in _dicts(p.get("reactants"))]
    a = "1" if not avail else avail[0] if len(avail) == 1 else f"min({', '.join(avail)})"
    net = {}
    for side, sign in (("reactants", -1), ("products", 1)):
        for t in _dicts(p.get(side)):
            qid = _count_for(c, t["species"], where)["id"]
            net[qid] = net.get(qid, 0) + sign * t["n"]
    return {q: [f"{_fmt(n)}*({rate})*({a})"] for q, n in net.items() if n}


def _transport(c, p):
    sp = p.get("species")
    n_from, n_to = (next(q["id"] for q in c.quantities.values()
                         if q.get("role") == "count" and q.get("of") == sp and q.get("in") == p.get(k)) for k in ("from", "to"))
    rate = str(p.get("rate", "1"))
    flux = f"({rate})*clamp({n_from}, 0, 1)" if p.get("mode") == "active" else f"({rate})*({n_from} - {n_to})"
    return {n_from: [f"-{flux}"], n_to: [flux]}


def _agents(c, p):
    cnt, kinds = p["count"], {}
    for r in _dicts(p.get("rules")):
        rate = f"({r['rate']})" + (f"*({r['when']} ? 1 : 0)" if r.get("when") is not None else "")
        kinds.setdefault(r.get("kind"), []).append(rate)
    parts = [(sign, f"{cnt}*({' + '.join(kinds[k])})") for k, sign in (("birth", ""), ("death", "-"), ("selection", "-"))
             if k in kinds]
    if not parts:
        return {}
    term = parts[0][0] + parts[0][1] + "".join(f" {'-' if s else '+'} {x}" for s, x in parts[1:])
    return {cnt: [term]}


def _transition(p, gate):
    """State machine: st_<pid> holds the state index, tm_<pid> the time spent in it; transitions are events."""
    pid, states = p["id"], [s for s in _list(p.get("states")) if isinstance(s, str)]
    st, tm = f"st_{pid}", f"tm_{pid}"
    new_states = [{"id": st, "label": f"{p.get('label', pid)} state", "unit": "", "init": states.index(p["initial"])},
                  {"id": tm, "label": f"{p.get('label', pid)} time in state", "unit": "s", "init": 0}]
    events = []
    for tr in _dicts(p.get("transitions")):
        when = f"{st} == {states.index(tr['from'])}"
        if tr.get("when") is not None:
            when += f" && ({tr['when']})"
        if tr.get("after") is not None:
            when += f" && {tm} >= {_fmt(tr['after'])}"
        if gate is not None:
            when += f" && stage >= {gate}"
        events.append({"when": when, "set": {st: str(states.index(tr["to"])), tm: "0"}, "say": ""})
    derived = [{"id": f"{pid}_{s}", "label": f"{p.get('label', pid)}: {s}", "unit": "", "expr": f"{st} == {i} ? 1 : 0"}
               for i, s in enumerate(states)]
    return {st: ["0"], tm: ["1"]}, new_states, derived, events


def _sequence(spec, p):
    """The stage counter: a stepper param (advance 'click') or a time-driven derived (advance 'auto', 4 s per stage)."""
    procs = {x["id"]: x for x in _dicts(spec.get("processes")) if isinstance(x.get("id"), str)}
    steps = [s for s in _list(p.get("steps")) if isinstance(s, str)]
    label, params, derived = p.get("label", "Stage"), [], []
    if p.get("advance", "click") == "auto":
        derived.append({"id": "stage", "label": label, "unit": "", "expr": f"min(floor(t/4), {len(steps) - 1})"})
    else:
        params.append({"id": "stage", "label": label, "unit": "", "value": 0, "min": 0, "max": len(steps) - 1,
                       "widget": "stepper", "options": [procs[s].get("label", s) for s in steps]})
    events = [{"when": f"stage >= {steps.index(n['at'])}", "set": {}, "say": n.get("say", "")}
              for n in _dicts(spec.get("narration")) if n.get("at") in steps]
    return params, derived, events


def _process_terms(spec):
    """Single dispatch point for reaction/transport/agents/transition/sequence processes.
    Returns (equation_terms: dict[state_id, list[str]], extra_states, extra_params, extra_derived, extra_events)."""
    c = _Ctx(spec, None, [])
    terms, states, params, derived, events = {}, [], [], [], []
    seq = next((p for p in c.processes.values() if p.get("type") == "sequence"), None)
    gate_of = {s: k for k, s in enumerate(_list(seq.get("steps")))} if seq else {}
    if seq:
        params, derived, events = _sequence(spec, seq)
    for p in _dicts(spec.get("processes")):
        t, k = p.get("type"), gate_of.get(p.get("id"))
        if t == "transition":
            out, st, dv, ev = _transition(p, k)
            states, derived, events = states + st, derived + dv, events + ev
        elif t in ("reaction", "transport", "agents"):
            out = {"reaction": _reaction, "transport": _transport, "agents": _agents}[t](c, p)
            if k is not None:
                out = {q: [f"({x})*step(stage - {k} + 0.5)" if t == "agents" else f"{x}*step(stage - {k} + 0.5)"
                           for x in xs] for q, xs in out.items()}
        else:
            continue
        for q, xs in out.items():
            terms.setdefault(q, []).extend(xs)
    return terms, states, params, derived, events


def _check_sizes(sim):
    """deepzoom.validate_spec would cut these lists or reject the expressions; fail loudly instead."""
    errs = [f"{k}: {len(sim[k])} > {n} allowed in a SimSpec"
            for k, n in (("state", MAX_STATE), ("derived", MAX_DERIVED), ("params", MAX_PARAMS), ("events", MAX_EVENTS)) if len(sim[k]) > n]
    exprs = list(sim["equations"].items()) + [(d["id"], d["expr"]) for d in sim["derived"]]
    errs += [f"expression for '{k}' is {len(e)} chars > {MAX_EXPR}" for k, e in exprs if len(e) > MAX_EXPR]
    if errs:
        raise SpecError(errs)


def _num(v, default=0):
    return default if isinstance(v, bool) or not isinstance(v, (int, float)) else v


def _widgets(spec):
    return {c["quantity"]: c.get("widget") for c in _dicts(spec.get("controls")) if isinstance(c.get("quantity"), str)}


def _param(q, widget):
    base = {"id": q["id"], "label": q.get("label", q["id"]), "unit": q.get("unit", "")}
    role = q["role"]
    if role == "bool":
        v = q.get("value", q.get("init"))
        return {**base, "value": 1 if v else 0, "min": 0, "max": 1, "widget": "toggle"}
    if role == "enum":
        vals = [str(v) for v in _list(q.get("values"))]
        d = q.get("value", q.get("init", q.get("default")))
        idx = vals.index(str(d)) if d is not None and str(d) in vals else 0
        return {**base, "value": idx, "min": 0, "max": max(len(vals) - 1, 1), "widget": "stepper" if widget == "stepper" else "select",
                "options": vals}
    return {**base, "value": _num(q.get("value", q.get("init"))), "min": _num(q.get("min")), "max": _num(q.get("max"), 1),
            "widget": "stepper" if widget == "stepper" else "slider"}


def _combine(terms):
    terms = [t for t in terms if t]
    return "0" if not terms else terms[0] if len(terms) == 1 else " + ".join(f"({t})" for t in terms)


def _sort_derived(derived):
    """Order derived quantities so each one only depends on ones declared before it."""
    by = {d["id"]: d for d in derived}
    out, state = [], {}

    def visit(i):
        state[i] = 1
        for n in sorted(names_in(by[i]["expr"])):
            if n in by and n not in state:
                visit(n)
        out.append(by[i])

    for d in derived:
        if d["id"] not in state:
            visit(d["id"])
    return out


PARTICLE_COLORS = ["#D97757", "#3E7CB1", "#4F7F45", "#8E5BB5", "#B5432F", "#2F8F8B"]


def _particles(spec):
    objs = {o["id"]: o for o in _dicts(spec.get("objects")) if isinstance(o.get("id"), str)}
    out = []
    for i, p in enumerate(_dicts(_dict(spec.get("views")).get("particles"))):
        out.append({"part": _dict(objs.get(p.get("in"))).get("part"), "count_from": p["count_from"],
                    "color": PARTICLE_COLORS[i % len(PARTICLE_COLORS)], "motion": p.get("motion", "random_walk"),
                    "max": p.get("max_drawn", 30)})
    return out


def _presets(spec, params):
    scale = {p["id"]: p for p in params}
    out = []
    for pr in _dicts(spec.get("presets")):
        vals = {}
        for k, v in _dict(pr.get("set")).items():
            p = scale[k]
            if "options" in p and str(v) in p["options"]:
                v = p["options"].index(str(v))
            vals[k] = 1 if v is True else 0 if v is False else v
        out.append({"label": pr.get("label", pr.get("id", "")), "set": vals})
    return out


def compile_to_simspec(spec):
    """Validates the ExplainerSpec, then maps it to a SimSpec (raises SpecError when it is invalid)."""
    spec = validate_explainer(spec)
    procs = _dicts(spec.get("processes"))
    widgets = _widgets(spec)
    terms, x_states, x_params, x_derived, x_events = _process_terms(spec)
    dyn = {}
    for p in procs:
        if p.get("type") == "dynamics":
            for k, e in _dict(p.get("equations")).items():
                dyn.setdefault(k, []).append(e)
    law = {k: e for p in procs if p.get("type") == "law" for k, e in _dict(p.get("sets")).items()}

    state, params, derived = [], [], []
    for q in _dicts(spec.get("quantities")):
        role, base = q.get("role"), {"id": q["id"], "label": q.get("label", q["id"]), "unit": q.get("unit", "")}
        if role in ("state", "count"):
            state.append({**base, "init": _num(q.get("init", q.get("value")))})
        elif role in ("param", "bool", "enum"):
            params.append(_param(q, widgets.get(q["id"])))
        elif role == "derived":
            derived.append({**base, "expr": law.get(q["id"], q.get("expr", "0"))})
    state, params, derived = state + x_states, params + x_params, derived + x_derived

    start = next((n.get("say") for n in _dicts(spec.get("narration")) if n.get("at") == "start"), None)
    goals = _list(spec.get("learning_goals"))
    told = {n["at"]: n.get("say", "") for n in _dicts(spec.get("narration")) if isinstance(n.get("at"), str)}
    events = [{"when": p["when"], "set": _dict(p.get("set")), "say": p.get("say") or told.get(p["id"], "")}
              for p in procs if p.get("type") == "event"] + x_events
    views = _dict(spec.get("views"))
    sim = {"title": _dict(spec.get("meta")).get("title", ""), "explain": start or (goals[0] if goals else ""),
           "time_scale": _num(_dict(spec.get("clock")).get("time_scale"), 1),
           "state": state, "params": params, "derived": _sort_derived(derived),
           "equations": {s["id"]: _combine(dyn.get(s["id"], []) + terms.get(s["id"], [])) for s in state},
           "events": events, "presets": _presets(spec, params)}
    for k in _PASSTHROUGH_VIEWS:
        if k in views:
            sim[k] = copy.deepcopy(views[k])
    sim["particles"] = _particles(spec)
    for k in ("challenge", "what_if"):
        if k in spec:
            sim[k] = copy.deepcopy(spec[k])
    _check_sizes(sim)
    return sim
