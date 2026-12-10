import csv
import io
import json
import time
import zipfile
from datetime import datetime, timezone, timedelta
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

OKX = "https://www.okx.com"
BINANCE_ARCHIVE = "https://data.binance.vision/data/futures/um"
SYMBOL = "BTCUSDT"
OKX_INST = "BTC-USDT-SWAP"
DAYS = 350
BAR_MS = 24 * 60 * 60 * 1000
LEVERAGE = 5.0
TP_MARGIN_PCT = 100.0
SL_MARGIN_PCT = -50.0
FEE_PER_SIDE = 0.0005
SLIPPAGE_PER_SIDE = 0.0002
MIN_COVERAGE_DAYS = 330


def utc(ts):
    return datetime.fromtimestamp(ts / 1000, timezone.utc).isoformat()


def get_json(base, path, params):
    url = base + path + "?" + urlencode(params)
    last_error = None
    for attempt in range(5):
        try:
            req = Request(url, headers={"User-Agent": "BTC-Market-Intelligence-Backtest/3.0"})
            with urlopen(req, timeout=40) as response:
                data = json.loads(response.read().decode("utf-8"))
            if isinstance(data, dict) and "code" in data and data.get("code") != "0":
                raise RuntimeError(f"OKX API error {data.get('code')}: {data.get('msg')}")
            return data
        except (HTTPError, URLError, TimeoutError, RuntimeError, ValueError) as exc:
            last_error = exc
            if attempt == 4:
                break
            time.sleep(min(2 ** attempt, 8))
    raise RuntimeError(f"Request failed: {url}: {last_error}")


def fetch_klines(start_ms, end_ms):
    rows = {}
    cursor_end = None
    for _ in range(20):
        params = {"instId": OKX_INST, "bar": "1Dutc", "limit": 300}
        if cursor_end is not None:
            params["after"] = cursor_end
        batch = get_json(OKX, "/api/v5/market/history-candles", params).get("data", [])
        if not batch:
            break
        for r in batch:
            ts = int(r[0])
            if start_ms <= ts < end_ms and len(r) >= 9 and r[8] == "1":
                rows[ts] = {
                    "ts": ts, "open": float(r[1]), "high": float(r[2]),
                    "low": float(r[3]), "close": float(r[4]), "volume": float(r[5]),
                }
        oldest = min(int(r[0]) for r in batch)
        if oldest <= start_ms:
            break
        if cursor_end is not None and oldest >= cursor_end:
            raise RuntimeError("OKX candle pagination did not move backwards")
        cursor_end = oldest
        time.sleep(0.13)
    return [rows[k] for k in sorted(rows)]

def fetch_oi(start_ms, end_ms):
    rows = {}
    cursor_end = None
    for _ in range(20):
        params = {"instId": OKX_INST, "period": "1D", "limit": 100}
        if cursor_end is not None:
            params["end"] = cursor_end
        batch = get_json(OKX, "/api/v5/rubik/stat/contracts/open-interest-history", params).get("data", [])
        if not batch:
            break
        for r in batch:
            ts = int(r[0])
            if start_ms <= ts < end_ms:
                rows[ts] = {"ts": ts, "oi_contracts": float(r[1])}
        oldest = min(int(r[0]) for r in batch)
        if oldest <= start_ms:
            break
        cursor_end = oldest - 1
        time.sleep(0.13)
    return [rows[k] for k in sorted(rows)]


def fetch_funding(start_ms, end_ms):
    rows = {}
    start_dt = datetime.fromtimestamp(start_ms / 1000, timezone.utc)
    end_dt = datetime.fromtimestamp(end_ms / 1000, timezone.utc)

    def read_archive(kind, date_label):
        filename = f"BTCUSDT-fundingRate-{date_label}.zip"
        if kind == "monthly":
            url = f"{BINANCE_ARCHIVE}/monthly/fundingRate/BTCUSDT/{filename}"
        else:
            url = f"{BINANCE_ARCHIVE}/daily/fundingRate/BTCUSDT/{filename}"
        try:
            req = Request(url, headers={"User-Agent": "BTC-Market-Intelligence-Backtest/3.0"})
            with urlopen(req, timeout=45) as response:
                archive_bytes = response.read()
        except HTTPError as exc:
            if exc.code == 404:
                return
            raise RuntimeError(f"Binance Vision archive download failed ({exc.code}): {url}") from exc
        with zipfile.ZipFile(io.BytesIO(archive_bytes)) as zf:
            csv_names = [name for name in zf.namelist() if name.lower().endswith(".csv")]
            if not csv_names:
                raise RuntimeError(f"No CSV found inside {url}")
            with zf.open(csv_names[0]) as raw:
                reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8"))
                for row in reader:
                    raw_ts = row.get("calc_time") or row.get("fundingTime") or row.get("funding_time")
                    raw_rate = row.get("last_funding_rate") or row.get("fundingRate") or row.get("funding_rate")
                    if not raw_ts or raw_rate is None:
                        continue
                    ts = int(float(raw_ts))
                    if ts > 10**15:
                        ts //= 1000
                    if ts < 10**12:
                        ts *= 1000
                    if start_ms <= ts < end_ms:
                        rows[ts] = {"ts": ts, "rate": float(raw_rate), "source": "Binance Vision"}

    # Monthly archives for complete months intersecting the requested period.
    month = datetime(start_dt.year, start_dt.month, 1, tzinfo=timezone.utc)
    month_end = datetime(end_dt.year, end_dt.month, 1, tzinfo=timezone.utc)
    while month < month_end:
        read_archive("monthly", month.strftime("%Y-%m"))
        if month.month == 12:
            month = month.replace(year=month.year + 1, month=1)
        else:
            month = month.replace(month=month.month + 1)

    # Daily archives for the current, incomplete month.
    day = month_end
    while day < end_dt:
        read_archive("daily", day.strftime("%Y-%m-%d"))
        day += timedelta(days=1)

    return [rows[k] for k in sorted(rows)]

def latest_index(items, ts):
    lo, hi = 0, len(items)
    while lo < hi:
        mid = (lo + hi) // 2
        if items[mid]["ts"] <= ts:
            lo = mid + 1
        else:
            hi = mid
    return lo - 1


def load_data(start_ms, end_ms):
    prices = fetch_klines(start_ms, end_ms)
    oi = fetch_oi(start_ms, end_ms)
    funding = fetch_funding(start_ms, end_ms)
    # Align each completed daily candle with the latest OI observation available
    # at or before that candle's close; do not use future OI observations.
    bars = []
    for p in prices:
        oi_idx = latest_index(oi, p["ts"] + BAR_MS)
        if oi_idx >= 0 and (p["ts"] + BAR_MS - oi[oi_idx]["ts"]) <= 36 * 3600000:
            bars.append({**p, **oi[oi_idx], "oi_ts": oi[oi_idx]["ts"]})
    if not bars:
        raise RuntimeError("No matching OKX 1D candles and OKX 1D OI observations")
    if len(funding) < 900 or funding[0]["ts"] > bars[0]["ts"] + 2 * BAR_MS:
        raise RuntimeError(f"Funding history does not sufficiently cover the OI/price series ({len(funding)} records)")

    # Use only fully closed 1D candles whose complete lifetime is covered by funding data.
    funding_data_end = funding[-1]["ts"]
    bars = [b for b in bars if b["ts"] + BAR_MS <= funding_data_end]
    if not bars:
        raise RuntimeError("No fully closed price/OI candles remain inside the funding-data window")
    data_end = bars[-1]["ts"] + BAR_MS
    funding = [x for x in funding if x["ts"] <= data_end]
    coverage = (data_end - bars[0]["ts"]) / 86400000
    if coverage < MIN_COVERAGE_DAYS:
        raise RuntimeError(f"Common price/OI/funding coverage only {coverage:.1f} days; need {MIN_COVERAGE_DAYS}")
    meta = {
        "price_source": "OKX BTC-USDT-SWAP 1Dutc historical candles",
        "open_interest_source": "OKX BTC-USDT-SWAP 1D historical OI",
        "funding_source": "Binance Vision official USDⓈ-M BTCUSDT monthly fundingRate archives",
        "aligned_1d_bars": len(bars),
        "price_oi_start_utc": utc(bars[0]["ts"]),
        "price_oi_last_candle_open_utc": utc(bars[-1]["ts"]),
        "price_oi_end_utc": utc(data_end),
        "price_oi_coverage_days": round(coverage, 2),
        "requested_history_days": DAYS,
        "coverage_shortfall_days": round(max(0, DAYS - coverage), 2),
        "oi_observations": len(oi),
        "price_candle_observations": len(prices),
        "missing_calendar_days_in_aligned_series": max(0, round(coverage) + 1 - len(bars)),
        "funding_observations": len(funding),
        "binance_vision_funding_observations": sum(x.get("source") == "Binance Vision" for x in funding),
        "funding_start_utc": utc(funding[0]["ts"]),
        "funding_end_utc": utc(funding[-1]["ts"]),
        "funding_coverage_days": round((funding[-1]["ts"] - funding[0]["ts"]) / 86400000, 2),
    }
    return bars, funding, meta


def classify_rule(i, bars, funding):
    """Classify the completed 24H bar into one of the eight Price-OI-Funding rules."""
    if i < 1:
        return None
    cur, prev = bars[i], bars[i - 1]
    price_up = cur["close"] > prev["close"]
    price_down = cur["close"] < prev["close"]
    oi_up = cur["oi_contracts"] > prev["oi_contracts"]
    oi_down = cur["oi_contracts"] < prev["oi_contracts"]
    signal_close_ts = cur["ts"] + BAR_MS
    fidx = latest_index(funding, signal_close_ts)
    if fidx < 0 or signal_close_ts - funding[fidx]["ts"] > 12 * 3600000:
        return None
    funding_rate = funding[fidx]["rate"]
    funding_positive = funding_rate > 0
    funding_negative = funding_rate < 0
    rule = None
    if price_up and oi_up and funding_positive:
        rule = 1
    elif price_up and oi_up and funding_negative:
        rule = 2
    elif price_up and oi_down and funding_positive:
        rule = 3
    elif price_up and oi_down and funding_negative:
        rule = 4
    elif price_down and oi_down and funding_negative:
        rule = 5
    elif price_down and oi_down and funding_positive:
        rule = 6
    elif price_down and oi_up and funding_negative:
        rule = 7
    elif price_down and oi_up and funding_positive:
        rule = 8
    if rule is None:
        return None
    side = "LONG" if rule in (1, 2) else "SHORT" if rule in (6, 7, 8) else "WAIT"
    # Rule 6 explicitly requires a separate technical confirmation. Until the
    # confirmation test is formally specified, record it as pending and do not trade it.
    status = "PENDING_TECHNICAL_CONFIRMATION" if rule == 6 else (
        "ELIGIBLE" if rule in (1, 2, 7, 8) else "NO_ENTRY"
    )
    return {
        "rule": rule, "side": side,
        "direction": 1 if side == "LONG" else -1 if side == "SHORT" else 0,
        "status": status, "funding_rate_at_signal": funding_rate,
        "signal_time_utc": utc(signal_close_ts),
        "price_direction": "UP" if price_up else "DOWN",
        "oi_direction": "UP" if oi_up else "DOWN",
        "funding_sign": "POSITIVE" if funding_positive else "NEGATIVE",
    }


def get_signal(i, bars, funding):
    signal = classify_rule(i, bars, funding)
    if signal is None or signal["status"] != "ELIGIBLE":
        return None
    return signal


def funding_return(direction, funding, entry_ts, exit_ts):
    rate_sum = sum(x["rate"] for x in funding if entry_ts < x["ts"] <= exit_ts)
    return -direction * rate_sum * LEVERAGE * 100.0, rate_sum


def simulate(bars, funding, allowed_sides=None):
    trades = []
    i = 1
    open_position = None
    while i < len(bars) - 1:
        signal = get_signal(i, bars, funding)
        if signal is None or (allowed_sides is not None and signal["side"] not in allowed_sides):
            i += 1
            continue
        entry_i = i + 1
        entry_bar = bars[entry_i]
        entry = entry_bar["open"]
        direction = signal["direction"]
        tp = entry * (1 + direction * 0.20)
        sl = entry * (1 - direction * 0.10)
        exit_i = None
        exit_px = None
        reason = None
        both = False
        for j in range(entry_i, len(bars)):
            b = bars[j]
            stop_hit = b["low"] <= sl if direction == 1 else b["high"] >= sl
            target_hit = b["high"] >= tp if direction == 1 else b["low"] <= tp
            if stop_hit and target_hit:
                exit_i, exit_px, reason, both = j, sl, "STOP_LOSS_BOTH_HIT_CONSERVATIVE", True
                break
            if stop_hit:
                exit_i, exit_px, reason = j, sl, "STOP_LOSS"
                break
            if target_hit:
                exit_i, exit_px, reason = j, tp, "TAKE_PROFIT"
                break
        trade = {
            "signal_time_utc": utc(bars[i]["ts"] + BAR_MS),
            "entry_time_utc": utc(entry_bar["ts"]),
            "side": signal["side"], "entry": entry,
            "take_profit_price": tp, "stop_loss_price": sl,
            "funding_rate_at_signal": signal["funding_rate_at_signal"],
            "leverage": LEVERAGE,
        }
        if exit_i is None:
            last = bars[-1]
            fr, rate_sum = funding_return(direction, funding, entry_bar["ts"], last["ts"] + BAR_MS)
            trade.update({
                "status": "OPEN_UNRESOLVED", "exit_time_utc": "", "exit_price": "",
                "exit_reason": "No TP/SL reached before data end",
                "gross_margin_return_pct": "", "fees_and_slippage_margin_pct": "",
                "funding_return_margin_pct": round(fr, 6), "funding_rate_sum": rate_sum,
                "net_margin_return_pct": "",
                "holding_hours_to_data_end": round((last["ts"] + BAR_MS - entry_bar["ts"]) / 3600000, 2),
                "both_hit_same_bar": False,
            })
            open_position = trade
            trades.append(trade)
            break
        exit_bar = bars[exit_i]
        gross = direction * (exit_px / entry - 1) * LEVERAGE * 100
        costs = 2 * (FEE_PER_SIDE + SLIPPAGE_PER_SIDE) * LEVERAGE * 100
        fr, rate_sum = funding_return(direction, funding, entry_bar["ts"], exit_bar["ts"] + BAR_MS)
        trade.update({
            "status": "CLOSED", "exit_time_utc": utc(exit_bar["ts"] + BAR_MS),
            "exit_price": exit_px, "exit_reason": reason,
            "gross_margin_return_pct": round(gross, 6),
            "fees_and_slippage_margin_pct": round(costs, 6),
            "funding_return_margin_pct": round(fr, 6),
            "funding_rate_sum": rate_sum,
            "net_margin_return_pct": round(gross - costs + fr, 6),
            "holding_hours_to_exit": round((exit_bar["ts"] + BAR_MS - entry_bar["ts"]) / 3600000, 2),
            "both_hit_same_bar": both,
        })
        trades.append(trade)
        i = exit_i + 1
    return trades, open_position


def summarize(trades, coverage):
    closed = [t for t in trades if t["status"] == "CLOSED"]
    def side_stats(items):
        wins = [t for t in items if t["net_margin_return_pct"] > 0]
        losses = [t for t in items if t["net_margin_return_pct"] <= 0]
        gp = sum(t["net_margin_return_pct"] for t in wins)
        gl = abs(sum(t["net_margin_return_pct"] for t in losses))
        return {
            "closed_trades": len(items), "wins": len(wins), "losses": len(losses),
            "win_rate_pct": round(len(wins) / len(items) * 100, 2) if items else None,
            "average_net_margin_return_pct": round(sum(t["net_margin_return_pct"] for t in items) / len(items), 4) if items else None,
            "expectancy_net_margin_pct_per_trade": round(sum(t["net_margin_return_pct"] for t in items) / len(items), 4) if items else None,
            "gross_profit_pct": round(gp, 4), "gross_loss_pct": round(gl, 4),
            "profit_factor": round(gp / gl, 4) if gl else (None if not gp else "infinite"),
            "total_net_margin_return_pct_fixed_margin_per_trade": round(sum(t["net_margin_return_pct"] for t in items), 4)
        }
    returns = [t["net_margin_return_pct"] for t in closed]
    wins, losses = [x for x in returns if x > 0], [x for x in returns if x <= 0]
    gp, gl = sum(wins), abs(sum(losses))
    equity, peak, max_dd = 100.0, 100.0, 0.0
    equity_curve = []
    for t in closed:
        equity += t["net_margin_return_pct"]
        peak = max(peak, equity)
        dd = (peak - equity) / peak * 100 if peak else 0.0
        max_dd = max(max_dd, dd)
        equity_curve.append({"exit_time_utc": t["exit_time_utc"], "side": t["side"],
            "trade_net_return_pct_of_margin": t["net_margin_return_pct"],
            "reference_equity": round(equity, 4), "drawdown_pct": round(dd, 4)})
    return {
        "instrument": "BTCUSDT perpetual", "data_coverage": coverage,
        "strategy": {
            "LONG": "Formula #1: completed 24H close higher than prior close, OI higher, positive funding.",
            "SHORT": "Formula #8: completed 24H close lower than prior close, OI higher, positive funding.",
            "signal_interpretation": "24H Price-OI-Funding mapping across all eight rules; Rule 6 remains pending technical confirmation.",
            "entry": "Next 24H candle open after signal confirmation.",
            "leverage": LEVERAGE, "TP_margin_return_pct": TP_MARGIN_PCT,
            "SL_margin_return_pct": SL_MARGIN_PCT, "TP_underlying_move_pct": 20,
            "SL_underlying_move_pct": 10, "holding": "No time limit; close only at TP or SL.",
            "same_candle_TP_SL": "Conservatively assume SL first.", "overlapping_positions": False,
            "fee_per_side_pct_notional": FEE_PER_SIDE * 100,
            "slippage_per_side_pct_notional_assumption": SLIPPAGE_PER_SIDE * 100,
            "funding_payments_included": True,
            "equity_curve_assumption": "Fixed margin per trade, reference equity starts at 100 units; no compounding."
        },
        "closed_trades": len(closed),
        "open_unresolved_positions": sum(t["status"] == "OPEN_UNRESOLVED" for t in trades),
        "wins": len(wins), "losses": len(losses),
        "win_rate_pct": round(len(wins) / len(closed) * 100, 2) if closed else None,
        "average_net_margin_return_pct": round(sum(returns) / len(returns), 4) if returns else None,
        "expectancy_net_margin_pct_per_trade": round(sum(returns) / len(returns), 4) if returns else None,
        "gross_profit_pct": round(gp, 4), "gross_loss_pct": round(gl, 4),
        "profit_factor": round(gp / gl, 4) if gl else (None if not gp else "infinite"),
        "total_net_margin_return_pct_fixed_margin_per_trade": round(sum(returns), 4),
        "reference_equity_start": 100.0, "reference_equity_end": round(equity, 4),
        "max_drawdown_pct_fixed_margin_equity": round(max_dd, 4), "equity_curve": equity_curve,
        "long": side_stats([t for t in closed if t["side"] == "LONG"]),
        "short": side_stats([t for t in closed if t["side"] == "SHORT"]),
        "take_profits": sum(t["exit_reason"] == "TAKE_PROFIT" for t in closed),
        "stop_losses": sum(t["exit_reason"] in ("STOP_LOSS", "STOP_LOSS_BOTH_HIT_CONSERVATIVE") for t in closed),
        "same_bar_TP_SL_assumed_SL": sum(t["both_hit_same_bar"] for t in closed),
        "average_holding_hours": round(sum(t["holding_hours_to_exit"] for t in closed) / len(closed), 2) if closed else None,
        "limitations": [
            "Price and OI are from OKX; funding is from Binance Vision because OKX public funding history is limited to roughly three months.",
            "Requested history is 360 days; actual common coverage is reported above and may be shorter because public OI history has finite retention or missing observations.",
            "Fees assumed 0.05% per side and slippage 0.02% per side; actual costs can differ.",
            "Reference equity curve uses fixed margin per trade, not account-specific sizing or compounding.",
            "Liquidation mechanics, maintenance margin tiers, and market impact beyond assumed slippage are not modeled.",
            "Open positions at data end are unresolved and excluded from realized-return statistics.",
            "Rule 6 is classified but not traded because its technical confirmation condition is not yet formally specified.",
            "Aggregate all-exchange LONG/SHORT ratio is not available in this backtest and is not used as a signal selector.",
            "Technical chart confirmation (structure, support/resistance, volume, invalidation) is not yet applied as a coded entry filter.",
            "Funding is from a different exchange than price/OI and can differ between venues."
        ]
    }

def main():
    end_ms = int((time.time() * 1000) // BAR_MS * BAR_MS)
    start_ms = end_ms - DAYS * 86400000
    bars, funding, coverage = load_data(start_ms, end_ms)
    # Journal every classified 24H observation, including WAIT and pending Rule 6.
    signal_journal = []
    for i in range(1, len(bars) - 1):
        item = classify_rule(i, bars, funding)
        if item is not None:
            signal_journal.append({
                "signal_time_utc": item["signal_time_utc"],
                "rule": item["rule"],
                "price_direction": item["price_direction"],
                "oi_direction": item["oi_direction"],
                "funding_sign": item["funding_sign"],
                "funding_rate": item["funding_rate_at_signal"],
                "classification": item["side"],
                "eligibility": item["status"],
                "reference_close": bars[i]["close"],
                "oi_contracts": bars[i]["oi_contracts"],
            })
    rule_counts = {str(rule): sum(row["rule"] == rule for row in signal_journal) for rule in range(1, 9)}
    with open("signal_journal.csv", "w", newline="", encoding="utf-8") as f:
        fields = ["signal_time_utc", "rule", "price_direction", "oi_direction", "funding_sign", "funding_rate", "classification", "eligibility", "reference_close", "oi_contracts"]
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(signal_journal)

    scenarios = {"LONG_ONLY": {"LONG"}, "SHORT_ONLY": {"SHORT"}, "COMBINED": {"LONG", "SHORT"}}
    scenario_results = {}
    scenario_trades = {}
    for name, allowed in scenarios.items():
        trades, _ = simulate(bars, funding, allowed_sides=allowed)
        scenario_trades[name] = trades
        scenario_results[name] = summarize(trades, coverage)
    result = scenario_results["COMBINED"]
    result["scenario_comparison"] = {name: {key: value for key, value in r.items() if key != "scenario_comparison"} for name, r in scenario_results.items()}
    result["rule_signal_counts"] = rule_counts\n    result["total_classified_observations"] = len(signal_journal)\n    result["requested_history_days"] = DAYS
    result["generated_at_utc"] = datetime.now(timezone.utc).isoformat()
    with open("backtest_summary.json", "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2)
    fields = ["signal_time_utc", "entry_time_utc", "side", "entry", "take_profit_price", "stop_loss_price", "funding_rate_at_signal", "leverage", "status", "exit_time_utc", "exit_price", "exit_reason", "gross_margin_return_pct", "fees_and_slippage_margin_pct", "funding_return_margin_pct", "funding_rate_sum", "net_margin_return_pct", "holding_hours_to_exit", "holding_hours_to_data_end", "both_hit_same_bar"]
    for name, trades in scenario_trades.items():
        path = "backtest_trades.csv" if name == "COMBINED" else "backtest_trades_" + name.lower() + ".csv"
        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            writer.writerows(trades)
    print(json.dumps({"data_coverage": coverage, "rule_signal_counts": rule_counts, "total_classified_observations": len(signal_journal), "scenario_comparison": {name: {"closed_trades": r["closed_trades"], "open_unresolved_positions": r["open_unresolved_positions"], "wins": r["wins"], "losses": r["losses"], "win_rate_pct": r["win_rate_pct"], "profit_factor": r["profit_factor"], "total_net_margin_return_pct_fixed_margin_per_trade": r["total_net_margin_return_pct_fixed_margin_per_trade"], "max_drawdown_pct_fixed_margin_equity": r["max_drawdown_pct_fixed_margin_equity"], "take_profits": r["take_profits"], "stop_losses": r["stop_losses"]} for name, r in scenario_results.items()}}, indent=2))


if __name__ == "__main__":
    main()
