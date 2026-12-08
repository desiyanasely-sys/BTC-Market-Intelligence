import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

# Bybit public market-data endpoint; no API key required.
BYBIT_URL = "https://api.bybit.com/v5/market/account-ratio"
STATE = Path("state.json")


def get_json(url):
    req = Request(url, headers={"User-Agent": "BTC-Market-Intelligence/1.0"})
    with urlopen(req, timeout=20) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if payload.get("retCode") != 0:
        raise RuntimeError(
            f"Bybit API error {payload.get('retCode')}: {payload.get('retMsg')}"
        )
    return payload


def env_float(key, default):
    try:
        return float(os.getenv(key) or default)
    except ValueError:
        return default


def env_int(key, default):
    try:
        return int(os.getenv(key) or default)
    except ValueError:
        return default


def fetch():
    query = urlencode({
        "category": "linear",
        "symbol": "BTCUSDT",
        "period": "5min",
        "limit": 2,
    })
    payload = get_json(f"{BYBIT_URL}?{query}")
    rows = payload.get("result", {}).get("list", [])
    if not rows:
        raise RuntimeError(f"Bybit returned no BTCUSDT ratio data: {payload!r}")
    # Bybit returns the newest record first for this endpoint.
    row = max(rows, key=lambda item: int(item["timestamp"]))
    long_pct = float(row["buyRatio"]) * 100
    short_pct = float(row["sellRatio"]) * 100
    ratio = long_pct / short_pct if short_pct else 0
    if ratio <= 0:
        raise RuntimeError(f"Invalid long/short ratio: {ratio}")
    stamp = int(row["timestamp"])
    return {
        "ratio": ratio,
        "long_pct": long_pct,
        "short_pct": short_pct,
        "timestamp": stamp,
        "time": datetime.fromtimestamp(stamp / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
    }


def load_state():
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def send_telegram(message):
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise RuntimeError("Tambahkan secret TELEGRAM_BOT_TOKEN dan TELEGRAM_CHAT_ID di GitHub.")
    body = json.dumps({
        "chat_id": chat_id,
        "text": message,
        "disable_web_page_preview": True,
    }).encode()
    req = Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req, timeout=20) as response:
        result = json.loads(response.read().decode())
    if not result.get("ok"):
        raise RuntimeError(f"Telegram API error: {result}")


def main():
    data = fetch()
    state = load_state()
    previous = state.get("last_reading") or {}
    old_ratio = float(previous.get("ratio", 0) or 0)
    change = ((data["ratio"] - old_ratio) / old_ratio * 100) if old_ratio else None

    long_limit = env_float("LONG_RATIO_THRESHOLD", 2.0)
    short_limit = env_float("SHORT_RATIO_THRESHOLD", 0.5)
    change_limit = env_float("CHANGE_THRESHOLD_PCT", 25.0)
    cooldown = env_int("ALERT_COOLDOWN_MINUTES", 30)
    now = int(time.time())

    kind = headline = explanation = None
    if data["ratio"] >= long_limit:
        kind, headline = "LONG_HEAVY", "LONG DOMINAN"
        explanation = "Akun net-long lebih banyak; risiko long squeeze dapat meningkat jika harga berbalik turun."
    elif data["ratio"] <= short_limit:
        kind, headline = "SHORT_HEAVY", "SHORT DOMINAN"
        explanation = "Akun net-short lebih banyak; risiko short squeeze dapat meningkat jika harga bergerak naik."
    elif change is not None and abs(change) >= change_limit:
        kind, headline = "RATIO_SPIKE", "PERUBAHAN RASIO TAJAM"
        direction = "naik" if change > 0 else "turun"
        explanation = f"Rasio berubah tajam ({direction} {abs(change):.1f}%) dibanding pembacaan tersimpan."

    alerts = state.get("last_alerts") or {}
    sent = False
    if kind and now - int(alerts.get(kind, 0)) >= cooldown * 60:
        change_line = f"Perubahan rasio: {change:+.1f}%\n" if change is not None else ""
        message = (
            f"₿ BTC/USDT — {headline}\n\n"
            f"Rasio Long/Short akun: {data['ratio']:.3f}\n"
            f"Akun Long: {data['long_pct']:.1f}%\n"
            f"Akun Short: {data['short_pct']:.1f}%\n"
            f"{change_line}"
            f"Waktu data: {data['time']}\n\n"
            f"Catatan: {explanation}\n\n"
            "Sumber: Bybit — Long/Short Account Ratio"
        )
        send_telegram(message)
        alerts[kind] = now
        sent = True

    state["last_reading"] = {"ratio": data["ratio"], "timestamp": data["timestamp"]}
    state["last_alerts"] = alerts
    STATE.write_text(json.dumps(state, indent=2), encoding="utf-8")
    print(
        f"BTCUSDT ratio={data['ratio']:.4f}; long={data['long_pct']:.2f}%; "
        f"short={data['short_pct']:.2f}%; signal={kind or 'none'}; alert_sent={sent}"
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Monitor error: {exc}", file=sys.stderr)
        raise
