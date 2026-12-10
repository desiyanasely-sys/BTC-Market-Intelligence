# BTC Trading Intelligence — MVP v1

Private research dashboard and signal-journal foundation for BTCUSDT.

## Current scope
- Deterministic classifier for the agreed eight Price/OI/Funding combinations.\n- Static dashboard with live Binance USDⓈ-M Futures price, current OI, funding, 24-hour price change, historical price/OI chart, and 24-hour technical confirmation overlay.\n- Top Trader position-ratio snapshot pipeline, refreshed hourly by a GitHub Actions workflow after `BINANCE_API_KEY` is configured.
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
- Dashboard authentication and protected/private access.
- Historical backtest and outcome tracking (TP/SL).
- Automated order execution (out of scope until validated).


## Data-feed status and setup

### Available without credentials
- Binance USDⓈ-M Futures public endpoints: BTCUSDT 24-hour ticker, premium index/funding, current open interest, klines, and historical open-interest statistics.
- The dashboard labels these as Binance-only; it does not call them cross-exchange aggregate values.
- The 24-hour technical overlay uses completed 1-hour candles from the last 24 hours for reference high/low, candle direction, and volume comparison. It is a confirmation layer only and does not change the eight-rule classifier.

### Top Trader position ratio (requires a read-only API key)
The Binance USDⓈ-M Futures Top Trader Long/Short Position Ratio endpoint requires the `X-MBX-APIKEY` header. The repository workflow fetches the snapshot server-side; the key is never placed in browser JavaScript.

To enable it:
1. Create a Binance API key with read-only market-data access only. Do not enable withdrawals or trading permissions.
2. In GitHub, open **Settings → Secrets and variables → Actions → New repository secret**.
3. Set the name to `BINANCE_API_KEY` and paste the API key value.
4. Run **Actions → Refresh BTC Top Trader Position Ratio → Run workflow**, or wait for the hourly schedule.
5. The workflow commits the refreshed JSON snapshot to the MVP branch; that push triggers the Pages deployment.

The Pages build can succeed while this secret is absent; in that case the dashboard deliberately shows the ratio as unavailable. Never paste the key into chat, source files, or the website.

### Remaining integration work
- Aggregate OI across exchanges with aligned timestamps and consistent USD notional conversion.
- Validate all eight rule definitions against the final agreed funding interpretation and run the full historical backtest with fees, slippage, TP/SL, and no arbitrary holding-time cap.
