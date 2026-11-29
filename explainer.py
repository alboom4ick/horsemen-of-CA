"""ExplainerSpec: validator (stdlib only). Later tasks add the compiler and endpoints to this module."""
import copy
import json
import math
import re

from exprcheck import EXPR_HELP, RESERVED, check_expr, names_in

SPEC_VERSION = "1.0"
DEPTHS = ("basic", "moderate", "deep")
ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,19}$")
IDENT_MAX = 24  # deepzoom.py IDENT length; generated ids must fit
RESERVED_IDS = {"stage", "t", "pi"}
RESERVED_PREFIXES = ("st_", "tm_", "rt_")
# Label limits as in explainer-spec.schema.json; process labels become stepper options. The compiler appends up to
# 20 chars (": rate", " time in state"), so deepzoom.validate_spec keeps LABEL_MAX + 20.
LABEL_LIMITS = {"objects": 40, "quantities": 40, "controls": 40, "processes": 60}
LABEL_MAX = max(LABEL_LIMITS.values())
REQUIRED_TOP = ("spec_version", "meta", "scope", "objects", "quantities", "processes")
PROCESS_TYPES = ("dynamics", "reaction", "transport", "transition", "agents", "law", "event", "sequence")
ROLES = ("state", "param", "derived", "count", "enum", "bool")
AGENT_KINDS = ("birth", "death", "selection")
# Binding grammar shared with deepzoom.validate_spec (which imports these, so there is one source).
TRANSFORMS = ("translateX", "translateY", "rotate", "scale", "scaleX", "scaleY")
STYLES = ("opacity", "fill", "stroke", "strokeWidth", "dashFlow")
BINDING_ATTRS = TRANSFORMS + STYLES
MOVES = {"translateX": ("left", "right", "up", "down"), "translateY": ("left", "right", "up", "down"),
         "rotate": ("left", "right", "up", "down", "clockwise", "counterclockwise")}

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


_SUBSCRIPTS = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")
_FORMULA_TOKEN = re.compile(r"([A-Z][a-z]?)(\d*)|([(\[{])|([)\]}])(\d*)")
_CHARGE = re.compile(r"(?:\^\d*[+-]+|[⁰¹²³⁴⁵⁶⁷⁸⁹]*[⁺⁻]+|(\d*)[+-]+)$")


def _strip_charge(part):
    """'SO4^2-', 'SO4²⁻', 'SO42-', 'Fe3+' -> the atoms only. A digit right before a bare sign is the charge when the ion
    is one element ('Fe3+'), follows another digit ('SO42-') or follows the ']' of a complex ion ('[Cu(NH3)4]2+');
    otherwise it is a subscript ('NH4+', 'NO3-')."""
    m = _CHARGE.search(part)
    if not m:
        return part
    body, digits = part[:m.start()], m.group(1) or ""
    if digits and len(digits) == 1 and not re.fullmatch(r"[A-Z][a-z]?", body) and not body.endswith("]"):
        return body + digits
    return body + digits[:-1]


def atom_counts(formula):
    """'C6H12O6' -> {'C': 6, 'H': 12, 'O': 6}. Groups multiply ('Ca(OH)2', '(NH4)2SO4'), hydrate parts add with their
    leading count ('CuSO4·5H2O'), and a trailing charge ('SO4^2-', 'Fe3+') is ignored."""
    out = {}
    s = formula.translate(_SUBSCRIPTS).replace(" ", "") if isinstance(formula, str) else ""
    for part in re.split(r"[·•∙*.]", s):
        part = _strip_charge(part)
        lead = re.match(r"\d+", part)
        mult, stack = (int(lead.group()) if lead else 1), [{}]
        for el, n, opening, closing, k in _FORMULA_TOKEN.findall(part[lead.end() if lead else 0:]):
            if opening:
                stack.append({})
            elif closing:
                if len(stack) > 1:   # an unmatched ')' is ignored
                    grp = stack.pop()
                    for e, v in grp.items():
                        stack[-1][e] = stack[-1].get(e, 0) + v * (int(k) if k else 1)
            else:
                stack[-1][el] = stack[-1].get(el, 0) + (int(n) if n else 1)
        while len(stack) > 1:   # an unclosed '(' counts once
            grp = stack.pop()
            for e, v in grp.items():
                stack[-1][e] = stack[-1].get(e, 0) + v
        for e, v in stack[0].items():
            out[e] = out.get(e, 0) + v * mult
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
        self.generated = set()   # '<process id>_<state>' ids of the transitions checked so far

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
                c.err(f"{path}: '{iid}' is reserved (stage, t, pi, function names, st_*, tm_*, rt_*)")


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


def _check_labels(c):
    for kind in ("objects", "quantities", "processes"):
        for i, x in enumerate(_dicts(c.spec.get(kind))):
            if "label" in x and (not isinstance(x["label"], str) or len(x["label"]) > LABEL_LIMITS[kind]):
                c.err(f"{kind}[{i}].label: must be a string of at most {LABEL_LIMITS[kind]} characters")


def _check_objects_quantities(c):
    for i, o in enumerate(_dicts(c.spec.get("objects"))):
        if o.get("formula") is not None and not isinstance(o["formula"], str):
            c.err(f"objects[{i}].formula: {o['formula']!r} must be a string such as 'C6H12O6'")
        if o.get("inside") is not None:
            c.ref(f"objects[{i}].inside", o["inside"], c.objects, "object")
        if c.part_keys is not None and o.get("part") is not None and o["part"] not in c.part_keys:
            c.err(f"objects[{i}].part: '{o['part']}' is not a part of the picture")
    for i, q in enumerate(_dicts(c.spec.get("quantities"))):
        for key in ("of", "in"):
            if q.get(key) is not None:
                c.ref(f"quantities[{i}].{key}", q[key], c.objects, "object")
        if q.get("role") not in ROLES:   # the compiler would silently drop the quantity
            c.err(f"quantities[{i}].role: {q.get('role')!r} is not one of {', '.join(ROLES)}")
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
    f = _dict(c.objects.get(species) if isinstance(species, str) else None).get("formula")
    return f if isinstance(f, str) else None   # a non-string formula is reported by _check_objects_quantities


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
        if isinstance(n, bool) or not isinstance(n, (int, float)) or not math.isfinite(n) or n <= 0:
            c.err(f"{path}: coefficient n {n!r} of '{t.get('species')}' must be a number > 0")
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
    if p.get("from") is None or p.get("to") is None or p.get("from") == p.get("to"):   # else both ends are one count
        c.err(f"{path}: a transport needs 'from' and 'to', two different compartment objects")
    else:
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
    for j, s in enumerate(states):
        gid = f"{pid}_{s}"   # becomes a derived quantity of the SimSpec
        if not re.fullmatch(r"[a-z0-9_]+", s):
            c.err(f"{path}.states: '{s}' may use only lowercase letters, digits and _")
        elif len(gid) > IDENT_MAX:
            c.err(f"{path}: generated id '{gid}' is longer than {IDENT_MAX} characters")
        elif s in states[:j]:
            c.err(f"{path}.states: '{s}' is listed twice")
            continue
        elif gid in c.quantities or gid in c.processes or gid in c.generated or gid.startswith(RESERVED_PREFIXES):
            c.err(f"{path}: generated id '{gid}' is already used; rename the state or the process")
        c.generated.add(gid)
    if p.get("initial") not in states:
        c.err(f"{path}.initial: '{p.get('initial')}' is not one of the states")
    for j, t in enumerate(_dicts(p.get("transitions"))):
        for key in ("from", "to"):
            if t.get(key) not in states:
                c.err(f"{path}.transitions[{j}].{key}: '{t.get(key)}' is not one of the states")
        if t.get("when") is not None:
            c.expr(f"{path}.transitions[{j}].when", t["when"])
        a = t.get("after")
        if a is not None and (isinstance(a, bool) or not isinstance(a, (int, float)) or not math.isfinite(a) or a < 0):
            c.err(f"{path}.transitions[{j}].after: {a!r} must be a number of seconds >= 0")


def _check_agents(c, path, p):
    c.ref(f"{path}.of", p.get("of"), c.objects, "object")
    c.ref(f"{path}.count", p.get("count"), c.quantities, "quantity")
    cnt = c.quantities.get(p.get("count")) if isinstance(p.get("count"), str) else None
    if cnt is not None and cnt.get("role") not in ("count", "state"):   # the per-capita term only reaches a state's equation
        c.err(f"{path}.count: '{p['count']}' is a {cnt.get('role')} quantity; it must be a count or state quantity")
    for j, r in enumerate(_dicts(p.get("rules"))):
        if r.get("kind") in ("mutation", "migration"):
            c.err(f"{path}.rules[{j}].kind: '{r['kind']}' is not supported in v1")
        elif r.get("kind") not in AGENT_KINDS:
            c.err(f"{path}.rules[{j}].kind: {r.get('kind')!r} is not one of {', '.join(AGENT_KINDS)}")
        if not isinstance(r.get("rate"), str):
            c.err(f"{path}.rules[{j}].rate: required (an expression string such as '0.1')")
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
    steps = _list(p.get("steps"))
    for j, s in enumerate(steps):
        c.ref(f"{path}.steps[{j}]", s, c.processes, "process")
        if isinstance(s, str) and s in steps[:j]:
            c.err(f"{path}.steps[{j}]: '{s}' is listed twice")
        elif isinstance(s, str) and _dict(c.processes.get(s)).get("type") in ("law", "sequence"):   # nothing to gate
            c.err(f"{path}.steps[{j}]: '{s}' is a {c.processes[s]['type']}; a step is a dynamics, reaction, transport, "
                  "transition, agents or event process (a law holds at every stage)")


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


def preset_value(q, v):
    """(number, None) for a valid preset value of quantity q, else (None, why). bool -> 0/1, enum string -> index."""
    role, isnum = q.get("role"), isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    if role == "bool":
        if v is True or v is False:
            return int(v), None
        if isnum and v in (0, 1):
            return int(v), None
        return None, f"value {json.dumps(v)} must be true/false or 0/1"
    if role == "enum":
        vals = [str(x) for x in _list(q.get("values"))]
        if isinstance(v, str) and v in vals:
            return vals.index(v), None
        if isnum and float(v).is_integer() and 0 <= v < len(vals):
            return int(v), None
        return None, f"value {json.dumps(v)} must be one of {', '.join(vals)} (or its index)"
    if not isnum:
        return None, f"value {json.dumps(v)} must be a finite number"
    lo, hi = q.get("min"), q.get("max")
    if isinstance(lo, (int, float)) and v < lo or isinstance(hi, (int, float)) and v > hi:
        return None, f"value {json.dumps(v)} is outside [{lo}, {hi}]"
    return v, None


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
            elif k in c.quantities:
                _, why = preset_value(c.quantities[k], v)
                if why:
                    c.err(f"presets['{pr.get('label', i)}'].{k}: {why}")


def _check_views(c):
    v = _dict(c.spec.get("views"))
    for i, r in enumerate(_list(v.get("readouts"))):
        c.ref(f"views.readouts[{i}]", r, c.quantities, "quantity")
    for i, p in enumerate(_dicts(v.get("plots"))):
        for key in ("x", "y"):
            if p.get(key) is not None and not (key == "x" and p[key] == "t"):
                c.ref(f"views.plots[{i}].{key}", p[key], c.quantities, "quantity")
        for j, sname in enumerate(_list(p.get("series"))):
            c.ref(f"views.plots[{i}].series[{j}]", sname, c.quantities, "quantity")
        if not _list(p.get("series")) and p.get("y") is None:
            c.err(f"views.plots[{i}]: needs 'series' (quantity ids) or 'y' (with 'x', or alone for a plot against time)")
    if "drawn" in v and not isinstance(v["drawn"], dict):
        c.err("views.drawn: must be an object {quantity id: number}")
    for k, val in _dict(v.get("drawn")).items():   # the pose the picture shows; the engine's reference for every binding
        if _dict(c.quantities.get(k)).get("role") not in ("state", "count", "param", "bool", "enum"):   # all become SimSpec state/params
            c.err(f"views.drawn.{k}: '{k}' is not a state, count, param, bool or enum quantity")
        elif isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
            c.err(f"views.drawn.{k}: {val!r} must be a finite number")
    for i, p in enumerate(_dicts(v.get("particles"))):
        c.ref(f"views.particles[{i}].of", p.get("of"), c.objects, "object")
        c.ref(f"views.particles[{i}].count_from", p.get("count_from"), c.quantities, "quantity")
        if p.get("in") is not None:
            c.ref(f"views.particles[{i}].in", p["in"], c.objects, "object")
    for i, b in enumerate(_dicts(v.get("bindings"))):
        path = f"views.bindings[{i}]"
        if c.part_keys is not None and b.get("part") not in c.part_keys:
            c.err(f"{path}.part: '{b.get('part')}' is not a part of the picture")
        attr = b.get("attr")
        if attr not in BINDING_ATTRS:
            c.err(f"{path}.attr: '{attr if attr is not None else ''}' is not allowed (use {', '.join(BINDING_ATTRS)})")
            continue
        if not isinstance(b.get("expr"), str) or not b["expr"].strip():
            c.err(f"{path}.expr: every binding needs an expression string")
        else:
            c.expr(f"{path}.expr", b["expr"])
        moves = b.get("increase_moves")
        if moves is not None and moves not in MOVES.get(attr, ()):
            allowed = MOVES.get(attr)
            c.err(f"{path}.increase_moves: '{moves}' is not allowed for {attr}"
                  + (f" (use {', '.join(allowed)})" if allowed else " (only translateX, translateY and rotate take it)"))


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


def _excluded(texts, excludes):
    """[(path, term)] for every scope.excludes term found as a whole word (any case) in the (path, text) pairs."""
    terms = [str(t).strip().lower() for t in _list(excludes) if str(t).strip()]
    # \w is Unicode-aware: 'соль' is not found inside 'фасоль', and 'O2' not inside 'CO2'.
    pats = [(term, re.compile(r"(?<!\w)" + re.escape(term) + r"(?!\w)")) for term in terms]
    return [(path, term) for path, text in texts if isinstance(text, str) for term, pat in pats if pat.search(text.lower())]


def _check_excludes(c):
    texts = []
    for kind in ("objects", "quantities", "processes"):
        texts += [(f"{kind}[{i}].label", x.get("label")) for i, x in enumerate(_dicts(c.spec.get(kind)))]
    texts += [(f"narration[{i}].say", n.get("say")) for i, n in enumerate(_dicts(c.spec.get("narration")))]
    texts += [(f"processes[{i}].say", p.get("say")) for i, p in enumerate(_dicts(c.spec.get("processes")))]
    # Everything else the LIVE panel shows: the title, the goal text, the what-if chips (a click asks Gemini), buttons.
    views = _dict(c.spec.get("views"))
    texts += [("meta.title", _dict(c.spec.get("meta")).get("title")), ("challenge.goal", _dict(c.spec.get("challenge")).get("goal"))]
    texts += [(f"learning_goals[{i}]", g) for i, g in enumerate(_list(c.spec.get("learning_goals")))]
    texts += [(f"what_if[{i}]", w) for i, w in enumerate(_list(c.spec.get("what_if")))]
    texts += [(f"presets[{i}].label", p.get("label")) for i, p in enumerate(_dicts(c.spec.get("presets")))]
    texts += [(f"views.plots[{i}].title", p.get("title")) for i, p in enumerate(_dicts(views.get("plots")))]
    texts += [(f"views.vectors[{i}].label", p.get("label")) for i, p in enumerate(_dicts(views.get("vectors")))]
    for path, term in _excluded(texts, _dict(c.spec.get("scope")).get("excludes")):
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
    for check in (_check_limits, _check_ids, _check_labels, _check_objects_quantities, _check_processes, _check_derived_cycles,
                  _check_controls_presets, _check_views, _check_narration_challenge, _check_excludes):
        check(c)
    if errs:
        raise SpecError(errs)
    return spec


# ----------------------------------------------------------------------------------------------
# Compiler: ExplainerSpec -> SimSpec (the format deepzoom.validate_spec accepts and the browser runs)
# ----------------------------------------------------------------------------------------------
WIDGETS = ("slider", "toggle", "select", "stepper")
_PASSTHROUGH_VIEWS = ("bindings", "attach", "vectors", "trails", "flows", "readouts", "drawn")   # views.drawn -> sim drawn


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
    return f"({rate})*({a})", {q: n for q, n in net.items() if n}


def _transport(c, p):
    sp = p.get("species")
    n_from, n_to = (next(q["id"] for q in c.quantities.values()
                         if q.get("role") == "count" and q.get("of") == sp and q.get("in") == p.get(k)) for k in ("from", "to"))
    rate = str(p.get("rate", "1"))
    flux = f"({rate})*clamp({n_from}, 0, 1)" if p.get("mode") == "active" else f"({rate})*({n_from} - {n_to})"
    return flux, {n_from: -1, n_to: 1}


def _agents(c, p):
    cnt, kinds = p["count"], {}
    for r in _dicts(p.get("rules")):
        rate = f"({r['rate']})" + (f"*({r['when']} ? 1 : 0)" if r.get("when") is not None else "")
        kinds.setdefault(r.get("kind"), []).append(rate)
    parts = [(sign, f"({' + '.join(kinds[k])})") for k, sign in (("birth", ""), ("death", "-"), ("selection", "-"))
             if k in kinds]
    if not parts:
        return None, {}
    rt = parts[0][0] + parts[0][1] + "".join(f" {'-' if s else '+'} {x}" for s, x in parts[1:])
    return rt, {cnt: 1}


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
    """The stage counter: a stepper param (advance 'click') or a time-driven derived (advance 'auto': each stage lasts
    long enough to speak its narration, at least 8 real seconds, i.e. 8*time_scale simulated seconds)."""
    procs = {x["id"]: x for x in _dicts(spec.get("processes")) if isinstance(x.get("id"), str)}
    steps = [s for s in _list(p.get("steps")) if isinstance(s, str)]
    told = [n for n in _dicts(spec.get("narration")) if n.get("at") in steps]
    label, params, derived = p.get("label", "Stage"), [], []
    if p.get("advance", "click") == "auto":
        ts = _num(_dict(spec.get("clock")).get("time_scale"), 1)
        real = max([8] + [math.ceil(len(str(n.get("say", ""))) / 14) for n in told])   # speech runs ~14 chars/s
        derived.append({"id": "stage", "label": label, "unit": "", "expr": f"min(floor(t/{_fmt(real * (ts if ts > 0 else 1))}), {len(steps) - 1})"})
    else:
        params.append({"id": "stage", "label": label, "unit": "", "value": 0, "min": 0, "max": len(steps) - 1,
                       "widget": "stepper", "options": [procs[s].get("label", s) for s in steps]})
    # An event speaks only on a rising edge and 'was' is taken at load, so 'stage == 0' alone would never speak;
    # 't > 0' rises on the first substep (a reset sets t = 0 exactly), whatever the time_scale: a fixed threshold such
    # as 0.01 s would outlast stage 0 of a fast auto sequence. It rises again whenever the learner steps back.
    events = [{"when": f"stage == {steps.index(n['at'])} && t > 0", "set": {}, "say": n.get("say", "")} for n in told]
    return params, derived, events


def _gates(spec):
    """{process id: stage index} for the sequence steps: a process inside the sequence runs from its stage on."""
    seq = next((p for p in _dicts(spec.get("processes")) if p.get("type") == "sequence"), None)
    return {s: k for k, s in enumerate(_list(seq.get("steps"))) if isinstance(s, str)} if seq else {}


def _process_terms(spec):
    """Single dispatch point for reaction/transport/agents/transition/sequence processes.
    Returns (equation_terms: dict[state_id, list[str]], extra_states, extra_params, extra_derived, extra_events)."""
    c = _Ctx(spec, None, [])
    terms, states, params, derived, events = {}, [], [], [], []
    seq = next((p for p in c.processes.values() if p.get("type") == "sequence"), None)
    gate_of = _gates(spec)
    if seq:
        params, derived, events = _sequence(spec, seq)
    for p in _dicts(spec.get("processes")):
        t, k = p.get("type"), gate_of.get(p.get("id"))
        if t == "transition":
            out, st, dv, ev = _transition(p, k)
            states, derived, events = states + st, derived + dv, events + ev
        elif t in ("reaction", "transport", "agents"):
            rate, net = {"reaction": _reaction, "transport": _transport, "agents": _agents}[t](c, p)
            if rate is None:
                continue
            rt = f"rt_{p['id']}"
            if k is not None:
                rate = f"({rate})*step(stage - {k} + 0.5)"
            derived = derived + [{"id": rt, "label": f"{p.get('label', p['id'])}: rate", "unit": "", "expr": rate}]
            out = {q: [f"{q}*{rt}" if t == "agents" else rt if n == 1 else f"-{rt}" if n == -1 else f"{_fmt(n)}*{rt}"]
                   for q, n in net.items()}
        else:
            continue
        for q, xs in out.items():
            terms.setdefault(q, []).extend(xs)
    return terms, states, params, derived, events


def _check_sizes(sim):
    """deepzoom.validate_spec would cut these lists or reject the expressions; fail loudly instead."""
    errs = [f"{k}: {len(sim[k])} > {n} allowed in a SimSpec"
            for k, n in (("state", MAX_STATE), ("derived", MAX_DERIVED), ("params", MAX_PARAMS), ("events", MAX_EVENTS)) if len(sim[k]) > n]
    exprs = [(k, str(e)) for k, e in list(sim["equations"].items()) + [(d["id"], d["expr"]) for d in sim["derived"]]]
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
    terms = [str(t) for t in terms if t]   # a JSON number such as -9.81 is a valid expression too
    return "0" if not terms else terms[0] if len(terms) == 1 else " + ".join(f"({t})" for t in terms)


def _sort_derived(derived):
    """Order derived quantities so each one only depends on ones declared before it."""
    by = {d["id"]: d for d in derived}
    if len(by) < len(derived):   # never let a generated quantity silently replace a declared one
        dup = sorted({d["id"] for d in derived if sum(x["id"] == d["id"] for x in derived) > 1})
        raise SpecError([f"derived id '{i}' is used twice (a declared quantity and a generated one?)" for i in dup])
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


def _plots(plots):
    """A plot against time ({x: 't', y}, or just {y}) becomes a series plot; other plots pass through."""
    out = []
    for pl in plots if isinstance(plots, list) else []:
        pl = copy.deepcopy(pl)
        if isinstance(pl, dict) and (pl.get("x") == "t" or pl.get("x") is None and pl.get("y") is not None):
            y = pl.pop("y", None)
            pl.pop("x", None)
            pl["series"] = _list(pl.get("series")) + ([y] if isinstance(y, str) else _list(y))
        out.append(pl)
    return out


def _particles(spec):
    objs = {o["id"]: o for o in _dicts(spec.get("objects")) if isinstance(o.get("id"), str)}
    out = []
    for i, p in enumerate(_dicts(_dict(spec.get("views")).get("particles"))):
        label = _dict(objs.get(p.get("of"))).get("label") or p.get("of") or ""   # the legend says which colour is which
        out.append({"part": _dict(objs.get(p.get("in"))).get("part"), "count_from": p["count_from"],
                    "color": PARTICLE_COLORS[i % len(PARTICLE_COLORS)], "motion": p.get("motion", "random_walk"),
                    "max": p.get("max_drawn", 30), "label": str(label)[:40]})
    return out


def _presets(spec, params):
    qs = {q["id"]: q for q in _dicts(spec.get("quantities")) if isinstance(q.get("id"), str)}
    out = []
    for pr in _dicts(spec.get("presets")):
        vals = {k: preset_value(qs[k], v)[0] for k, v in _dict(pr.get("set")).items()}
        out.append({"label": pr.get("label", pr.get("id", "")), "set": vals})
    return out


def compile_to_simspec(spec):
    """Validates the ExplainerSpec, then maps it to a SimSpec (raises SpecError when it is invalid)."""
    spec = validate_explainer(spec)
    procs = _dicts(spec.get("processes"))
    widgets = _widgets(spec)
    terms, x_states, x_params, x_derived, x_events = _process_terms(spec)
    gate, dyn = _gates(spec), {}   # dynamics and events inside the sequence run from their stage on, like the others
    for p in procs:
        if p.get("type") == "dynamics":
            k = gate.get(p["id"])
            for q, e in _dict(p.get("equations")).items():
                dyn.setdefault(q, []).append(e if k is None else f"({e})*step(stage - {k} + 0.5)")
    law = {k: e for p in procs if p.get("type") == "law" for k, e in _dict(p.get("sets")).items()}

    state, params, derived = [], [], []
    for q in _dicts(spec.get("quantities")):
        role, base = q.get("role"), {"id": q["id"], "label": q.get("label", q["id"]), "unit": q.get("unit", "")}
        if role in ("state", "count"):
            state.append({**base, "init": _num(q.get("init", q.get("value")))})
        elif role in ("param", "bool", "enum"):
            params.append(_param(q, widgets.get(q["id"])))
        elif role == "derived":
            derived.append({**base, "expr": str(law.get(q["id"], q.get("expr", "0")))})
    state, params, derived = state + x_states, params + x_params, derived + x_derived
    if not state:   # a law-only explainer: a SimSpec needs one state, so the compiler adds a clock of its own
        state, dyn["tm_clock"] = [{"id": "tm_clock", "label": "Time", "unit": "s", "init": 0}], ["1"]

    start = next((n.get("say") for n in _dicts(spec.get("narration")) if n.get("at") == "start"), None)
    goals = _list(spec.get("learning_goals"))
    told = {n["at"]: n.get("say", "") for n in _dicts(spec.get("narration")) if isinstance(n.get("at"), str)}
    events = [{"when": str(p["when"]) if gate.get(p["id"]) is None else f"({p['when']}) && stage >= {gate[p['id']]}",
               "set": _dict(p.get("set")), "say": p.get("say") or told.get(p["id"], "")}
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
    sim["plots"] = _plots(views.get("plots", []))   # always set: no plots means none (basic depth), not a default one
    sim["particles"] = _particles(spec)
    for k in ("challenge", "what_if"):
        if k in spec:
            sim[k] = copy.deepcopy(spec[k])
    _check_sizes(sim)
    return sim


# ----------------------------------------------------------------------------------------------
# Skeleton, lock and prompts (propose -> approve -> compile)
# ----------------------------------------------------------------------------------------------
SKELETON_WIDGETS = ("slider", "toggle", "select", "stepper", "button", "drag")
DEPTH_MEANING = {
    "basic": "one overall idea, everyday words, no formulas on screen",
    "moderate": "the main stages or mechanism with its key quantities",
    "deep": "stage-level detail, quantitative readouts, and the limits of the model in simplifications",
}


def _strings(errs, path, v):
    """A list of strings at `path` (a missing list becomes []); anything else is reported."""
    if v is None:
        return []
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        errs.append(f"{path}: must be a list of strings")
        return []
    return v


def validate_skeleton(sk, check_scope=False):
    """Checks the proposed/approved skeleton; returns a deep copy or raises SpecError.
    The browser renders it as is, so every list and string it reads is guaranteed here (missing lists become []).
    check_scope (the propose step, where Gemini can still repair it): no scope.excludes term in the title, the goals or a
    label. An approved skeleton is not re-checked: removing an object adds its label to excludes while the title may
    still name it, and the compile rephrases that text."""
    if not isinstance(sk, dict):
        raise SpecError(["skeleton: must be a JSON object"])
    sk = copy.deepcopy(sk)
    errs = []
    if not isinstance(sk.get("meta"), dict):
        raise SpecError(["meta: must be a JSON object with depth"])
    meta = sk["meta"]
    depth = meta.get("depth")
    if depth not in DEPTHS:
        raise SpecError([f"meta.depth: {depth!r} is not one of {', '.join(DEPTHS)}"])
    for k in ("topic", "title", "domain", "level", "language"):
        if meta.get(k) is None:
            if k != "language":
                meta[k] = ""
        elif not isinstance(meta[k], str):
            errs.append(f"meta.{k}: must be a string")
    sk["learning_goals"] = _strings(errs, "learning_goals", sk.get("learning_goals"))
    scope = sk.get("scope", {})
    if not isinstance(scope, dict):
        errs.append("scope: must be an object {includes, excludes, simplifications}")
        scope = {}
    sk["scope"] = {**scope, **{k: _strings(errs, f"scope.{k}", scope.get(k)) for k in ("includes", "excludes", "simplifications")}}
    lim = LIMITS_BY_DEPTH[depth]
    for key in ("objects", "processes", "controls", "learning_goals"):
        n = len(_list(sk.get(key)))
        if n > lim[key]:
            errs.append(f"{key}: {n} > {lim[key]} allowed at depth '{depth}'")
    seen = {}   # one id namespace: an object, a process and a control never share an id
    for key, extra in (("objects", "kind"), ("processes", "type"), ("controls", "widget")):
        if sk.get(key) is not None and not isinstance(sk[key], list):
            errs.append(f"{key}: must be a list")
        sk[key] = _list(sk.get(key))
        for i, item in enumerate(sk[key]):
            if not isinstance(item, dict):
                errs.append(f"{key}[{i}]: must be an object")
                continue
            iid = item.get("id")
            if not isinstance(iid, str) or not ID_RE.match(iid):
                errs.append(f"{key}[{i}].id: {iid!r} must match ^[a-z][a-z0-9_]{{0,19}}$")
            elif iid in seen:
                errs.append(f"{key}[{i}].id: '{iid}' is already used by {seen[iid]}; objects, processes and controls "
                            "need different ids")
            elif iid in RESERVED_IDS or iid in RESERVED or iid.startswith(RESERVED_PREFIXES):
                errs.append(f"{key}[{i}].id: '{iid}' is reserved (stage, t, pi, function names, st_*, tm_*, rt_*)")
            else:
                seen[iid] = f"{key}[{i}]"
            lab = item.get("label")
            if not isinstance(lab, str) or not lab.strip() or len(lab) > LABEL_LIMITS[key]:
                errs.append(f"{key}[{i}].label: required, a string of at most {LABEL_LIMITS[key]} characters")
            if not isinstance(item.get(extra), str) or not item.get(extra):
                errs.append(f"{key}[{i}].{extra}: required")
            elif key == "processes" and item[extra] not in PROCESS_TYPES:
                errs.append(f"processes[{i}].type: '{item[extra]}' is not one of {', '.join(PROCESS_TYPES)}")
            elif key == "controls" and item[extra] not in SKELETON_WIDGETS:
                errs.append(f"controls[{i}].widget: '{item[extra]}' is not one of {', '.join(SKELETON_WIDGETS)}")
    if not sk["objects"]:
        errs.append("objects: at least one object is required")
    if not sk["processes"]:
        errs.append("processes: at least one process is required")
    if check_scope:   # the compile copies the title and goals, so a term left here would cost its only repair
        texts = [("meta.title", meta.get("title"))] + [(f"learning_goals[{i}]", g) for i, g in enumerate(sk["learning_goals"])]
        texts += [(f"{key}[{i}].label", x.get("label")) for key in ("objects", "processes", "controls")
                  for i, x in enumerate(sk[key]) if isinstance(x, dict)]
        errs += [f"{path}: contains the excluded term '{term}'" for path, term in _excluded(texts, sk["scope"]["excludes"])]
    if errs:
        raise SpecError(errs)
    return sk


def lock_scope(spec, skeleton):
    """A copy of spec whose scope.excludes also holds every term the learner's approved skeleton leaves out
    (skeleton terms first, order kept, case-insensitive duplicates dropped)."""
    if not isinstance(spec, dict):
        return spec
    spec = copy.deepcopy(spec)
    scope = spec["scope"] = _dict(spec.get("scope"))
    out, seen = [], set()
    for t in _list(_dict(_dict(skeleton).get("scope")).get("excludes")) + _list(scope.get("excludes")):
        if isinstance(t, str) and t.strip() and t.strip().lower() not in seen:
            seen.add(t.strip().lower())
            out.append(t)
    scope["excludes"] = out
    return spec


def check_lock(spec, skeleton):
    """The compiled spec uses exactly the approved skeleton: its depth, its object/process/control ids (none added,
    none dropped) and its process types."""
    spec, skeleton, errs = _dict(spec), _dict(skeleton), []
    sd, kd = _dict(spec.get("meta")).get("depth"), _dict(skeleton.get("meta")).get("depth")
    if sd != kd:
        errs.append(f"meta.depth: '{sd}' differs from the approved skeleton's depth '{kd}'")
    for key in ("objects", "processes"):
        allowed = [x.get("id") for x in _dicts(skeleton.get(key))]
        have = {x.get("id") for x in _dicts(spec.get(key))}
        for x in _dicts(spec.get(key)):
            if x.get("id") not in allowed:
                errs.append(f"{key}: '{x.get('id')}' is not in the approved skeleton")
        for a in allowed:
            if a not in have:
                errs.append(f"{key}: '{a}' is in the approved skeleton but missing")
    types = {p.get("id"): p.get("type") for p in _dicts(skeleton.get("processes"))}
    for p in _dicts(spec.get("processes")):
        if p.get("id") in types and p.get("type") != types[p["id"]]:
            errs.append(f"processes: '{p['id']}' has type '{p.get('type')}', the approved skeleton says '{types[p['id']]}'")
    ctl = [c.get("id") for c in _dicts(skeleton.get("controls"))]
    for q in _dicts(spec.get("quantities")):
        if q.get("role") in ("param", "bool", "enum") and q.get("id") not in ctl:
            errs.append(f"quantities: {q.get('role')} quantity '{q.get('id')}' is not a control in the approved skeleton")
    qids = {q.get("id") for q in _dicts(spec.get("quantities"))}
    driven = {c.get("quantity") for c in _dicts(spec.get("controls"))}
    for a in ctl:
        if a not in qids or a not in driven:
            errs.append(f"controls: approved control '{a}' needs a quantity with id '{a}' and an entry in controls")
    if errs:
        raise SpecError(errs)


def envelope(role, context, task, output, constraints):
    """role / context / task / output / constraints: the same shape for every Gemini call."""
    return (f"ROLE: {role}\n\nCONTEXT:\n{json.dumps(context, ensure_ascii=False)}\n\nTASK: {task}\n\n"
            f"OUTPUT: {output}\n\nCONSTRAINTS:\n" + "\n".join(f"- {c}" for c in constraints))


OBJECT_KINDS = ("body", "particle", "molecule", "compartment", "membrane", "organelle", "organism", "field", "wave",
                "path", "instrument", "source")

# Rules the validator enforces, stated in both prompts so the model gets them right the first time.
ID_RULES = [
    "Every id matches ^[a-z][a-z0-9_]{0,19}$ (lowercase, at most 20 characters); generated ids such as st_<process id>, rt_<process id> and "
    "<process id>_<state> must stay within 24 characters.",
    "Reserved ids you may not use: stage, t, pi, the function names (sin, cos, sqrt, min, max, ...), and any id starting with st_, tm_ or rt_ (the compiler generates those).",
]

COMPILE_RULES = [
    "Narration 'at' is exactly 'start', a sequence step id, or an event id.",
    "An event process's 'set' runs at EVERY step while 'when' is true, so 'when' must become false once 'set' has run "
    "(a bounce: when 'y <= 0 && vy < 0', set vy to '-e*vy'). A time guard such as 't - t_last > 0.2' does NOT make it "
    "fire once. To time or count something (one full swing, a lap) use a state flag quantity whose equation is '0' and "
    "two events: when 'theta < 0 && armed < 0.5' set armed '1'; when 'theta >= 0 && armed > 0.5' set period 't - t_last', "
    "t_last 't', armed '0'.",
    "Presets may set only param, bool or enum quantities.",
    "Widget pairing: drag needs a state quantity; slider, select and toggle need a param, enum or bool quantity.",
    "objects.part and every binding part must be a key from PARTS; with no PARTS, leave part out.",
    'Each views.bindings entry is {"part": PARTS key, "attr": one of ' + ", ".join(BINDING_ATTRS)
    + ', "expr": expression of declared ids, "origin": [x, y] in SVG units or center|top|bottom|left|right (for rotate '
    'and scale), "increase_moves": left|right|up|down for translateX/translateY/rotate, or clockwise|counterclockwise '
    'for rotate (the screen direction the part moves when the quantity grows)}. "attr" is required and spelled exactly '
    'as listed. Example: {"part": "bob", "attr": "rotate", "expr": "deg(theta)", "origin": [0, 0], '
    '"increase_moves": "right"}.',
    "scope.excludes terms (case-insensitive, as whole words) may not appear in any label (objects, quantities, processes), narration text, "
    "process name or say, nor in meta.title, learning_goals, challenge.goal, what_if, preset labels, plot titles or vector labels.",
    "Every reactant, product and transported species needs a count quantity (role count) whose 'of' is that object "
    "(and 'in' the compartment when compartments are used): a transport process needs one for its 'from' compartment AND "
    "one for its 'to' compartment; molecules named in a balance_check need a formula, and the atoms of each element must "
    "balance exactly between reactants and products.",
    "Preset values: numbers within [min, max] for params, true/false for bool, an option from 'values' for enum.",
    "Labels are strings: objects and quantities at most 40 characters, processes at most 60; formula is a string such as 'C6H12O6'; reaction coefficients n "
    "are numbers > 0; transition 'after' is a number of seconds >= 0; every agents rule has a 'rate' expression string.",
    "Quantity role is one of " + ", ".join(ROLES) + ". Transition states use lowercase letters, digits and _, and "
    "'<process id>_<state>' may not equal another id. An agents rule kind is " + ", ".join(AGENT_KINDS) + " and its "
    "'count' is a count or state quantity. A transport moves between two different compartments 'from' and 'to'.",
    "Sequence steps are dynamics, reaction, transport, transition, agents or event processes (never a law); each step "
    "runs from its stage on.",
    "Every derived quantity has an 'expr' string. views.readouts is a list of quantity id STRINGS (not objects) and "
    "views.plots 'x', 'y' and 'series' hold declared quantity ids (x may also be 't' for a time plot); each views.particles entry has 'of' (an object id), 'count_from' (a count quantity id) "
    "and 'in' (a compartment object id).",
]

# How bindings move the picture: the parts of deepzoom.SYSTEM_SIM's BINDINGS and ATTACH sections that the explainer
# path needs too (the React app builds every LIVE model through SYSTEM_COMPILE).
BINDING_GUIDE = [
    "When PARTS are given, set views.drawn to the pose the picture shows: {state, count, param, bool or enum id: value} for every quantity "
    "that moves a part, read off the PARTS geometry (a string from the pivot [0, 0] to [116, 320] hangs 20 degrees right "
    "of vertical, so theta = 0.349). The engine uses that pose as "
    "the reference, so write ABSOLUTE binding expressions ('deg(theta)', 'y*120', '1 + x/0.4') and make drawn match the "
    "picture; a quantity left out of drawn is taken to be drawn at its init/value.",
    "increase_moves is the screen direction the part's centre moves when the quantity in its expr INCREASES (height y "
    "grows: 'up'; a pendulum angle measured to the right grows: 'right'); the engine fixes the sign from it, so write the "
    "physics and never flip signs for SVG's y-down. A part turning about a point inside itself (a wheel, a see-saw beam) "
    "uses clockwise or counterclockwise.",
    "rotate and scale turn about 'origin': the real pivot, hinge or fixed end in SVG units from PARTS (a pendulum's "
    "pivot, never the bob's centre). Parts that move together (string and bob) each get the same expr and origin. Springs, "
    "ropes and rods between a fixed point and a moving part scale about the fixed end; the object at the moving end "
    "translates.",
    "SVG y grows DOWN and the model's equilibrium is the real one on screen (a pendulum hangs straight down). Convert "
    "metres to SVG units with a scale read from PARTS (a 340-unit string with length 1 m is 340 units per metre); typical "
    "motion spans 5-30% of VIEWBOX, and motion that never ends needs an event that stops it before it leaves the picture.",
    "Bind a carrier's motion ONCE, on the carrying part (a beam, a cart, a wheel), and list what it carries in views.attach "
    "as {\"part\": rider, \"to\": carrier, \"mode\": \"rigid\" | \"pin\"}: rigid turns with the carrier (spokes, a "
    "dimension line along a beam, a bolted load), pin follows its contact point and stays upright (a weight hanging from a "
    "beam end, a passenger). Never repeat the carrier's rotate or translate on a rider.",
]


def depth_block():
    lines = ["DEPTH (meta.depth decides how much the explainer carries; the learner chose it):"]
    for d in DEPTHS:
        L = LIMITS_BY_DEPTH[d]
        lines.append(f"- {d}: {DEPTH_MEANING[d]}. Limits: objects <= {L['objects']}, processes <= {L['processes']}, "
                     f"controls <= {L['controls']}, quantities <= {L['quantities']}, presets <= {L['presets']}, "
                     f"plots <= {L['plots']}, readouts <= {L['readouts']}, narration <= {L['narration']} lines of "
                     f"<= {L['narration_chars']} chars, learning_goals <= {L['learning_goals']}.")
    return lines


SCHEMA_SUMMARY = """ExplainerSpec 1.0 top level: spec_version ("1.0"), meta {topic,title,domain,level,language,depth}, learning_goals [str],
scope {includes[], excludes[], simplifications[]}, objects [{id,label,kind,inside?,part?,formula?}] (kind: body, particle, molecule,
compartment, membrane, organelle, organism, field, wave, path, instrument, source), quantities [{id,label,unit,role,min,max,init|value,
of?}] (role: state, param, derived, count, enum, bool), processes [{id,label,type,...}] typed: dynamics {equations per state},
reaction {where,reactants[{species,n}],products[{species,n}],rate,balance_check[elements],energy?}, transport {species,from,to,via?,
mode passive|facilitated|active,rate}, transition {states,initial,transitions[{from,to,when|after}]}, agents {count,rules}, law
{sets:{quantity:expr}}, event {when,set,say}, sequence {steps[process ids],advance auto|click}; controls [{quantity,widget,label}],
presets [{label,set:{param:value}}], clock {unit,time_scale}, views {bindings,attach,vectors,trails,flows,plots,particles,readouts,
drawn {state, count, param, bool or enum id: number}}, narration [{at,say}], challenge {goal,check}, what_if [str]."""

_PROCESS_HINTS = ("dynamics (an ODE) for motion and forces, reaction for chemistry and biochemistry, transport for membranes and "
                  "compartments, transition for gated or attached states, agents for populations, law for static relations, "
                  "sequence for staged processes, event for one-off instant changes")

SYSTEM_PROPOSE = envelope(
    "explainer designer for school/university students",
    {"inputs": "TOPIC, LEVEL, NARRATION, EXPERIMENT BRIEF and the picture's PARTS are given in the user message, "
               "sometimes with THE LEARNER ALSO WANTS (a wish the current model could not show)",
     "DEPTH": depth_block()},
    "Propose the skeleton of one explainer for the topic: what it contains and what it leaves out, for the learner to approve.",
    'ONLY a JSON object {"meta": {topic,title,domain,level,language,depth}, "learning_goals": [str], '
    '"scope": {includes[], excludes[], simplifications[]}, "objects": [{id,label,kind}], '
    '"processes": [{id,label,type}], "controls": [{id,label,widget}]}. The skeleton only: no equations, no bindings. '
    "ids match ^[a-z][a-z0-9_]{0,19}$. A control id is the id of the quantity it will drive. Objects, processes and "
    "controls share one id namespace: an object 'oxygen' and a control 'oxygen_on', never the same id.",
    ["Object, process and control counts and learning goals stay within the limits of the requested meta.depth (see DEPTH).",
     "When THE LEARNER ALSO WANTS is given, include the objects, processes and controls it needs, within the depth "
     "limits (drop less important ones to make room), and never list them in scope.excludes.",
     f"Choose each process type from {', '.join(PROCESS_TYPES)}: {_PROCESS_HINTS}.",
     "scope.excludes lists 2-5 tempting but off-topic items; they may not appear (as whole words, in any case) in any "
     "label, in meta.title or in learning_goals.",
     "scope.simplifications states every illustrative number (for example 'about 30 ATP per glucose').",
     "Control widgets: slider, toggle, select or stepper.",
     "Every object, process and control has a 'label' string (objects and controls at most 40 characters, processes at "
     "most 60); learning_goals and the "
     "scope lists are lists of strings; meta.title is a string.",
     f"Object kind is one of: {', '.join(OBJECT_KINDS)}.",
     *ID_RULES,
     "Say only what is established science, at the requested depth."])

SYSTEM_COMPILE = envelope(
    "simulation compiler",
    {"inputs": "TOPIC, LEVEL, NARRATION, EXPERIMENT BRIEF, SKELETON (the approved skeleton JSON), PARTS (SVG parts, may be "
               "empty) and VIEWBOX are given in the user message",
     "DEPTH": depth_block(), "EXPR_HELP": EXPR_HELP},
    "Return a full ExplainerSpec 1.0 that uses ONLY the object, process and control ids of the approved skeleton and keeps its "
    "meta.depth, scope and process types.",
    "ONLY the ExplainerSpec JSON object. Schema summary: " + SCHEMA_SUMMARY.replace("\n", " "),
    ["Use every skeleton object, process and control id, and only those; never add, drop or rename them, never change "
     "meta.depth or a process type. Keep all of the skeleton's scope.excludes.",
     *ID_RULES, *COMPILE_RULES,
     "Every param, bool and enum quantity is a skeleton control id and has an entry in controls.",
     "Keep counts per molecule species (role count, 'of' the species) and give formulas on molecules so reactions balance; "
     "list the elements in balance_check.",
     "Units are SI. Expressions use only declared ids and the EXPR_HELP grammar.",
     "Stay within the DEPTH limits; scope.excludes terms may not appear in labels, narration, process names or any other "
     "text the learner sees: rephrase a skeleton title, learning goal or label that contains one.",
     "Bind views to the given PARTS keys only; with no PARTS, use particles and readouts, no bindings and no drawn.",
     *BINDING_GUIDE,
     "The challenge check must be false at the start values."])


def repair_text(errors):
    return "Your previous answer was rejected:\n" + "\n".join(f"- {e}" for e in errors) + "\nReturn the corrected, complete JSON."
