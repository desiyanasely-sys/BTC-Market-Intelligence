"""Deterministic BTC strategy rules for the Trading Intelligence MVP.

This module classifies market snapshots. It does not place orders and does not
pretend that account ratios are Top Trader position ratios.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

RULES = {
    1: ("up", "up", "positive", "Cari LONG"),
    2: ("up", "up", "negative", "Cari LONG"),
    3: ("up", "down", "positive", "Hindari mengejar LONG"),
    4: ("up", "down", "negative", "Tunggu konfirmasi"),
    5: ("down", "down", "negative", "Hindari mengejar SHORT"),
    6: ("down", "down", "positive", "Cari SHORT setelah konfirmasi"),
    7: ("down", "up", "negative", "Evaluasi SHORT"),
    8: ("down", "up", "positive", "Evaluasi SHORT"),
}


def classify_ratio(value: float | None) -> str:
    """Classify a ratio rounded to 2 decimals using the agreed thresholds."""
    if value is None:
        return "unknown"
    ratio = round(float(value), 2)
    if ratio > 1.20:
        return "long_dominant_strong"
    if 1.01 <= ratio <= 1.20:
        return "long_dominant"
    if ratio == 1.00:
        return "balanced"
    if 0.80 <= ratio <= 0.99:
        return "short_dominant"
    if ratio < 0.80:
        return "short_dominant_strong"
    return "between_thresholds"


def detect_rule(price_direction: str, oi_direction: str,
                funding_direction: str) -> dict[str, Any] | None:
    """Return the matching rule; directions must be up/down and +/- funding."""
    funding = {"positive": "positive", "negative": "negative"}.get(funding_direction)
    for number, (price, oi, fund, action) in RULES.items():
        if (price_direction, oi_direction, funding) == (price, oi, fund):
            return {"rule": number, "action": action}
    return None


def qualify_signal(rule_result: dict[str, Any] | None,
                   ratio: float | None) -> dict[str, Any]:
    """Keep raw rule detection separate from ratio crowding context."""
    if not rule_result:
        return {"raw_signal": None, "ratio_class": classify_ratio(ratio),
                "qualified": False, "reason": "No complete rule match"}
    number = rule_result["rule"]
    ratio_class = classify_ratio(ratio)
    blocked = (
        number in (1, 2) and ratio_class == "long_dominant_strong"
    ) or (
        number in (6, 7, 8) and ratio_class == "short_dominant_strong"
    )
    return {
        "raw_signal": rule_result,
        "ratio_class": ratio_class,
        "qualified": not blocked,
        "reason": ("Crowding warning: do not chase this direction" if blocked
                   else "Ratio filter does not block this candidate"),
    }



def qualify_entry_candidate(rule_result: dict[str, Any] | None, *,
                            regime_15m: str, regime_1h: str,
                            news_sentiment: str = "unknown",
                            cycle_state: str = "fresh",
                            prior_opportunity_taken: bool = False,
                            broke_previous_extreme: bool = False) -> dict[str, Any]:
    """Apply technical, news, and cycle guards after the immutable 24h rule.

    cycle_state is one of fresh, first_pullback, second_pullback,
    first_rebound, or second_rebound. The caller supplies verified cycle state.
    """
    if not rule_result:
        return {"qualified": False, "reason": "No complete 24h rule"}
    number = int(rule_result["rule"])
    side = "LONG" if number in (1, 2) else "SHORT" if number in (7, 8) else None
    if side is None:
        return {"qualified": False, "reason": "Rule is not a primary entry candidate"}
    wanted = "bullish" if side == "LONG" else "bearish"
    if regime_1h in ("bullish", "bearish") and regime_1h != wanted:
        return {"qualified": False, "side": side, "reason": "1h regime opposes candidate"}
    if regime_15m != wanted or regime_1h != wanted:
        return {"qualified": False, "side": side, "reason": "15m and 1h confirmation not aligned"}
    if side == "LONG" and news_sentiment in ("bearish", "neutral"):
        return {"qualified": False, "side": side, "reason": "LONG blocked by bearish/neutral news"}
    if side == "SHORT" and news_sentiment == "bullish":
        return {"qualified": False, "side": side, "reason": "SHORT blocked by bullish news"}
    if cycle_state in ("second_pullback", "second_rebound") and prior_opportunity_taken and not broke_previous_extreme:
        return {"qualified": False, "side": side, "reason": "Second cycle attempt blocked until previous extreme breaks"}
    return {"qualified": True, "side": side, "reason": "24h rule, regime, news, and cycle guards passed"}

def make_signal_event(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Build a reproducible event record from one timestamped market snapshot."""
    required = ("timestamp", "symbol", "price", "price_direction",
                "oi_direction", "funding_direction")
    missing = [key for key in required if key not in snapshot]
    if missing:
        raise ValueError(f"Missing snapshot fields: {', '.join(missing)}")
    rule = detect_rule(snapshot["price_direction"], snapshot["oi_direction"],
                       snapshot["funding_direction"])
    ratio = snapshot.get("top_trader_position_ratio")
    decision = qualify_signal(rule, ratio)
    record = {
        **snapshot,
        "rule": rule["rule"] if rule else None,
        "action": rule["action"] if rule else "No rule",
        "ratio_class": decision["ratio_class"],
        "qualified": decision["qualified"],
        "qualification_reason": decision["reason"],
        "source_quality": snapshot.get("source_quality", "unverified"),
    }
    canonical = json.dumps(record, sort_keys=True, separators=(",", ":"))
    record["event_id"] = hashlib.sha256(canonical.encode()).hexdigest()[:20]
    return record


def append_journal(record: dict[str, Any], db_path: str | Path = "data/signals.sqlite3") -> None:
    """Append every supplied snapshot/event; duplicate event IDs are ignored."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS signal_journal (
                event_id TEXT PRIMARY KEY,
                timestamp TEXT NOT NULL,
                symbol TEXT NOT NULL,
                price REAL NOT NULL,
                rule INTEGER,
                action TEXT NOT NULL,
                ratio REAL,
                ratio_class TEXT NOT NULL,
                qualified INTEGER NOT NULL,
                payload_json TEXT NOT NULL
            )
        """)
        connection.execute("""
            INSERT OR IGNORE INTO signal_journal
            (event_id, timestamp, symbol, price, rule, action, ratio,
             ratio_class, qualified, payload_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            record["event_id"], str(record["timestamp"]), record["symbol"],
            float(record["price"]), record["rule"], record["action"],
            record.get("top_trader_position_ratio"), record["ratio_class"],
            int(record["qualified"]),
            json.dumps(record, sort_keys=True),
        ))


if __name__ == "__main__":
    # Safe local smoke example; explicitly marked as synthetic, never live data.
    example = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "symbol": "BTCUSDT",
        "price": 43000.0,
        "price_direction": "up",
        "oi_direction": "up",
        "funding_direction": "negative",
        "top_trader_position_ratio": 1.05,
        "source_quality": "synthetic_example",
    }
    event = make_signal_event(example)
    print(json.dumps(event, indent=2))
