"""15m/1h market-regime confirmation. Does not alter the 24h eight-rule classifier."""
from __future__ import annotations

from typing import Any


def _ema(values: list[float], period: int) -> float:
    if len(values) < period:
        raise ValueError(f"EMA{period} needs at least {period} closes")
    alpha = 2 / (period + 1)
    value = sum(values[:period]) / period
    for item in values[period:]:
        value = item * alpha + value * (1 - alpha)
    return value


def _rsi(values: list[float], period: int = 14) -> float:
    if len(values) <= period:
        raise ValueError(f"RSI{period} needs at least {period + 1} closes")
    changes = [b - a for a, b in zip(values, values[1:])]
    gains = [max(x, 0.0) for x in changes]
    losses = [max(-x, 0.0) for x in changes]
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for gain, loss in zip(gains[period:], losses[period:]):
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
    if avg_loss == 0:
        return 100.0 if avg_gain else 50.0
    return 100 - 100 / (1 + avg_gain / avg_loss)


def analyze_timeframe(candles: list[dict[str, Any]]) -> dict[str, Any]:
    """Analyze ordered, closed OHLCV candles; latest candle must be fully closed."""
    if len(candles) < 51:
        raise ValueError("At least 51 closed candles are required")
    closes = [float(c["close"]) for c in candles]
    volumes = [float(c["volume"]) for c in candles]
    if any(x <= 0 for x in closes) or any(x < 0 for x in volumes):
        raise ValueError("Closes must be positive and volumes cannot be negative")
    ema20, ema50 = _ema(closes, 20), _ema(closes, 50)
    rsi = _rsi(closes)
    avg_volume = sum(volumes[-21:-1]) / 20
    volume_ratio = volumes[-1] / avg_volume if avg_volume else None
    close = closes[-1]
    bullish = close > ema20 > ema50 and rsi >= 50
    bearish = close < ema20 < ema50 and rsi <= 50
    regime = "bullish" if bullish else "bearish" if bearish else "mixed"
    return {
        "regime": regime, "close": close, "ema20": ema20, "ema50": ema50,
        "rsi14": rsi, "volume_ratio_20": volume_ratio,
        "volume_expansion": volume_ratio is not None and volume_ratio >= 1.2,
        "candles_used": len(candles), "closed_candles_only": True,
    }


def combine_regimes(regime_15m: dict[str, Any], regime_1h: dict[str, Any]) -> dict[str, Any]:
    """15m is tactical; 1h is the higher-timeframe filter."""
    a, b = regime_15m["regime"], regime_1h["regime"]
    if a == b and a in ("bullish", "bearish"):
        overall, alignment = a, "aligned"
    elif b in ("bullish", "bearish"):
        overall, alignment = "mixed", "15m_countertrend"
    else:
        overall, alignment = "mixed", "no_clear_1h_trend"
    return {
        "regime": overall, "alignment": alignment,
        "timeframe_15m": regime_15m, "timeframe_1h": regime_1h,
        "role": "confirmation_only_not_a_replacement_for_24h_8_rules",
    }
