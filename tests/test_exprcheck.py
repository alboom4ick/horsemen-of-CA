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
