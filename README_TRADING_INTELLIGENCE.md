# BTC Trading Intelligence — MVP v1

Private research dashboard and signal-journal foundation for BTCUSDT.

## Current scope
- Deterministic classifier for the agreed eight Price/OI/Funding combinations.
- Top Trader **position** ratio bands, kept distinct from account-count ratios.
- Separate raw signal detection and ratio-based qualification/crowding warning.
- SQLite journal schema that records the complete supplied snapshot.
- No exchange order execution and no real-money trading in this MVP.

## Rule map
| Rule | Price | OI | Funding | Interpretation |
|---|---|---|---|---|
| 1 | Up | Up | Positive | Cari LONG |
| 2 | Up | Up | Negative | Cari LONG |
| 3 | Up | Down | Positive | Hindari mengejar LONG |
| 4 | Up | Down | Negative | Tunggu konfirmasi |
| 5 | Down | Down | Negative | Hindari mengejar SHORT |
| 6 | Down | Down | Positive | Cari SHORT setelah konfirmasi |
| 7 | Down | Up | Negative | Evaluasi SHORT |
| 8 | Down | Up | Positive | Evaluasi SHORT |

## Top Trader position ratio bands
- > 1.20: LONG dominan kuat
- 1.01–1.20: LONG dominan
- 1.00: Seimbang
- 0.80–0.99: SHORT dominan
- < 0.80: SHORT dominan kuat

Values are rounded to two decimals before band classification. The small gaps between rounded bands are reported as `between_thresholds`, not silently assigned.

**Important data distinction:** the existing monitor fetches an OKX long/short *account* ratio. That is not the Top Trader long/short *position* ratio required by this strategy. Do not substitute it. The position-ratio data provider and cross-exchange OI weighting still need to be selected and validated before live signal generation.

## Run the rule tests
Python 3.10+:

```bash
python -m unittest discover -s tests -v
```

## Journal behavior
`strategy.engine.make_signal_event(snapshot)` creates a record from an explicitly timestamped snapshot. `append_journal(record)` stores it in SQLite. Raw Rule matches remain recorded even when the ratio filter flags crowded positioning. Duplicate event IDs are ignored.

## Existing monitor
The pre-existing `main.py` and `.github/workflows/monitor.yml` are intentionally unchanged in this MVP branch. Existing Telegram alert behavior is separate from the new signal journal. Do not enable or expand Telegram notifications as part of this work.

## Not yet implemented
- Live aggregated multi-exchange market-data ingestion.
- Verified Top Trader position-ratio feed.
- Web dashboard wiring and authentication.
- Historical backtest and outcome tracking (TP/SL).
- Automated order execution (out of scope until validated).
