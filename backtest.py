import csv
import json
import math
import time
from datetime import datetime, timezone
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE = "https://www.okx.com/api/v5/market/history-candles"
INST = "BTC-USDT"
BAR = "15m"
DAYS = 90
HORIZON = 16  # 16 x 15m = 4 hours
FEE_PER_SIDE = 0.0005  # 0.05% assumed taker fee per side


def get_json(url):
    req = Request(url, headers={"User-Agent": "BTC-Market-Intelligence-Backtest/1.0"})
    with urlopen(req, timeout=30) as response:
        data = json.loads(response.read().decode("utf-8"))
    if data.get("code") != "0":
        raise RuntimeError(f"OKX API error {data.get('code')}: {data.get('msg')}")
    return data.get("data", [])


def fetch_history():
    cutoff = int((time.time() - DAYS * 86400) * 1000)
    rows_by_ts = {}
    before = None
    for _ in range(40):
        params = {"instId": INST, "bar": BAR, "limit": "300"}
        if before is not None:
            params["after"] = str(before)
        batch = get_json(BASE + "?" + urlencode(params))
        if not batch:
            break
        oldest = min(int(row[0]) for row in batch)
        for row in batch:
            if len(row) >= 9 and row[8] == "1":
                ts = int(row[0])
                if ts >= cutoff:
                    rows_by_ts[ts] = {
                        "ts": ts, "open": float(row[1]), "high": float(row[2]),
                        "low": float(row[3]), "close": float(row[4]),
                        "volume": float(row[5]),
                    }
        if oldest <= cutoff or oldest >= (before or 2**63 - 1):
            break
        before = oldest
        time.sleep(0.12)
    candles = [rows_by_ts[k] for k in sorted(rows_by_ts)]
    if len(candles) < 500:
        raise RuntimeError(f"Insufficient confirmed candles: {len(candles)}")
    return candles


def ema_series(values, period):
    out = [None] * len(values)
    if len(values) < period:
        return out
    current = sum(values[:period]) / period
    out[period - 1] = current
    alpha = 2 / (period + 1)
    for i in range(period, len(values)):
        current = values[i] * alpha + current * (1 - alpha)
        out[i] = current
    return out


def rsi_series(values, period=14):
    out = [None] * len(values)
    if len(values) <= period:
        return out
    gains = [max(values[i] - values[i-1], 0) for i in range(1, len(values))]
    losses = [max(values[i-1] - values[i], 0) for i in range(1, len(values))]
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    def value(g, l):
        if l == 0:
            return 100.0 if g > 0 else 50.0
        rs = g / l
        return 100 - 100 / (1 + rs)
    out[period] = value(avg_gain, avg_loss)
    for i in range(period + 1, len(values)):
        avg_gain = (avg_gain * (period - 1) + gains[i-1]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i-1]) / period
        out[i] = value(avg_gain, avg_loss)
    return out


def main():
    candles = fetch_history()
    closes = [c["close"] for c in candles]
    volumes = [c["volume"] for c in candles]
    e20, e50 = ema_series(closes, 20), ema_series(closes, 50)
    rsi = rsi_series(closes)
    trades = []
    for i in range(60, len(candles) - HORIZON):
        if e20[i] is None or e50[i] is None or rsi[i] is None:
            continue
        avg_vol = sum(volumes[i-20:i]) / 20
        vol_ratio = volumes[i] / avg_vol if avg_vol else 0
        long_score = 15 if e20[i] > e50[i] and closes[i] > e50[i] else 0
        short_score = 15 if e20[i] < e50[i] and closes[i] < e50[i] else 0
        if 50 <= rsi[i] <= 68:
            long_score += 15
        elif 45 <= rsi[i] < 50:
            long_score += 5
        if 32 <= rsi[i] <= 50:
            short_score += 15
        elif 50 < rsi[i] <= 55:
            short_score += 5
        if vol_ratio >= 1.2:
            if candles[i]["close"] > candles[i]["open"]:
                long_score += 15
            elif candles[i]["close"] < candles[i]["open"]:
                short_score += 15
        direction = 0
        gap = long_score - short_score
        if long_score >= 35 and gap >= 10:
            direction = 1
        elif short_score >= 35 and gap <= -10:
            direction = -1
        if not direction:
            continue
        entry = closes[i]
        exit_price = closes[i + HORIZON]
        gross = direction * (exit_price / entry - 1)
        net = gross - 2 * FEE_PER_SIDE
        trades.append({
            "time_utc": datetime.fromtimestamp(candles[i]["ts"]/1000, timezone.utc).isoformat(),
            "side": "LONG" if direction == 1 else "SHORT",
            "entry": entry, "exit_4h": exit_price,
            "gross_return_pct": gross * 100, "net_return_pct": net * 100,
            "long_score": long_score, "short_score": short_score,
            "rsi": rsi[i], "volume_ratio": vol_ratio,
        })

    wins = sum(1 for t in trades if t["net_return_pct"] > 0)
    net_returns = [t["net_return_pct"] / 100 for t in trades]
    equity = peak = 1.0
    max_dd = 0.0
    for ret in net_returns:
        equity *= 1 + ret
        peak = max(peak, equity)
        max_dd = min(max_dd, equity / peak - 1)
    summary = {
        "instrument": INST, "timeframe": BAR, "history_days_requested": DAYS,
        "candles_used": len(candles), "holding_horizon_hours": 4,
        "signal_threshold": 35, "minimum_score_gap": 10,
        "assumed_fee_per_side_pct": FEE_PER_SIDE * 100,
        "trades": len(trades), "wins": wins,
        "win_rate_pct": (wins / len(trades) * 100) if trades else None,
        "average_net_return_pct": (sum(t["net_return_pct"] for t in trades) / len(trades)) if trades else None,
        "cumulative_compounded_return_pct": (equity - 1) * 100,
        "max_drawdown_pct": max_dd * 100,
        "note": "OHLCV-only diagnostic backtest. Open Interest and Funding Rate are excluded because equivalent historical series are not yet integrated. Signals are evaluated at candle close; exit is close 4 hours later. No slippage or funding payments included."
    }
    with open("backtest_trades.csv", "w", newline="", encoding="utf-8") as f:
        fields = list(trades[0].keys()) if trades else ["time_utc","side","entry","exit_4h","gross_return_pct","net_return_pct","long_score","short_score","rsi","volume_ratio"]
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(trades)
    with open("backtest_summary.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
