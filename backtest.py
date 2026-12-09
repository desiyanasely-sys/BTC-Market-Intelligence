import csv
import json
import time
from datetime import datetime, timezone
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE = "https://www.okx.com/api/v5/market/history-candles"
INST = "BTC-USDT"
BAR = "15m"
DAYS = 365
HOLD_BARS = 16             # 4 hours on 15-minute candles
COOLDOWN_BARS = 2          # 30 minutes after a position closes
FEE_PER_SIDE = 0.0005      # assumed 0.05% per side
SLIPPAGE_PER_SIDE = 0.0002 # assumed 0.02% per side
THRESHOLDS = (40, 45)
GAPS = (15, 20, 25)
BASELINE = (35, 10)


def get_json(url):
    req = Request(url, headers={"User-Agent": "BTC-Market-Intelligence-Backtest/2.0"})
    with urlopen(req, timeout=30) as response:
        data = json.loads(response.read().decode("utf-8"))
    if data.get("code") != "0":
        raise RuntimeError(f"OKX API error {data.get('code')}: {data.get('msg')}")
    return data.get("data", [])


def fetch_history():
    cutoff = int((time.time() - DAYS * 86400) * 1000)
    rows_by_ts = {}
    before = None
    for _ in range(140):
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
    if len(candles) < 30000:
        raise RuntimeError(f"Insufficient one-year history: only {len(candles)} confirmed candles")
    covered_days = (candles[-1]["ts"] - candles[0]["ts"]) / 86400000
    if covered_days < 350:
        raise RuntimeError(f"History coverage is only {covered_days:.1f} days; expected at least 350 days")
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

    def value(gain, loss):
        if loss == 0:
            return 100.0 if gain > 0 else 50.0
        rs = gain / loss
        return 100 - 100 / (1 + rs)

    out[period] = value(avg_gain, avg_loss)
    for i in range(period + 1, len(values)):
        avg_gain = (avg_gain * (period - 1) + gains[i-1]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i-1]) / period
        out[i] = value(avg_gain, avg_loss)
    return out


def build_scores(candles):
    closes = [c["close"] for c in candles]
    volumes = [c["volume"] for c in candles]
    e20, e50 = ema_series(closes, 20), ema_series(closes, 50)
    rsi = rsi_series(closes)
    scores = []
    for i in range(len(candles)):
        if i < 60 or e20[i] is None or e50[i] is None or rsi[i] is None:
            scores.append(None)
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
        scores.append({
            "long": long_score, "short": short_score,
            "rsi": rsi[i], "volume_ratio": vol_ratio,
        })
    return scores


def simulate(candles, scores, threshold, min_gap, start_index=60, end_index=None):
    trades = []
    next_eligible = start_index
    cost_per_side = FEE_PER_SIDE + SLIPPAGE_PER_SIDE
    if end_index is None:
        end_index = len(candles)
    last_signal_index = min(end_index - HOLD_BARS - 1, len(candles) - HOLD_BARS - 1)
    for i in range(start_index, last_signal_index):
        if i < next_eligible or scores[i] is None:
            continue
        item = scores[i]
        gap = item["long"] - item["short"]
        direction = 0
        if item["long"] >= threshold and gap >= min_gap:
            direction = 1
        elif item["short"] >= threshold and gap <= -min_gap:
            direction = -1
        if not direction:
            continue

        entry_index = i + 1
        exit_index = entry_index + HOLD_BARS
        if exit_index >= end_index:
            break
        entry = candles[entry_index]["open"]
        exit_price = candles[exit_index]["close"]
        gross = direction * (exit_price / entry - 1)
        net = gross - 2 * cost_per_side
        trades.append({
            "signal_time_utc": datetime.fromtimestamp(candles[i]["ts"]/1000, timezone.utc).isoformat(),
            "entry_time_utc": datetime.fromtimestamp(candles[entry_index]["ts"]/1000, timezone.utc).isoformat(),
            "side": "LONG" if direction == 1 else "SHORT",
            "entry": entry, "exit_4h": exit_price,
            "gross_return_pct": gross * 100, "net_return_pct": net * 100,
            "long_score": item["long"], "short_score": item["short"],
            "rsi": item["rsi"], "volume_ratio": item["volume_ratio"],
        })
        next_eligible = exit_index + COOLDOWN_BARS + 1
    return trades

def summarize(trades, threshold, min_gap):
    equity = peak = 1.0
    max_drawdown = 0.0
    for trade in trades:
        equity *= 1 + trade["net_return_pct"] / 100
        peak = max(peak, equity)
        max_drawdown = min(max_drawdown, equity / peak - 1)
    longs = [t for t in trades if t["side"] == "LONG"]
    shorts = [t for t in trades if t["side"] == "SHORT"]

    def side_stats(items):
        return {
            "trades": len(items),
            "wins": sum(t["net_return_pct"] > 0 for t in items),
            "win_rate_pct": round(sum(t["net_return_pct"] > 0 for t in items) / len(items) * 100, 2) if items else None,
            "average_net_return_pct": round(sum(t["net_return_pct"] for t in items) / len(items), 4) if items else None,
        }

    return {
        "threshold": threshold, "minimum_score_gap": min_gap,
        "trades": len(trades),
        "wins": sum(t["net_return_pct"] > 0 for t in trades),
        "win_rate_pct": round(sum(t["net_return_pct"] > 0 for t in trades) / len(trades) * 100, 2) if trades else None,
        "average_net_return_pct": round(sum(t["net_return_pct"] for t in trades) / len(trades), 4) if trades else None,
        "compounded_return_pct": round((equity - 1) * 100, 2),
        "max_drawdown_pct": round(max_drawdown * 100, 2),
        "long": side_stats(longs), "short": side_stats(shorts),
    }


def main():
    candles = fetch_history()
    scores = build_scores(candles)
    split_index = int(len(candles) * 2 / 3)
    # Chronological split: approximately 8 months training, then 4 months untouched holdout.
    train_start = 60
    train_end = split_index
    holdout_start = split_index
    holdout_end = len(candles)

    train_results = []
    for threshold in THRESHOLDS:
        for gap in GAPS:
            trades = simulate(candles, scores, threshold, gap,
                              start_index=train_start, end_index=train_end)
            train_results.append(summarize(trades, threshold, gap))
    train_results.sort(
        key=lambda x: (x["compounded_return_pct"], x["win_rate_pct"] or 0),
        reverse=True,
    )
    selected = train_results[0]
    baseline_train = simulate(candles, scores, BASELINE[0], BASELINE[1],
                              start_index=train_start, end_index=train_end)
    baseline_holdout = simulate(candles, scores, BASELINE[0], BASELINE[1],
                                start_index=holdout_start, end_index=holdout_end)
    baseline_comparison = {
        "threshold": BASELINE[0], "minimum_score_gap": BASELINE[1],
        "training": summarize(baseline_train, BASELINE[0], BASELINE[1]),
        "holdout": summarize(baseline_holdout, BASELINE[0], BASELINE[1]),
    }
    holdout_trades = simulate(
        candles, scores, selected["threshold"], selected["minimum_score_gap"],
        start_index=holdout_start, end_index=holdout_end,
    )
    holdout_summary = summarize(
        holdout_trades, selected["threshold"], selected["minimum_score_gap"]
    )

    all_trade_rows = []
    for segment, items in (("training", simulate(
            candles, scores, selected["threshold"], selected["minimum_score_gap"],
            start_index=train_start, end_index=train_end)),
            ("holdout", holdout_trades)):
        for trade in items:
            all_trade_rows.append({"segment": segment, **trade})

    summary = {
        "instrument": INST, "timeframe": BAR,
        "candles_used": len(candles), "history_days_requested": DAYS,
        "split": {
            "training_candles": train_end - train_start,
            "holdout_candles": holdout_end - holdout_start,
            "training_fraction": "approximately first two-thirds of the one-year period",
            "holdout_fraction": "approximately final one-third of the one-year period",
            "selection_rule": "Choose the best training configuration by compounded return; evaluate it once on later holdout data."
        },
        "holding_horizon_hours": 4,
        "cooldown_minutes_after_exit": 30,
        "entry_rule": "Next candle open after signal candle closes",
        "exit_rule": "Close after 16 complete 15-minute candles",
        "assumed_fee_per_side_pct": FEE_PER_SIDE * 100,
        "assumed_slippage_per_side_pct": SLIPPAGE_PER_SIDE * 100,
        "overlapping_positions": False,
        "configurations_tested_on_training": len(train_results),
        "test_focus": "Extreme-only entries: score >= 40 or 45 out of 45, with score gap >= 15, 20 or 25.",
        "training_results_ranked": train_results,
        "selected_configuration": {
            "threshold": selected["threshold"],
            "minimum_score_gap": selected["minimum_score_gap"],
            "training_metrics": selected,
        },
        "holdout_metrics": holdout_summary,
        "baseline_comparison_35_10": baseline_comparison,
        "limitations": [
            "OHLCV-only test; historical Open Interest and Funding Rate are not included.",
            "Fees and slippage are assumptions and may differ from actual execution.",
            "Funding payments, liquidation, spread variation and intrabar stop/target behavior are not modeled.",
            "Only one holdout period is tested; repeat with rolling walk-forward windows before any live deployment."
        ],
    }
    with open("backtest_summary.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    with open("backtest_trades.csv", "w", newline="", encoding="utf-8") as f:
        fields = ["segment", "signal_time_utc", "entry_time_utc", "side", "entry",
                  "exit_4h", "gross_return_pct", "net_return_pct", "long_score",
                  "short_score", "rsi", "volume_ratio"]
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(all_trade_rows)
    print(json.dumps({
        "candles_used": len(candles),
        "selected_training_configuration": summary["selected_configuration"],
        "holdout_metrics": holdout_summary,
    }, indent=2))

if __name__ == "__main__":
    main()
