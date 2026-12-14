import unittest

from strategy.risk import calculate_position_size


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

    def test_invalid_inputs_rejected(self):
        with self.assertRaises(ValueError):
            calculate_position_size(1000, 1, 0, 5)


if __name__ == "__main__":
    unittest.main()
