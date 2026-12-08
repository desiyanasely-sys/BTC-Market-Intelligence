import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BINANCE = "https://fapi.binance.com/futures/data/globalLongShortAccountRatio"
STATE = Path("state.json")


def get_json(url):
    req = Request(url, headers={"User-Agent": "BTC-Market-Intelligence/1.0"})
    with urlopen(req, timeout=20) as response:
        return json.loads(response.read().decode("utf-8"))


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
    query = urlencode({"symbol": "BTCUSDT", "period": "5m", "limit": 2})
    rows = get_json(f"{BINANCE}?{query}")
    if not isinstance(rows, list) or not rows:
        raise RuntimeError(f"Unexpected Binance response: {rows!r}")
    row = rows[-1]
    ratio = float(row["longShortRatio"])
    if ratio <= 0:
        raise RuntimeError(f"Invalid ratio: {ratio}")
    stamp = int(row["timestamp"])
    return {
        "ratio": ratio,
        "long_pct": float(row["longAccount"]) * 100,
        "short_pct": float(row["shortAccount"]) * 100,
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
    body = json.dumps({"chat_id": chat_id, "text": message, "disable_web_page_preview": True}).encode()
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
        explanation = "Akun net-long jauh lebih banyak; tekanan long dapat meningkat jika harga berbalik turun."
    elif data["ratio"] <= short_limit:
        kind, headline = "SHORT_HEAVY", "SHORT DOMINAN"
        explanation = "Akun net-short jauh lebih banyak; risiko short squeeze dapat meningkat jika harga bergerak naik."
    elif change is not None and abs(change) >= change_limit:
        kind, headline = "RATIO_SPIKE", "PERUBAHAN RASIO TAJAM"
        direction = "naik" if change > 0 else "turun"
        explanation = f"Rasio berubah tajam ({direction} {abs(change):.1f}%) dibanding pembacaan tersimpan."

    alerts = state.get("last_alerts") or {}
    sent = False
    if kind and now - int(alerts.get(kind, 0)) >= cooldown * 60:
        change_line = f"Perubahan: {change:+.1f}%\n" if change is not None else ""
        message = (
            f"₿ BTC/USDT — {headline}\n\n"
            f"Rasio Long/Short: {data['ratio']:.3f}\n"
            f"Akun Long: {data['long_pct']:.1f}%\n"
            f"Akun Short: {data['short_pct']:.1f}%\n"
            f"{change_line}"
            f"Waktu data: {data['time']}\n\n"
            f"Catatan: {explanation}\n\n"
            "Sumber: Binance Futures — Global Long/Short Account Ratio"
        )
        send_telegram(message)
        alerts[kind] = now
        sent = True

    state["last_reading"] = {"ratio": data["ratio"], "timestamp": data["timestamp"]}
    state["last_alerts"] = alerts
    STATE.write_text(json.dumps(state, indent=2), encoding="utf-8")
    print(
        f"BTCUSDT ratio={data['ratio']:.4f}; long={data['long_pct']:.2f}%; "
        f"short={data['short_pct']:.2f}%; signal={kind or 'none'}; sent={sent}"
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Monitor error: {exc}", file=sys.stderr)
        raise
