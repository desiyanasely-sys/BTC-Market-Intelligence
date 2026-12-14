import unittest

from strategy.market_regime import analyze_timeframe, combine_regimes


def candles(closes, volumes=None):
    volumes = volumes or [100.0] * len(closes)
    return [{"close": c, "volume": v} for c, v in zip(closes, volumes)]


class MarketRegimeTests(unittest.TestCase):
    def test_uptrend(self):
        data = analyze_timeframe(candles([100 + i for i in range(60)]))
        self.assertEqual(data["regime"], "bullish")
        self.assertTrue(data["closed_candles_only"])

    def test_downtrend(self):
        data = analyze_timeframe(candles([200 - i for i in range(60)]))
        self.assertEqual(data["regime"], "bearish")

    def test_insufficient_candles_rejected(self):
        with self.assertRaises(ValueError):
            analyze_timeframe(candles([100 + i for i in range(50)]))

    def test_1h_trend_remains_filter(self):
        up = analyze_timeframe(candles([100 + i for i in range(60)]))
        down = analyze_timeframe(candles([200 - i for i in range(60)]))
        combined = combine_regimes(up, down)
        self.assertEqual(combined["regime"], "mixed")
        self.assertEqual(combined["alignment"], "15m_countertrend")
        self.assertIn("confirmation_only", combined["role"])


if __name__ == "__main__":
    unittest.main()
