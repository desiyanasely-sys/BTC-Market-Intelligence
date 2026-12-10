import unittest

from strategy.engine import classify_ratio, detect_rule, qualify_signal


class StrategyRulesTest(unittest.TestCase):
    def test_all_eight_rules(self):
        cases = [
            ("up", "up", "positive", 1),
            ("up", "up", "negative", 2),
            ("up", "down", "positive", 3),
            ("up", "down", "negative", 4),
            ("down", "down", "negative", 5),
            ("down", "down", "positive", 6),
            ("down", "up", "negative", 7),
            ("down", "up", "positive", 8),
        ]
        for price, oi, funding, expected in cases:
            with self.subTest(rule=expected):
                self.assertEqual(detect_rule(price, oi, funding)["rule"], expected)

    def test_ratio_bands(self):
        expected = {
            1.50: "long_dominant_strong",
            1.20: "long_dominant",
            1.05: "long_dominant",
            1.00: "balanced",
            0.95: "short_dominant",
            0.80: "short_dominant",
            0.79: "short_dominant_strong",
        }
        for value, label in expected.items():
            with self.subTest(value=value):
                self.assertEqual(classify_ratio(value), label)

    def test_crowded_long_is_recorded_but_not_qualified(self):
        result = qualify_signal(detect_rule("up", "up", "positive"), 1.50)
        self.assertEqual(result["raw_signal"]["rule"], 1)
        self.assertFalse(result["qualified"])

    def test_moderate_ratio_does_not_block_candidate(self):
        result = qualify_signal(detect_rule("up", "up", "negative"), 1.05)
        self.assertTrue(result["qualified"])


if __name__ == "__main__":
    unittest.main()
