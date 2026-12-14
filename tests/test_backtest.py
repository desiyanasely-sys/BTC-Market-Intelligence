import unittest

from backtest import risk_sized_equity


class RiskSizedBacktestTests(unittest.TestCase):
    def test_stop_loss_risks_approximately_one_percent_equity(self):
        trades = [{"status": "CLOSED", "net_margin_return_pct": -50.0,
                   "exit_time_utc": "2026-01-01", "side": "LONG"}]
        result = risk_sized_equity(trades, risk_pct=1.0, sl_margin_pct=50.0)
        self.assertAlmostEqual(result["equity_end"], 99.0)
        self.assertAlmostEqual(result["margin_pct_of_equity_at_risk_budget"], 2.0)
        self.assertAlmostEqual(result["max_drawdown_pct"], 1.0)

    def test_take_profit_compounds_two_percent_equity(self):
        trades = [{"status": "CLOSED", "net_margin_return_pct": 100.0,
                   "exit_time_utc": "2026-01-01", "side": "SHORT"}]
        result = risk_sized_equity(trades, risk_pct=1.0, sl_margin_pct=50.0)
        self.assertAlmostEqual(result["equity_end"], 102.0)

    def test_unresolved_positions_are_not_realized(self):
        trades = [{"status": "OPEN_UNRESOLVED", "net_margin_return_pct": 100.0,
                   "exit_time_utc": "", "side": "LONG"}]
        result = risk_sized_equity(trades)
        self.assertAlmostEqual(result["equity_end"], 100.0)
        self.assertEqual(result["equity_curve"], [])

    def test_invalid_risk_rejected(self):
        with self.assertRaises(ValueError):
            risk_sized_equity([], risk_pct=0)


if __name__ == "__main__":
    unittest.main()
