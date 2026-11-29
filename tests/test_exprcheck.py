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
    def test_ascii_only_like_the_browser(self):
        # expr.ts reads \d and \w as ASCII: anything it cannot read must be rejected here, before it is cached.
        for src, names in (("-k*x₀", {"k", "x₀"}), ("٣*x", {"x"}), ("x*٢", {"x"}), ("x*２", {"x"}), ("x\x1c+1", {"x"}),
                           ("x\x85+1", {"x"}), ("v²", {"v²"}), ("ñ+1", {"ñ"})):
            with self.assertRaises(ValueError, msg=repr(src)):
                check_expr(src, names)
        from exprcheck import IDENT
        for bad in ("x₀", "v²", "L₁", "x٣", "ñ"):
            self.assertIsNone(IDENT.match(bad), bad)
        self.assertTrue(IDENT.match("x_0") and IDENT.match("_a1"))
        self.assertEqual(check_expr(" 2.5e-3*x_1 + .5 ", {"x_1"}), "2.5e-3*x_1 + .5")
        self.assertEqual(names_in("x_1*٣"), {"x_1"})

if __name__ == "__main__":
    unittest.main()
