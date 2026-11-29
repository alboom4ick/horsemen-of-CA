import os
import unittest
from unittest import mock

import deepzoom


class Voice(unittest.TestCase):
    def test_browser_voice_is_default(self):
        with mock.patch.dict(os.environ, {"GRADIUM_API_KEY": "k"}, clear=False):
            os.environ.pop("DEEPZOOM_VOICE", None)
            self.assertFalse(deepzoom.use_gradium())

    def test_gradium_is_opt_in(self):
        with mock.patch.dict(os.environ, {"DEEPZOOM_VOICE": "Gradium"}):
            self.assertTrue(deepzoom.use_gradium())

    def test_other_values_mean_browser(self):
        with mock.patch.dict(os.environ, {"DEEPZOOM_VOICE": "browser"}):
            self.assertFalse(deepzoom.use_gradium())


if __name__ == "__main__":
    unittest.main()
