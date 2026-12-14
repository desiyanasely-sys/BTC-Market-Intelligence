import unittest

from strategy.engine import classify_ratio, detect_rule, qualify_signal, qualify_entry_candidate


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

    def test_candidate_requires_both_regimes_aligned(self):
        result = qualify_entry_candidate(
            detect_rule("up", "up", "positive"),
            regime_15m="bullish", regime_1h="mixed", news_sentiment="bullish"
        )
        self.assertFalse(result["qualified"])

    def test_news_blocks_long_when_bearish_or_neutral(self):
        for sentiment in ("bearish", "neutral"):
            result = qualify_entry_candidate(
                detect_rule("up", "up", "positive"),
                regime_15m="bullish", regime_1h="bullish",
                news_sentiment=sentiment
            )
            self.assertFalse(result["qualified"])

    def test_second_pullback_blocked_until_previous_high_breaks(self):
        rule = detect_rule("up", "up", "negative")
        blocked = qualify_entry_candidate(
            rule, regime_15m="bullish", regime_1h="bullish",
            news_sentiment="bullish", cycle_state="second_pullback",
            prior_opportunity_taken=True, broke_previous_extreme=False
        )
        allowed = qualify_entry_candidate(
            rule, regime_15m="bullish", regime_1h="bullish",
            news_sentiment="bullish", cycle_state="second_pullback",
            prior_opportunity_taken=True, broke_previous_extreme=True
        )
        self.assertFalse(blocked["qualified"])
        self.assertTrue(allowed["qualified"])

    def test_rule_2_first_pullback_is_allowed(self):
        result = qualify_entry_candidate(
            detect_rule("up", "up", "negative"),
            regime_15m="bullish", regime_1h="bullish",
            news_sentiment="bullish", cycle_state="first_pullback",
            prior_opportunity_taken=False
        )
        self.assertTrue(result["qualified"])

    def test_rule_7_first_rebound_is_allowed(self):
        result = qualify_entry_candidate(
            detect_rule("down", "up", "negative"),
            regime_15m="bearish", regime_1h="bearish",
            news_sentiment="bearish", cycle_state="first_rebound",
            prior_opportunity_taken=False
        )
        self.assertTrue(result["qualified"])

    def test_rule_7_second_rebound_blocked_until_previous_low_breaks(self):
        rule = detect_rule("down", "up", "negative")
        blocked = qualify_entry_candidate(
            rule, regime_15m="bearish", regime_1h="bearish",
            news_sentiment="bearish", cycle_state="second_rebound",
            prior_opportunity_taken=True, broke_previous_extreme=False
        )
        allowed = qualify_entry_candidate(
            rule, regime_15m="bearish", regime_1h="bearish",
            news_sentiment="bearish", cycle_state="second_rebound",
            prior_opportunity_taken=True, broke_previous_extreme=True
        )
        self.assertFalse(blocked["qualified"])
        self.assertTrue(allowed["qualified"])

    def test_rule_8_fresh_low_candidate_is_allowed(self):
        result = qualify_entry_candidate(
            detect_rule("down", "up", "positive"),
            regime_15m="bearish", regime_1h="bearish",
            news_sentiment="bearish", cycle_state="fresh",
            prior_opportunity_taken=False
        )
        self.assertTrue(result["qualified"])

    def test_bullish_news_blocks_short(self):
        result = qualify_entry_candidate(
            detect_rule("down", "up", "positive"),
            regime_15m="bearish", regime_1h="bearish",
            news_sentiment="bullish"
        )
        self.assertFalse(result["qualified"])

    def test_moderate_ratio_does_not_block_candidate(self):
        result = qualify_signal(detect_rule("up", "up", "negative"), 1.05)
        self.assertTrue(result["qualified"])


if __name__ == "__main__":
    unittest.main()
