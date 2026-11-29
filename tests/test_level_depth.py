import unittest
from unittest import mock
import deepzoom


def fake(*answers):
    q = list(answers)
    return mock.patch.object(deepzoom, "gemini", side_effect=lambda *a, **k: q.pop(0))


ANS = {"title": "Cell", "narration": "n", "picture_prompt": "p", "picture_kind": "diagram",
       "zoom_targets": ["a", "b", "c", "d", "e", "f", "g"], "directions": [], "wider": []}
START = {"topic": "cell", "action": {"type": "start", "value": "cell"}}


class LevelDepth(unittest.TestCase):
    def test_level_prompt_and_trim(self):
        with fake(dict(ANS)) as g:
            r = deepzoom.api_level({**START, "depth": "basic"})
        self.assertIn("DEPTH: basic — label 3–4 parts, narration 30–50 words", str(g.call_args_list[0]))
        self.assertEqual(len(r["zoom_targets"]), 4)

    def test_level_default_depth_is_moderate(self):
        with fake(dict(ANS)) as g:
            r = deepzoom.api_level(dict(START))
        self.assertIn("DEPTH: moderate — label 4–6 parts, narration 45–80 words", str(g.call_args_list[0]))
        self.assertEqual(len(r["zoom_targets"]), 6)

    def test_level_rejects_unknown_depth(self):
        with self.assertRaises(deepzoom.ApiError) as e:
            deepzoom.api_level({**START, "depth": "extreme"})
        self.assertEqual(e.exception.status, 400)

    def test_system_prompts_follow_depth(self):
        for s in (deepzoom.SYSTEM_LEVEL, deepzoom.SYSTEM_EXPERIMENT):
            self.assertIn("DEPTH", s)
        self.assertNotIn("45-80 words", deepzoom.SYSTEM_LEVEL)
        self.assertNotIn("40-70 words", deepzoom.SYSTEM_EXPERIMENT)

    def test_experiment_depth_prompt_trim_and_reject(self):
        ans = {"title": "t", "narration": "n", "picture_prompt": "p", "sim_brief": "b",
               "zoom_targets": list("abcdefgh")}
        with fake(dict(ans)) as g:
            r = deepzoom.api_experiment({"idea": "pendulum", "depth": "deep"})
        self.assertIn("DEPTH: deep — label 5–8 parts, narration 70–110 words", str(g.call_args_list[0]))
        self.assertEqual(len(r["zoom_targets"]), 8)
        with fake(dict(ans)) as g:
            r = deepzoom.api_experiment({"idea": "pendulum", "depth": "basic"})
        self.assertEqual(len(r["zoom_targets"]), 4)
        with self.assertRaises(deepzoom.ApiError) as e:
            deepzoom.api_experiment({"idea": "x", "depth": "extreme"})
        self.assertEqual(e.exception.status, 400)


if __name__ == "__main__":
    unittest.main()
