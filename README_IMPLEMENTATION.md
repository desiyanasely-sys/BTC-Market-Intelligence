# BTC Trading Intelligence — implementation update

This update is isolated to `mvp/btc-trading-intelligence-v1`. It does not modify `main`.

## Market Regime 15M / 1H
- Uses closed OHLCV candles only.
- Each timeframe reports EMA20, EMA50, RSI14, and current volume relative to the previous 20-candle average.
- Bullish: close > EMA20 > EMA50 and RSI >= 50.
- Bearish: close < EMA20 < EMA50 and RSI <= 50.
- Otherwise: mixed.
- 1H is the higher-timeframe filter; 15M is tactical context. This output is confirmation only and must not replace the agreed 24-hour Price/OI/Funding eight-rule classifier.

## Dynamic paper position sizing
- Paper entry risk defaults to 1% of equity and can be adjusted from 0.1% to 5%.
- The existing paper stop remains at 50% of margin; the calculator derives the corresponding stop distance from the selected leverage cap.
- If 15M and 1H both align with the candidate direction, leverage is capped at 5x. If 1H aligns but 15M is mixed, leverage is reduced to 2x. If 1H or a clear 15M regime opposes the direction, the paper entry is blocked.
- Margin is capped at 10% of current equity. The user can reduce the recommended margin, but cannot exceed the calculated risk limit.
- This is paper sizing only, not exchange leverage configuration or order execution.

## Eight Rules, news, and cycle guards
- The core classifier remains 24-hour Price/OI/Funding only.
- Dashboard paper-entry candidates must match Rule 1/2 for LONG or Rule 7/8 for SHORT.
- LONG candidates are held when latest classified BTC news is bearish or neutral; SHORT candidates are held when news is bullish.
- The strategy module exposes a cycle guard for second pullback/rebound attempts: after an opportunity has already been taken, a second attempt is blocked until the previous extreme is broken.
- Cycle state is an explicit input to the strategy guard; automatic swing-high/low cycle tracking is not yet wired into the live dashboard.

## Telegram image archive
`strategy/telegram_archive.py` saves a generated image to a timestamped PNG path. The existing Telegram photo sender now writes a timestamped PNG before sending. The monitor workflow uploads those PNGs as a GitHub Actions artifact with 90-day retention. The archive is created only when a Telegram photo alert is actually sent.

## Validation
Run: `python -m unittest discover -s tests -v`

## Historical backtest
- The existing 350-day baseline backtest can now run on the isolated MVP branch.
- It tests Rule 1 LONG and Rule 8 SHORT using completed 24-hour data; OKX provides price/OI history and Binance Vision provides funding history.
- The latest successful run aligned 336 daily bars (2025-12-29 through 2026-11-30 UTC), 14 days short of the requested 350 days. Price and OI are OKX; funding is Binance Vision.\n- Baseline combined Rule 1/8 result: 9 closed trades, 2 wins, 7 losses, 22.22% win rate, profit factor 0.575. One position remained unresolved at data end.\n- A separate compounded risk-sized curve uses 1% equity risk per trade with the existing 50%-of-margin stop: starting equity 100 ended at 96.9686 (−3.03%), maximum drawdown 4.02%. This is a simplified reference calculation, not a live-account forecast.\n- It reports actual common data coverage and refuses to present a full-period result if coverage is below the configured minimum.
- This baseline does not yet apply the 15M/1H regime, latest-news filter, or automatic cycle tracking to historical trades.

## Not included
No live order execution, no automatic swing-cycle detection, no volatility-derived ATR stop, and no changes to production branch or existing bot alert rules.
