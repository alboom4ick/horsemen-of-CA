import os
import unittest
from unittest import mock

import deepzoom


class Voice(unittest.TestCase):
    def test_gradium_when_key_is_set(self):
        with mock.patch.dict(os.environ, {"GRADIUM_API_KEY": "k"}, clear=False):
            os.environ.pop("DEEPZOOM_VOICE", None)
            self.assertTrue(deepzoom.use_gradium())

    def test_browser_without_key(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("DEEPZOOM_VOICE", None)
            os.environ.pop("GRADIUM_API_KEY", None)
            self.assertFalse(deepzoom.use_gradium())

    def test_browser_can_be_forced(self):
        with mock.patch.dict(os.environ, {"DEEPZOOM_VOICE": "browser", "GRADIUM_API_KEY": "k"}):
            self.assertFalse(deepzoom.use_gradium())

    def test_gradium_can_be_asked_for(self):
        with mock.patch.dict(os.environ, {"DEEPZOOM_VOICE": "Gradium"}):
            self.assertTrue(deepzoom.use_gradium())


if __name__ == "__main__":
    unittest.main()
