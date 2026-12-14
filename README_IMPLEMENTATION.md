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
- Calculates cash risk from equity and selected risk percentage.
- Derives notional from stop distance.
- Caps notional using maximum margin allocation multiplied by leverage cap.
- Returns margin required and effective loss at stop. This is a sizing calculator only, not order execution.

## Eight Rules
The existing `strategy/engine.py` classifier and journal remain unchanged in this patch. Rule detection remains separate from ratio crowding qualification.

## Telegram image archive
`strategy/telegram_archive.py` saves a generated image to a timestamped PNG path. The existing Telegram photo sender now writes a timestamped PNG before sending. The monitor workflow uploads those PNGs as a GitHub Actions artifact with 90-day retention. The archive is created only when a Telegram photo alert is actually sent.

## Validation
Run: `python -m unittest discover -s tests -v`

## Not included
No live order execution, no leverage auto-selection based on live market volatility, no unverified exchange aggregation, and no changes to production branch or existing bot alert rules.
