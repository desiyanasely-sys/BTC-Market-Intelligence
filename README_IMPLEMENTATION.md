# BTC Trading Intelligence — implementation update

All changes in this update are isolated to `mvp/btc-trading-intelligence-v1`. The `main` branch and the existing Telegram bot message format/rules are not changed.

## Market Regime and Telegram signal confirmation
- The Market Regime page reads completed Binance Futures 15M and 1H candles.
- 15M uses EMA20/EMA50, RSI14 and volume versus the prior 20-candle average.
- 1H uses EMA20/EMA50/EMA200, RSI14 and volume versus the prior 20-candle average.
- Regime labels distinguish strong bullish, mild bullish, strong bearish, mild bearish and sideways.
- The latest Telegram LONG/SHORT notification is evaluated against current 24-hour price direction, 24-hour open-interest change and funding-rate sign.
- Only Rule 1/2 supports LONG and Rule 7/8 supports SHORT for this confirmation flow. Other combinations do not produce a confirmed entry direction.
- A Telegram signal is marked confirmed only when its direction matches the 24-hour rule and both 15M and 1H regimes agree.
- Missing market inputs fail closed: the signal is not marked confirmed.
- Confirmation is informational only. Automatic trade execution is disabled.

## Manual paper trading
- LONG and SHORT buttons remain discretionary and are not blocked by the active 8 Rule, news sentiment, or unavailable Market Regime data.
- User-selectable leverage: 5x, 10x, 15x, and 20x.
- Margin is a free positive numeric input, including fractional amounts; no $1,000 or $10 minimum is imposed.
- The only sizing limit is current Free Margin: equity minus margin reserved by open paper positions.
- Position notional is margin multiplied by selected leverage.
- Existing paper-trade exit behavior remains unchanged: stop loss at 50% of margin and take profit at 100% of margin.
- Market Regime is guidance, not an execution lock.

## Telegram image archive access
- The existing Bot Monitor notification record layout and Telegram message formatting are preserved.
- A small image/archive icon is added to records whose workflow log confirms a photo alert was sent.
- The image icon is enabled only when the matching, unexpired `telegram-alert-images` artifact exists for that workflow run; otherwise it is shown disabled.
- When available, the icon opens the matching GitHub Actions run. The artifact is a downloadable archive, not an inline image preview, and remains associated with its originating run.

## Backtest removal
- Historical backtest code, its unit test, and workflow references are removed from this MVP branch.
- Paper trading, signal confirmation and trade journaling remain.

## Validation
- Run `python -m unittest discover -s tests -v`.
- GitHub Actions also checks inline dashboard JavaScript syntax.

## Explicitly out of scope
- No exchange order execution or auto-trading.
- No changes to the production `main` branch.
- No changes to Telegram alert text or alert trigger rules.
