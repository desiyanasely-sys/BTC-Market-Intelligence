"""Transparent paper-position sizing; never places orders."""
from __future__ import annotations


def calculate_position_size(
    equity: float,
    risk_pct: float,
    stop_distance_pct: float,
    leverage_cap: float,
    *,
    margin_cap_pct: float = 100.0,
) -> dict[str, float]:
    """Size notional from cash risk and stop distance, then cap leverage/margin.

    risk_pct is percent of equity lost at the stop (e.g. 1.0 = 1%).
    stop_distance_pct is the price move from entry to stop (e.g. 2.0 = 2%).
    """
    values = (equity, risk_pct, stop_distance_pct, leverage_cap, margin_cap_pct)
    if any(v <= 0 for v in values):
        raise ValueError("All inputs must be greater than zero")
    if risk_pct > 100 or margin_cap_pct > 100:
        raise ValueError("Percent inputs cannot exceed 100")
    risk_amount = equity * risk_pct / 100
    raw_notional = risk_amount / (stop_distance_pct / 100)
    max_margin = equity * margin_cap_pct / 100
    max_notional = max_margin * leverage_cap
    notional = min(raw_notional, max_notional)
    margin = notional / leverage_cap
    effective_risk = notional * stop_distance_pct / 100
    return {
        "equity": equity, "risk_amount": risk_amount,
        "raw_notional": raw_notional, "notional": notional,
        "margin_required": margin, "leverage": leverage_cap,
        "stop_distance_pct": stop_distance_pct,
        "effective_loss_at_stop": effective_risk,
        "effective_risk_pct": effective_risk / equity * 100,
        "capped_by_margin_or_leverage": notional < raw_notional,
    }


def select_leverage_cap(regime_15m: str, regime_1h: str, side: str,
                        *, aligned_cap: float = 5.0,
                        mixed_cap: float = 2.0) -> dict[str, float | str | bool]:
    """Choose a conservative paper-sizing cap from regime alignment.

    Opposing 1h regime blocks the candidate. Mixed/unclear regime reduces the
    leverage cap. This is a sizing guard, not a prediction or exchange setting.
    """
    if side not in ("LONG", "SHORT"):
        raise ValueError("side must be LONG or SHORT")
    if aligned_cap <= 0 or mixed_cap <= 0 or mixed_cap > aligned_cap:
        raise ValueError("Leverage caps must be positive and mixed <= aligned")
    wanted = "bullish" if side == "LONG" else "bearish"
    if regime_1h in ("bullish", "bearish") and regime_1h != wanted:
        return {"allowed": False, "leverage_cap": 0.0,
                "reason": "1h regime opposes trade direction"}
    if regime_15m == wanted and regime_1h == wanted:
        return {"allowed": True, "leverage_cap": aligned_cap,
                "reason": "15m and 1h regimes aligned"}
    return {"allowed": True, "leverage_cap": mixed_cap,
            "reason": "regime mixed or not fully aligned; leverage reduced"}
