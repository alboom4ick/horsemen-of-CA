"""The answer schemas (schemas.py) and how deepzoom.gemini sends them. No network.

Gemini emits only the properties a schema lists and silently drops the rest (measured on the live API), so the key test
here is `keep`: it does what Gemini does to an answer, and the fixture SimSpecs must come through unchanged. A field the schema forgot would vanish from every answer. `violations` checks the rest: types, enums,
required keys, lengths, patterns."""
import ast, copy, json, re, unittest
from pathlib import Path
from unittest import mock

import deepzoom, explainer, schemas

ROOT = Path(__file__).resolve().parent.parent
SIMS = {p.name: json.loads(p.read_text(encoding="utf-8")) for p in (ROOT / "tests" / "fixtures").glob("*.simspec.json")}
EXAMPLES = {}
for p in (ROOT / "docs" / "explainer-spec" / "examples").glob("*.json"):
    d = json.loads(p.read_text(encoding="utf-8"))
    EXAMPLES[p.name] = d.get("explainer", d)
OK = (json.dumps({"candidates": [{"content": {"parts": [{"text": '{"a": 1}'}]}}]}).encode(), "application/json")


def keep(schema, v):
    """What Gemini does to `v` under `schema`: only listed properties survive (typed maps keep every key)."""
    if "anyOf" in schema:
        for s in schema["anyOf"]:
            if not violations(s, v):
                return keep(s, v)
        return keep(schema["anyOf"][0], v)
    if isinstance(v, dict):
        if "properties" in schema:
            return {k: keep(schema["properties"][k], x) for k, x in v.items() if k in schema["properties"]}
        if isinstance(schema.get("additionalProperties"), dict):
            return {k: keep(schema["additionalProperties"], x) for k, x in v.items()}
        return {}
    if isinstance(v, list) and "items" in schema:
        return [keep(schema["items"], x) for x in v]
    return v


TYPES = {"string": str, "number": (int, float), "boolean": bool, "object": dict, "array": list, "null": type(None)}


def violations(schema, v, path="$"):
    """Where `v` breaks `schema` (the subset schemas.py uses)."""
    if "anyOf" in schema:
        return [] if any(not violations(s, v, path) for s in schema["anyOf"]) else [f"{path}: matches no anyOf branch"]
    out = []
    types = schema.get("type")
    if types:
        types = types if isinstance(types, list) else [types]
        if not any(isinstance(v, TYPES[t]) and not (t == "number" and isinstance(v, bool)) for t in types):
            return [f"{path}: {type(v).__name__} is not {'/'.join(types)}"]
    if "enum" in schema and v not in schema["enum"]:
        out.append(f"{path}: {v!r} not in enum")
    if isinstance(v, str):
        if "pattern" in schema and not re.search(schema["pattern"], v):
            out.append(f"{path}: {v!r} does not match {schema['pattern']}")
        if len(v) > schema.get("maxLength", 10 ** 9):
            out.append(f"{path}: longer than {schema['maxLength']}")
    if isinstance(v, list):
        if not schema.get("minItems", 0) <= len(v) <= schema.get("maxItems", 10 ** 9):
            out.append(f"{path}: {len(v)} items, allowed {schema.get('minItems', 0)}..{schema.get('maxItems', 'any')}")
        for i, x in enumerate(v):
            out += violations(schema.get("items", {}), x, f"{path}[{i}]")
    if isinstance(v, dict):
        out += [f"{path}: missing '{k}'" for k in schema.get("required", []) if k not in v]
        for k, x in v.items():
            if k in schema.get("properties", {}):
                out += violations(schema["properties"][k], x, f"{path}.{k}")
            elif isinstance(schema.get("additionalProperties"), dict):
                out += violations(schema["additionalProperties"], x, f"{path}.{k}")
    return out


def sim_parts(spec):
    parts = {b.get("part") for b in spec.get("bindings", [])} | {t.get("part") for t in spec.get("trails", [])}
    parts |= {p.get("part") for p in spec.get("particles", []) if p.get("part")}
    return sorted(p for p in parts if p)


def skeleton_of(ex):
    """The approved skeleton an example ExplainerSpec was compiled from."""
    return {"meta": ex["meta"], "learning_goals": ex.get("learning_goals", []), "scope": ex.get("scope", {}),
            "objects": [{"id": o["id"], "label": o["label"], "kind": o["kind"]} for o in ex["objects"]],
            "processes": [{"id": p["id"], "label": p["label"], "type": p["type"]} for p in ex["processes"]],
            "controls": [{"id": c["quantity"], "label": c.get("label", c["quantity"]), "widget": c["widget"]}
                         for c in ex.get("controls", [])]}


class NothingIsLost(unittest.TestCase):
    def test_fixture_simspecs_survive_their_schema(self):
        self.assertTrue(SIMS)
        for name, spec in SIMS.items():
            with self.subTest(name):
                sch = schemas.simspec(sim_parts(spec))
                self.assertEqual(keep(sch, spec), spec)
                # the fixtures are compiled specs without a template; Gemini is asked for one (the server defaults it)
                self.assertEqual(violations(sch, {"template": "custom_ode", **spec}), [])

    def test_validated_simspecs_survive_too(self):   # every field validate_spec writes is one Gemini may send
        for name, spec in SIMS.items():
            with self.subTest(name):
                out = deepzoom.validate_spec(copy.deepcopy(spec), sim_parts(spec), strict=False)
                out.pop("template", None)
                self.assertEqual(keep(schemas.simspec(sim_parts(spec)), out), out)

    def test_example_skeletons_fit_the_skeleton_schema(self):
        for name, ex in EXAMPLES.items():
            with self.subTest(name):
                sk = skeleton_of(ex)
                sch = schemas.skeleton(ex["meta"]["depth"])
                self.assertEqual(keep(sch, sk), sk)
                self.assertEqual(violations(sch, sk), [])
                explainer.validate_skeleton(sk)

    def test_a_level_answer_fits(self):
        lvl = {"lens": "biology: the heart", "title": "The heart", "subject": "the human heart", "narration": "Hi.",
               "picture_kind": "diagram", "picture_prompt": "a labelled diagram of the human heart",
               "zoom_targets": ["Aorta"], "directions": [{"title": "Valves", "teaser": "x", "kind": "diagram"}] * 3,
               "wider": [{"title": "Chest", "teaser": "y", "kind": "drawing"}] * 2, "contains_label": "",
               "sources": [1, 3]}   # the Tavily facts it used: a field the schema leaves out, Gemini silently drops
        self.assertEqual((keep(schemas.LEVEL, lvl), violations(schemas.LEVEL, lvl)), (lvl, []))
        self.assertEqual(violations(schemas.LEVEL, {**lvl, "directions": lvl["directions"][:2]}),
                         ["$.directions: 2 items, allowed 3..3"])

    def test_a_whatif_answer_fits(self):
        spec = SIMS["pendulum.simspec.json"]
        ans = {"say": "On the Moon.", "params": {"g": 1.62}, "state": {"theta": 0.2}, "restart": True,
               "patch": {"equations": {"omega": "-(g/len)*sin(theta)"}, "what_if": ["Mars?"],
                         "params": [{"id": "m", "label": "Mass", "unit": "kg", "min": 0.1, "max": 5, "value": 1}]}}
        sch = schemas.whatif(sim_parts(spec))
        self.assertEqual((keep(sch, ans), violations(sch, ans)), (ans, []))


class Sending(unittest.TestCase):
    def setUp(self):
        deepzoom.KEYS["gemini"] = "test"
        for p in (mock.patch.object(deepzoom, "log"), mock.patch.dict(deepzoom.NO_SCHEMA, clear=True),
                  mock.patch.object(deepzoom, "GEMINI_LIMIT", deepzoom.Limiter("Gemini", 4, 0)),
                  mock.patch.dict(deepzoom.os.environ, {"GEMINI_MODEL": "main"})):
            p.start()
            self.addCleanup(p.stop)
        deepzoom.os.environ.pop("GEMINI_FALLBACK_MODEL", None)
        self.sent = []

    def fake(self, *answers):
        answers = list(answers)

        def post(url, body, headers, timeout):
            self.sent.append(json.loads(json.dumps(body)))
            a = answers.pop(0)
            if isinstance(a, Exception):
                raise a
            return a
        return mock.patch.object(deepzoom, "post", side_effect=post)

    def test_the_schema_goes_into_generation_config(self):
        with self.fake(OK):
            deepzoom.gemini("sys", [{"text": "x"}], "low", schemas.VERIFY)
        cfg = self.sent[0]["generationConfig"]
        self.assertEqual((cfg["responseMimeType"], cfg["responseJsonSchema"]), ("application/json", schemas.VERIFY))
        with self.fake(OK):
            deepzoom.gemini("sys", [{"text": "x"}])
        self.assertNotIn("responseJsonSchema", self.sent[1]["generationConfig"])

    def test_a_too_complex_schema_falls_back_to_no_schema(self):
        refused = deepzoom.ApiError(400, "The specified schema produces a constraint that has too many states for serving.")
        with self.fake(refused, OK):
            self.assertEqual(deepzoom.gemini("sys", [{"text": "x"}], "low", schemas.LEVEL), {"a": 1})
        self.assertEqual([("responseJsonSchema" in b["generationConfig"]) for b in self.sent], [True, False])
        self.assertEqual(deepzoom.NO_SCHEMA, {})   # only this schema was too much: the next call tries again
        self.assertIn("thinkingConfig", self.sent[1]["generationConfig"])   # the thinking level is kept

    def test_a_model_without_schemas_is_remembered(self):
        unknown = deepzoom.ApiError(400, 'Invalid JSON payload received. Unknown name "responseJsonSchema" at '
                                         "'generation_config': Cannot find field.")
        with self.fake(unknown, OK, OK):
            deepzoom.gemini("sys", [{"text": "x"}], schema=schemas.LEVEL)
            deepzoom.gemini("sys", [{"text": "x"}], schema=schemas.LEVEL)
        self.assertEqual([("responseJsonSchema" in b["generationConfig"]) for b in self.sent], [True, False, False])
        self.assertTrue(deepzoom.NO_SCHEMA["main"])

    def test_other_bad_requests_still_fail(self):
        with self.fake(deepzoom.ApiError(400, "Image is not valid")), self.assertRaises(deepzoom.ApiError):
            deepzoom.gemini("sys", [{"text": "x"}], schema=schemas.VERIFY)
        self.assertEqual(len(self.sent), 1)

    def test_a_repair_is_a_conversation(self):
        prev = {"title": "Pendulum", "state": []}
        with self.fake(OK):
            deepzoom.gemini("sys", [{"text": "build it"}], schema=schemas.LEVEL, repair=(prev, "state is empty; fix it"))
        self.assertEqual(self.sent[0]["contents"], [
            {"role": "user", "parts": [{"text": "build it"}]},
            {"role": "model", "parts": [{"text": json.dumps(prev)}]},
            {"role": "user", "parts": [{"text": "state is empty; fix it"}]}])

    def test_every_gemini_call_sends_a_schema(self):
        tree = ast.parse((ROOT / "deepzoom.py").read_text(encoding="utf-8"))
        calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "gemini"]
        self.assertGreaterEqual(len(calls), 9)
        for c in calls:
            with self.subTest(line=c.lineno):
                if getattr(c.args[0], "attr", "") == "SYSTEM_COMPILE":   # on purpose: see the note in schemas.py
                    self.assertIsInstance(c.args[3], ast.Constant)
                    self.assertIsNone(c.args[3].value)
                    continue
                self.assertTrue(len(c.args) >= 4 or any(k.arg == "schema" for k in c.keywords))


if __name__ == "__main__":
    unittest.main()
