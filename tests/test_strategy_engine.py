import unittest

from strategy.engine import (classify_ratio, detect_rule, qualify_signal,\n                              qualify_telegram_signal, append_rejected_signal)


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

    def test_reject_only_when_both_confirmation_layers_strongly_oppose(self):
        rule = detect_rule("down", "up", "negative")
        result = qualify_telegram_signal("LONG", rule, regime_15m="bearish", regime_1h="bearish")
        self.assertEqual(result["status"], "REJECTED")
        self.assertTrue(result["rejected"])

    def test_one_opposing_confirmation_is_warning_not_rejection(self):
        rule = detect_rule("down", "up", "negative")
        result = qualify_telegram_signal("LONG", rule, regime_15m="bearish", regime_1h="mixed")
        self.assertEqual(result["status"], "CONFIRMED")
        self.assertFalse(result["rejected"])

    def test_mixed_regime_does_not_block_telegram_trigger(self):
        rule = detect_rule("up", "up", "negative")
        result = qualify_telegram_signal("LONG", rule, regime_15m="bullish", regime_1h="mixed")
        self.assertTrue(result["qualified"])

    def test_rejected_signal_journal_is_separate_and_deduplicated(self):
        import tempfile, sqlite3
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            record = {"timestamp":"2026-12-14T02:00:00Z","side":"LONG","status":"REJECTED",
                      "rejected":True,"reason":"Both layers oppose","event_id":"reject-1"}
            path = Path(folder) / "rejected.sqlite3"
            append_rejected_signal(record, path)
            append_rejected_signal(record, path)
            with sqlite3.connect(path) as db:
                count = db.execute("SELECT COUNT(*) FROM rejected_signal_journal").fetchone()[0]
            self.assertEqual(count, 1)

    def test_rejected_journal_refuses_confirmed_signal(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError):
                append_rejected_signal({"timestamp":"2026-12-14T02:00:00Z","side":"LONG",
                    "status":"CONFIRMED","reason":"Not rejected"}, Path(folder) / "rejected.sqlite3")



if __name__ == "__main__":
    unittest.main()
