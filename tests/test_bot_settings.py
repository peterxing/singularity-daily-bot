import os
import tempfile
import unittest
from unittest import mock

import bot_settings as s


class TestForecasters(unittest.TestCase):
    def test_counts_and_defaults(self):
        self.assertEqual(["a", "a", "a", "b"], s.parse_forecasters("a*3, b"))
        self.assertEqual(["a"] * 10, s.parse_forecasters("a*50"))
        self.assertEqual(["a", "b"], s.parse_forecasters("a*x, ,b"))

    def test_env_overrides_the_default_ensemble(self):
        with mock.patch.dict(os.environ, {"BOT_FORECASTERS": "m1*2"}):
            self.assertEqual(["m1", "m1"], s.forecasters())
        with mock.patch.dict(os.environ, {"BOT_FORECASTERS": " "}):
            self.assertEqual(s.parse_forecasters(s.DEFAULT_FORECASTERS), s.forecasters())


class TestAggregation(unittest.TestCase):
    def test_mean_then_clamp(self):
        self.assertAlmostEqual(0.4, s.aggregate_binary([0.2, 0.4, 0.6]))
        self.assertEqual(0.97, s.aggregate_binary([0.99, 0.99]))
        self.assertEqual(0.03, s.aggregate_binary([0.01, 0.02]))
        self.assertAlmostEqual(0.5, s.aggregate_binary([0.4, None, 0.6]))

    def test_empty_is_an_error(self):
        with self.assertRaises(ValueError):
            s.aggregate_binary([])

    def test_floor_and_ceiling_stay_in_sane_bounds(self):
        with mock.patch.dict(os.environ, {"BOT_BINARY_FLOOR": "0.5", "BOT_BINARY_CEILING": "1.2"}):
            self.assertEqual((0.2, 0.999), s.binary_floor_and_ceiling())
        with mock.patch.dict(os.environ, {"BOT_BINARY_FLOOR": "bad"}, clear=False):
            self.assertEqual(0.03, s.binary_floor_and_ceiling()[0])


class TestSwitches(unittest.TestCase):
    def test_daily_evidence_switch(self):
        with mock.patch.dict(os.environ, {"BOT_DAILY_EVIDENCE": "off"}):
            self.assertFalse(s.daily_evidence_enabled())
        with mock.patch.dict(os.environ, {"BOT_DAILY_EVIDENCE": ""}):
            self.assertTrue(s.daily_evidence_enabled())

    def test_github_output(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "out")
            with mock.patch.dict(os.environ, {"GITHUB_OUTPUT": path}):
                s.github_output("low_credit", "true")
            with open(path, encoding="utf-8") as f:
                self.assertEqual("low_credit=true\n", f.read())

    def test_no_key_means_no_credit_check(self):
        self.assertIsNone(s.openrouter_credit_remaining(""))


if __name__ == "__main__":
    unittest.main()
