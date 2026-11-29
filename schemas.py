"""JSON schemas for Gemini's structured output (generationConfig.responseJsonSchema), one per Gemini call in deepzoom.py.

With a schema Gemini answers in exactly that shape: no missing keys, no wrong types, no made-up enum values, ids or part
keys. Those mistakes used to cost a second "repair" call. What a schema cannot say (expressions, balanced reactions,
physics) is still checked by the validators and repaired as before.

Three rules, all measured on the live API (2026-11-29):
- Gemini emits ONLY the properties a schema lists. A field left out is silently dropped, even with additionalProperties:
  true, and a bare {"type": "object"} comes back empty. So every schema lists every field the validators and the browser
  read. tests/test_schemas.py pins this: the fixture SimSpecs pass through their schema unchanged. A free-key map
  ({"<id>": value}) needs a typed additionalProperties.
- Gemini refuses schemas with "too many states for serving". Array lengths (minItems/maxItems) on big objects are the
  costliest; enums, patterns and nesting add up. So: plain types, short enums, lengths only on small lists. A schema states
  only what the validators already require, so a valid answer is never refused. deepzoom.gemini retries without the
  schema if one is ever refused.
- A schema can make a big answer worse. The full ExplainerSpec (/api/explainer/compile) has NO schema, on purpose: the
  only one small enough to be served (the docs/ schema is refused; one flat object for all process types, no array
  lengths, was not) lost in a side-by-side run against no schema (same topics, same time): 2 failed compiles, 1 extra
  repair and 2 spring models that ran into NaN, against none. Optional multi-type fields (quantity init/value:
  number|boolean|string) were simply left out, and whole processes and control quantities went missing. Small, flat
  answers (levels, fact-checks, SimSpecs, the skeleton) are where a schema helps.
"""
import explainer

STR, NUM, BOOL = {"type": "string"}, {"type": "number"}, {"type": "boolean"}
KINDS = ["drawing", "diagram", "chart", "map"]
MAX_ENUM = 40   # more choices than this (a picture with very many parts) stay a plain string: fewer states for Gemini


def obj(props, required=None):
    return {"type": "object", "properties": props, "required": list(props) if required is None else list(required)}


def arr(items, lo=None, hi=None):
    s = {"type": "array", "items": items}
    if lo is not None:
        s["minItems"] = lo
    if hi is not None:
        s["maxItems"] = hi
    return s


def note(schema, text):
    """A description: Gemini reads it as guidance; it adds no constraint (and no states)."""
    return {**schema, "description": text}


def enum(values):
    return {"type": "string", "enum": list(values)}


def enum_or_str(values):
    """One of `values` (part keys, skeleton ids), or any string when there are none or too many to list."""
    vals = [v for v in dict.fromkeys(values or []) if isinstance(v, str) and v]
    return enum(vals) if 0 < len(vals) <= MAX_ENUM else dict(STR)


def amap(value):
    """{"<any key>": value}"""
    return {"type": "object", "additionalProperties": value}


# ---------------------------------------------------------------- levels, directions, fact-check, experiments
DIRECTION = obj({"title": STR, "teaser": STR, "kind": enum(KINDS)})

LEVEL = obj({"lens": STR, "title": STR, "subject": STR, "narration": STR, "picture_kind": enum(KINDS),
             "picture_prompt": STR, "zoom_targets": arr(STR), "directions": arr(DIRECTION, 3, 3),
             "wider": arr(DIRECTION, 2, 2), "contains_label": STR,
             "sources": arr(NUM)})   # numbers of the Tavily WEB FACTS the narration used ([] without facts)


def options(n):
    return obj({"options": arr(DIRECTION, n, n)})


VERIFY = obj({"ok": BOOL, "severity": enum(["none", "minor", "major"]), "issues": arr(STR, 0, 3), "score": NUM,
              "better_prompt": STR})

EXPERIMENT = obj({"lens": STR, "title": STR, "subject": STR, "narration": STR, "picture_prompt": STR,
                  "zoom_targets": arr(STR), "sim_brief": STR})

EXPERIMENTS = obj({"options": arr(obj({"title": STR, "teaser": STR, "idea": STR}), 3, 3)})

INTENT = obj({"kind": enum(["explore", "experiment"]), "idea": STR})   # api_intent: the start screen's search box


# ---------------------------------------------------------------- views: shared by SimSpec, what-if and ExplainerSpec
MOVES = ["left", "right", "up", "down", "clockwise", "counterclockwise"]
MOTIONS = ["random_walk", "drift", "still"]


def views(part_keys):
    """The picture-side lists, every field validate_spec reads. Part references are the picture's own keys."""
    part = enum_or_str(part_keys)
    point = arr(NUM, 2, 2)
    return {
        "bindings": arr(obj({"part": part, "attr": enum(list(explainer.TRANSFORMS) + list(explainer.STYLES)), "expr": STR,
                             "origin": {"anyOf": [point, STR]}, "increase_moves": enum(MOVES), "range": point,
                             "colors": arr(STR, 2, 2)}, ["part", "attr", "expr"])),
        "attach": arr(obj({"part": part, "to": part, "mode": enum(["rigid", "pin"])}, ["part", "to"])),
        "vectors": arr(obj({"label": STR, "at": {"anyOf": [part, point]}, "dx": STR, "dy": STR, "color": STR},
                           ["at", "dx", "dy"])),
        "trails": arr(obj({"part": part, "color": STR}, ["part"])),
        "flows": arr(obj({"along": part, "speed": STR, "count": NUM, "color": STR}, ["along"])),
        "plots": arr(obj({"title": STR, "series": note(arr(STR), "ids of the lines plotted against time"),
                          "x": note(STR, "phase plot only: ONE id on the x axis"),
                          "y": note(STR, "phase plot only: ONE id on the y axis; several lines go in series")}, ["title"])),
        "readouts": arr(STR),
    }


# ---------------------------------------------------------------- LIVE: SimSpec and what-if
STATE = obj({"id": STR, "label": STR, "unit": STR, "init": NUM}, ["id", "label", "unit", "init"])
PARAM = obj({"id": STR, "label": STR, "unit": STR, "min": NUM, "max": NUM, "value": NUM,
             "widget": enum(explainer.WIDGETS), "options": arr(STR), "source_query": STR},
            ["id", "label", "unit", "min", "max", "value"])
DERIVED = obj({"id": STR, "label": STR, "unit": STR, "expr": STR}, ["id", "expr"])
TEMPLATES = ["pendulum", "oscillator", "projectile", "incline", "mechanism", "flow_loop", "population", "circuit",
             "control_loop", "reaction", "thermal", "cycle", "custom_ode"]


def _sim_body(part_keys):
    return {"title": STR, "explain": STR, "state": arr(STATE), "params": arr(PARAM), "derived": arr(DERIVED),
            "equations": amap(STR), "drawn": amap(NUM), "time_scale": NUM, **views(part_keys),
            "events": arr(obj({"when": STR, "set": amap(STR), "say": STR}, ["when"])),
            "challenge": obj({"goal": STR, "check": STR}), "what_if": arr(STR),
            "presets": arr(obj({"label": STR, "set": amap(NUM)}, ["label", "set"])),
            "particles": arr(obj({"part": {"type": ["string", "null"]}, "count_from": STR, "color": STR,
                                  "motion": enum(MOTIONS), "max": NUM, "label": STR}, ["count_from"]))}


def simspec(part_keys):
    body = _sim_body(part_keys)
    body["state"] = arr(STATE, 1)
    return obj({"template": enum(TEMPLATES), **body}, ["template", "title", "explain", "state", "params", "equations"])


def whatif(part_keys):
    """A what-if reply. "params"/"state" stay free maps (a patch may add the param it then sets); the server checks ids."""
    return obj({"say": STR, "params": amap(NUM), "state": amap(NUM), "restart": BOOL,
                "patch": obj(_sim_body(part_keys), [])}, ["say"])


# ---------------------------------------------------------------- explainer: skeleton and full ExplainerSpec
ID = {"type": "string", "pattern": "^[a-z][a-z0-9_]{0,19}$"}   # explainer.ID_RE: the skeleton's ids, checked first
META = {"topic": STR, "title": STR, "domain": STR, "level": STR, "language": STR}
SCOPE = obj({k: arr(STR) for k in ("includes", "excludes", "simplifications")})


def _limits(depth):
    return explainer.LIMITS_BY_DEPTH.get(depth) or explainer.LIMITS_BY_DEPTH["moderate"]


def skeleton(depth):
    lim, ll = _limits(depth), explainer.LABEL_LIMITS

    def item(extra, kinds, label_max):
        return obj({"id": ID, "label": {"type": "string", "maxLength": label_max}, extra: enum(kinds)})
    return obj({"meta": obj({**META, "depth": enum([depth] if depth in explainer.DEPTHS else explainer.DEPTHS)},
                            ["topic", "title", "domain", "level", "depth"]),
                "learning_goals": arr(STR, 1, lim["learning_goals"]), "scope": SCOPE,
                "objects": arr(item("kind", explainer.OBJECT_KINDS, ll["objects"]), 1, lim["objects"]),
                "processes": arr(item("type", explainer.PROCESS_TYPES, ll["processes"]), 1, lim["processes"]),
                "controls": arr(item("widget", explainer.SKELETON_WIDGETS, ll["controls"]), 0, lim["controls"])})
