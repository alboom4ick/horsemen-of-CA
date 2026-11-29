"""The server's expression checker, its id rule and the test evaluator against the shared corpus that
web/src/live/expr.test.ts runs through the browser's compileExpr (tests/fixtures/expr_corpus.json).

The server may be stricter than the browser, never looser: whatever check_expr or validate_spec accepts, the browser
must be able to read, or a cached model or a what-if patch breaks on screen."""
import json, math, unittest
from pathlib import Path

import deepzoom
from exprcheck import check_expr
from tests.simrun import compile_expr

CORPUS = json.loads((Path(__file__).resolve().parent / "fixtures" / "expr_corpus.json").read_text(encoding="utf-8"))
SPECIAL = {"inf": math.inf, "-inf": -math.inf, "nan": math.nan}


def want(v):
    return SPECIAL[v] if isinstance(v, str) else float(v)


def same(got, exp):
    if math.isnan(exp):
        return math.isnan(got)
    if math.isinf(exp):
        return got == exp
    return abs(got - exp) <= 1e-9 * max(1.0, abs(exp))


def server_accepts_id(i):
    try:
        deepzoom.validate_spec({"state": [{"id": i, "init": 0}], "equations": {i: "0"}}, [], strict=True)
        return True
    except ValueError:
        return False


def simrun_reads(i):
    try:
        return compile_expr(i)({i: 5.0}) == 5.0
    except ValueError:
        return False


class Expressions(unittest.TestCase):
    def test_corpus_is_well_formed(self):
        self.assertGreater(len(CORPUS["expressions"]), 50)
        for c in CORPUS["expressions"]:
            self.assertTrue(("value" in c) != (c.get("ok") is False), c["name"])

    def test_simrun_matches_the_browser(self):
        for c in CORPUS["expressions"]:
            with self.subTest(c["name"], src=c["src"]):
                if c.get("ok") is False:
                    with self.assertRaises(ValueError):
                        compile_expr(c["src"])
                    continue
                got = compile_expr(c["src"])({k: float(v) for k, v in (c.get("env") or {}).items()})
                self.assertTrue(same(got, want(c["value"])), f"{c['src']!r}: got {got}, want {c['value']}")

    def test_check_expr_is_never_looser_than_the_browser(self):
        for c in CORPUS["expressions"]:
            names = set(c.get("env") or {}) | set(c.get("names") or [])
            with self.subTest(c["name"], src=c["src"]):
                if c.get("ok") is False or c.get("check") is False:
                    with self.assertRaises(ValueError):
                        check_expr(c["src"], names)
                    continue
                cleaned = check_expr(c["src"], names)   # what the server stores and the browser compiles
                got = compile_expr(cleaned)({k: float(v) for k, v in (c.get("env") or {}).items()})
                self.assertTrue(same(got, want(c["value"])), f"{cleaned!r}: got {got}, want {c['value']}")


class Ids(unittest.TestCase):
    def test_server_id_rule(self):
        for c in CORPUS["ids"]:
            with self.subTest(c["name"], id=c["id"]):
                self.assertEqual(server_accepts_id(c["id"]), c["ok"])

    def test_simrun_reads_ids_like_the_browser(self):
        for c in CORPUS["ids"]:
            with self.subTest(c["name"], id=c["id"]):
                self.assertEqual(simrun_reads(c["id"]), c.get("browser", c["ok"]))

    def test_every_accepted_id_is_readable(self):
        for c in CORPUS["ids"]:
            if c["ok"]:
                self.assertTrue(c.get("browser", True), c["name"])

    # In Python '$' also matches before a trailing newline, so an IDENT ending in '$' takes 'x\n' as a state id (and the
    # what-if 'values' filter as a key) that no expression, server or browser, can ever name. IDENT must end in \Z.
    def test_trailing_newline_id_rejected(self):
        for i in ("x\n", "theta\n"):
            self.assertFalse(server_accepts_id(i), f"{i!r}: exprcheck.IDENT must end in \\Z, not $")
            self.assertIsNone(deepzoom.IDENT.match(i), repr(i))


if __name__ == "__main__":
    unittest.main()
