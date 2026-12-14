import unittest

from strategy.risk import calculate_position_size, select_leverage_cap, calculate_manual_position


class PositionSizingTests(unittest.TestCase):
    def test_size_derived_from_cash_risk(self):
        result = calculate_position_size(10000, 1, 2, 5)
        self.assertAlmostEqual(result["risk_amount"], 100)
        self.assertAlmostEqual(result["notional"], 5000)
        self.assertAlmostEqual(result["margin_required"], 1000)
        self.assertAlmostEqual(result["effective_loss_at_stop"], 100)

    def test_margin_cap_limits_notional(self):
        result = calculate_position_size(1000, 10, 0.5, 10, margin_cap_pct=20)
        self.assertTrue(result["capped_by_margin_or_leverage"])
        self.assertAlmostEqual(result["notional"], 2000)
        self.assertAlmostEqual(result["margin_required"], 200)

    def test_regime_aligned_uses_full_cap(self):
        result = select_leverage_cap("bullish", "bullish", "LONG")
        self.assertTrue(result["allowed"])
        self.assertEqual(result["leverage_cap"], 20.0)

    def test_mixed_regime_reduces_cap(self):
        result = select_leverage_cap("mixed", "bullish", "LONG")
        self.assertTrue(result["allowed"])
        self.assertEqual(result["leverage_cap"], 5.0)

    def test_opposing_one_hour_regime_only_recommends_caution(self):
        result = select_leverage_cap("bullish", "bearish", "LONG")
        self.assertTrue(result["allowed"])
        self.assertEqual(result["leverage_cap"], 5.0)

    def test_invalid_inputs_rejected(self):
        with self.assertRaises(ValueError):
            calculate_position_size(1000, 1, 0, 5)

    def test_manual_margin_can_be_any_positive_amount_and_leverage(self):
        result = calculate_manual_position(10000, 1500, 2750, 15)
        self.assertAlmostEqual(result["free_margin_before"], 8500)
        self.assertAlmostEqual(result["notional"], 41250)
        self.assertAlmostEqual(result["free_margin_after"], 5750)

    def test_manual_margin_cannot_exceed_free_margin(self):
        with self.assertRaises(ValueError):
            calculate_manual_position(10000, 9500, 501, 20)

    def test_manual_leverage_choices_are_limited_to_supported_values(self):
        with self.assertRaises(ValueError):
            calculate_manual_position(10000, 0, 100, 8)


if __name__ == "__main__":
    unittest.main()
