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



def qualify_telegram_signal(signal_side: str, rule_result: dict[str, Any] | None, *,
                           regime_15m: str, regime_1h: str) -> dict[str, Any]:
    """Telegram is the trigger; 24h rules and 15m/1h regime are confirmations.

    Reject only when BOTH confirmation layers strongly oppose the trigger:
    both timeframe regimes point the other way AND the 24h rule is a primary
    candidate for the opposite direction. Mixed/unknown conditions are warnings.
    """
    side = str(signal_side).upper()
    if side not in ("LONG", "SHORT"):
        raise ValueError("signal_side must be LONG or SHORT")
    opposite_regime = "bearish" if side == "LONG" else "bullish"
    regimes_opposed = regime_15m == opposite_regime and regime_1h == opposite_regime
    rule_number = int(rule_result["rule"]) if rule_result and rule_result.get("rule") else None
    opposite_rules = (7, 8) if side == "LONG" else (1, 2)
    rules_opposed = rule_number in opposite_rules
    rejected = regimes_opposed and rules_opposed
    if rejected:
        reason = ("Market Regime 15M dan 1H sama-sama bearish serta 8 Rules menunjukkan kandidat SHORT"
                  if side == "LONG" else
                  "Market Regime 15M dan 1H sama-sama bullish serta 8 Rules menunjukkan kandidat LONG")
    elif regimes_opposed or rules_opposed:
        reason = "Ada konfirmasi berlawanan, tetapi belum kedua lapisan kuat; sinyal tidak ditolak"
    else:
        reason = "Tidak ada pertentangan kuat dari kedua lapisan konfirmasi"
    return {"side": side, "rule": rule_number, "regime_15m": regime_15m,
            "regime_1h": regime_1h, "status": "REJECTED" if rejected else "CONFIRMED",
            "qualified": not rejected, "rejected": rejected, "reason": reason}


def append_rejected_signal(record: dict[str, Any],
                           db_path: str | Path = "data/rejected_signals.sqlite3") -> None:
    """Store rejected Telegram triggers separately from paper/auto trade journals."""
    if not record.get("rejected") and record.get("status") != "REJECTED":
        raise ValueError("Only rejected signals belong in Rejected Signal Journal")
    required = ("timestamp", "side", "reason")
    missing = [key for key in required if key not in record]
    if missing:
        raise ValueError(f"Missing rejected signal fields: {', '.join(missing)}")
    canonical = json.dumps(record, sort_keys=True, separators=(",", ":"))
    event_id = record.get("event_id") or hashlib.sha256(canonical.encode()).hexdigest()[:20]
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS rejected_signal_journal (
                event_id TEXT PRIMARY KEY, timestamp TEXT NOT NULL,
                side TEXT NOT NULL, reason TEXT NOT NULL, payload_json TEXT NOT NULL
            )
        """)
        connection.execute("""
            INSERT OR IGNORE INTO rejected_signal_journal
            (event_id, timestamp, side, reason, payload_json)
            VALUES (?, ?, ?, ?, ?)
        """, (event_id, str(record["timestamp"]), record["side"],
              record["reason"], json.dumps(record, sort_keys=True)))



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
