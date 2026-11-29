import copy
import json
import unittest
from pathlib import Path

import deepzoom
import explainer
from explainer import SpecError, compile_to_simspec, validate_explainer

ROOT = Path(__file__).resolve().parent.parent   # not the working directory: the suite runs from anywhere
PENDULUM = json.loads((ROOT / "docs" / "explainer-spec" / "examples" / "pendulum.json").read_text())
PARTS = ["pivot", "string", "bob"]


def with_binding(**b):
    s = copy.deepcopy(PENDULUM)
    s["views"]["bindings"] = [b]
    return s


class Bindings(unittest.TestCase):
    def test_missing_attr_is_an_explainer_error(self):
        s = with_binding(part="bob", expr="deg(theta)")
        with self.assertRaisesRegex(SpecError, r"views\.bindings\[0\]\.attr"):
            validate_explainer(s, PARTS)

    def test_unknown_attr_rejected(self):
        with self.assertRaisesRegex(SpecError, r"views\.bindings\[0\]\.attr: 'rotation'"):
            validate_explainer(with_binding(part="bob", attr="rotation", expr="deg(theta)"), PARTS)

    def test_bad_expr_rejected(self):
        with self.assertRaisesRegex(SpecError, r"views\.bindings\[0\]\.expr"):
            validate_explainer(with_binding(part="bob", attr="rotate", expr="deg(phi)"), PARTS)

    def test_bad_increase_moves_rejected(self):
        with self.assertRaisesRegex(SpecError, r"views\.bindings\[0\]\.increase_moves"):
            validate_explainer(with_binding(part="bob", attr="rotate", expr="deg(theta)", increase_moves="sideways"), PARTS)

    def test_valid_binding_passes_both_gates(self):
        s = with_binding(part="bob", attr="rotate", expr="deg(theta)", origin=[0, 0], increase_moves="right")
        validate_explainer(s, PARTS)
        deepzoom.validate_spec(compile_to_simspec(s), PARTS, strict=True)

    def test_one_source_for_attrs(self):
        self.assertEqual(deepzoom.TRANSFORMS + deepzoom.STYLES, explainer.BINDING_ATTRS)

    def test_compile_prompt_explains_bindings(self):
        for phrase in ('"attr"', "translateX", "increase_moves", "origin", "dashFlow"):
            self.assertIn(phrase, explainer.SYSTEM_COMPILE)


if __name__ == "__main__":
    unittest.main()
