# BTC Binance Relay
Minimal Render Web Service that forwards a strict allowlist of public Binance USDⓈ-M Futures market-data endpoints. It does not place orders and requires no Binance API key.

## Render
- Runtime: Node
- Root Directory: `binance-relay`
- Build Command: leave blank
- Start Command: `npm start`
- Instance: Free for connectivity testing only

Set environment variable `RELAY_TOKEN` to a long random secret. Do not commit the token. The same value will later be configured as a Cloudflare Worker secret.

## Routes
- `GET /health` (public)
- `GET /binance/fapi/v1/ticker/24hr?symbol=BTCUSDT`
- `GET /binance/fapi/v1/premiumIndex?symbol=BTCUSDT`
- `GET /binance/futures/data/openInterestHist?symbol=BTCUSDT&period=1h&limit=25`
- `GET /binance/fapi/v1/klines?symbol=BTCUSDT&interval=15m&limit=260`
- `GET /binance/fapi/v1/klines?symbol=BTCUSDT&interval=1h&limit=260`

All market routes require `Authorization: Bearer <RELAY_TOKEN>`. Unknown paths, query parameters, symbols, and intervals are rejected. Upstream is always `https://fapi.binance.com`; no IP rotation or alternate exchange fallback is used.

Render Free services can sleep and cold-start. Test Binance egress from Render before connecting the paper-trading Worker.
