import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from io import BytesIO
from PIL import Image, ImageDraw, ImageFont
from urllib.parse import urlencode
from urllib.request import Request, urlopen

# OKX public trading-statistics endpoint; no API key required.
OKX_URL = "https://www.okx.com/api/v5/rubik/stat/contracts/long-short-account-ratio"
OKX_CANDLES_URL = "https://www.okx.com/api/v5/market/candles"
STATE = Path("state.json")


def get_json(url):
    req = Request(url, headers={"User-Agent": "BTC-Market-Intelligence/1.0"})
    with urlopen(req, timeout=20) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if payload.get("code") != "0":
        raise RuntimeError(f"OKX API error {payload.get('code')}: {payload.get('msg')}")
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

def fetch_candles(bar, limit=220):
    query = urlencode({"instId": "BTC-USDT", "bar": bar, "limit": str(limit)})
    payload = get_json(f"{OKX_CANDLES_URL}?{query}")
    rows = payload.get("data", [])
    # OKX candles are newest-first: [ts, open, high, low, close, volume, ...]
    candles = []
    for row in reversed(rows):
        if len(row) < 6 or row[8] != "1":
            continue
        candles.append({
            "timestamp": int(row[0]),
            "open": float(row[1]),
            "high": float(row[2]),
            "low": float(row[3]),
            "close": float(row[4]),
            "volume": float(row[5]),
        })
    if len(candles) < 60:
        raise RuntimeError(f"Not enough confirmed {bar} candles from OKX: {len(candles)}")
    return candles


def ema(values, period):
    if len(values) < period:
        raise ValueError(f"EMA{period} requires at least {period} values")
    alpha = 2 / (period + 1)
    result = sum(values[:period]) / period
    for value in values[period:]:
        result = value * alpha + result * (1 - alpha)
    return result


def calculate_rsi(values, period=14):
    if len(values) <= period:
        raise ValueError(f"RSI{period} requires more than {period} values")
    gains = []
    losses = []
    for previous, current in zip(values[:-1], values[1:]):
        delta = current - previous
        gains.append(max(delta, 0))
        losses.append(max(-delta, 0))
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for gain, loss in zip(gains[period:], losses[period:]):
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))


def analyze_market():
    candles_15m = fetch_candles("15m")
    candles_1h = fetch_candles("1H")
    closes_15m = [c["close"] for c in candles_15m]
    closes_1h = [c["close"] for c in candles_1h]
    volumes = [c["volume"] for c in candles_15m]
    latest = candles_15m[-1]
    price = latest["close"]
    ema20_15m, ema50_15m = ema(closes_15m, 20), ema(closes_15m, 50)
    ema20_1h, ema50_1h, ema200_1h = (
        ema(closes_1h, 20), ema(closes_1h, 50), ema(closes_1h, 200)
    )
    rsi = calculate_rsi(closes_15m)
    average_volume = sum(volumes[-21:-1]) / 20
    volume_ratio = latest["volume"] / average_volume if average_volume else 0

    bullish_15m = ema20_15m > ema50_15m and price > ema50_15m
    bullish_1h = ema20_1h > ema50_1h and price > ema200_1h
    bearish_15m = ema20_15m < ema50_15m and price < ema50_15m
    bearish_1h = ema20_1h < ema50_1h and price < ema200_1h

    long_score = (15 if bullish_15m else 0) + (10 if bullish_1h else 0)
    short_score = (15 if bearish_15m else 0) + (10 if bearish_1h else 0)
    if 50 <= rsi <= 68:
        long_score += 15
    elif 45 <= rsi < 50:
        long_score += 5
    if 32 <= rsi <= 50:
        short_score += 15
    elif 50 < rsi <= 55:
        short_score += 5
    if volume_ratio >= 1.2:
        if latest["close"] > latest["open"]:
            long_score += 15
        elif latest["close"] < latest["open"]:
            short_score += 15

    return {
        "price": price, "ema20_15m": ema20_15m, "ema50_15m": ema50_15m,
        "ema20_1h": ema20_1h, "ema50_1h": ema50_1h, "ema200_1h": ema200_1h,
        "rsi": rsi, "volume_ratio": volume_ratio,
        "long_score": long_score, "short_score": short_score,
        "market_time": datetime.fromtimestamp(latest["timestamp"] / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
    }



def fetch():
    query = urlencode({"ccy": "BTC", "period": "5m"})
    payload = get_json(f"{OKX_URL}?{query}")
    rows = payload.get("data", [])
    if not rows:
        raise RuntimeError(f"OKX returned no BTC ratio data: {payload!r}")
    # OKX returns each point as [timestamp_ms, ratio], newest first.
    row = max(rows, key=lambda item: int(item[0]))
    stamp = int(row[0])
    ratio = float(row[1])
    if ratio <= 0:
        raise RuntimeError(f"Invalid ratio: {ratio}")
    # Ratio = net-long account count / net-short account count.
    long_pct = ratio / (1 + ratio) * 100
    short_pct = 100 - long_pct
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


def make_alert_image(data, headline, change, explanation):
    # Create a compact, phone-friendly Telegram alert card.
    width, height = 1200, 900
    image = Image.new("RGB", (width, height), "#0b1220")
    draw = ImageDraw.Draw(image)

    try:
        regular = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 30)
        medium = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 34)
        title = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 58)
        big = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 100)
        small = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 24)
    except OSError:
        regular = medium = title = big = small = ImageFont.load_default()

    green, red = "#20d695", "#ff647c"
    accent = green if data["long_pct"] >= data["short_pct"] else red
    draw.rounded_rectangle((42, 42, width-42, height-42), radius=34, fill="#111c2e", outline="#26364f", width=3)
    draw.text((90, 78), "BTC MARKET INTELLIGENCE", font=medium, fill="#a9b8cc")
    draw.text((90, 142), "BTC / USDT", font=title, fill="#ffffff")
    draw.rounded_rectangle((820, 145, 1090, 215), radius=24, fill="#173b38" if accent == green else "#452632")
    draw.text((855, 160), headline, font=small, fill=accent)

    draw.text((90, 270), "LONG / SHORT ACCOUNT RATIO", font=small, fill="#8fa2bb")
    draw.text((90, 315), f'{data["ratio"]:.3f}', font=big, fill="#ffffff")

    # Horizontal long/short distribution bar.
    x0, x1, y0, y1 = 90, 1110, 500, 560
    split = x0 + int((x1-x0) * data["long_pct"] / 100)
    draw.rounded_rectangle((x0, y0, x1, y1), radius=24, fill=red)
    draw.rounded_rectangle((x0, y0, split, y1), radius=24, fill=green)
    draw.text((90, 600), f'LONG  {data["long_pct"]:.1f}%', font=medium, fill=green)
    draw.text((670, 600), f'SHORT  {data["short_pct"]:.1f}%', font=medium, fill=red)

    if change is not None:
        change_text = f"Perubahan rasio: {change:+.1f}%"
    else:
        change_text = "Perubahan rasio: baseline awal"
    draw.text((90, 690), change_text, font=regular, fill="#dce6f2")
    draw.text((90, 755), f'Data: {data["time"]}  |  Source: OKX', font=small, fill="#8fa2bb")
    return image


def send_telegram_photo(image, caption):
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise RuntimeError("Tambahkan secret TELEGRAM_BOT_TOKEN dan TELEGRAM_CHAT_ID di GitHub.")

    photo = BytesIO()
    image.save(photo, format="PNG", optimize=True)
    boundary = "----BTCMarketIntelligenceBoundary7MA4YWxkTrZu0gW"
    parts = []
    def field(name, value):
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
            f"{value}\r\n"
        .encode("utf-8"))
    field("chat_id", chat_id)
    field("caption", caption[:1000])
    parts.append(
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="photo"; filename="btc-long-short.png"\r\n'
        "Content-Type: image/png\r\n\r\n".encode("utf-8")
    )
    parts.append(photo.getvalue())
    parts.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    body = b"".join(part if isinstance(part, bytes) else part.encode("utf-8") for part in parts)

    req = Request(
        f"https://api.telegram.org/bot{token}/sendPhoto",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    with urlopen(req, timeout=30) as response:
        result = json.loads(response.read().decode())
    if not result.get("ok"):
        raise RuntimeError(f"Telegram photo API error: {result}")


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
            f"₿ BTC — {headline}\n\n"
            f"Rasio Long/Short akun: {data['ratio']:.3f}\n"
            f"Estimasi akun Long: {data['long_pct']:.1f}%\n"
            f"Estimasi akun Short: {data['short_pct']:.1f}%\n"
            f"{change_line}"
            f"Waktu data: {data['time']}\n\n"
            f"Catatan: {explanation}\n\n"
            "Sumber: OKX — Long/Short Account Ratio"
        )
        card = make_alert_image(data, headline, change, explanation)
        send_telegram_photo(card, message)
        alerts[kind] = now
        sent = True

    state["last_reading"] = {"ratio": data["ratio"], "timestamp": data["timestamp"]}
    state["last_alerts"] = alerts
    STATE.write_text(json.dumps(state, indent=2), encoding="utf-8")
    print(
        f"BTC ratio={data['ratio']:.4f}; estimated_long={data['long_pct']:.2f}%; "
        f"estimated_short={data['short_pct']:.2f}%; signal={kind or 'none'}; alert_sent={sent}"
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Monitor error: {exc}", file=sys.stderr)
        raise
