import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from io import BytesIO
from PIL import Image, ImageDraw, ImageFont
from strategy.telegram_archive import archive_alert_image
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


def fetch_derivatives():
    # Public OKX perpetual-swap market data; no API key required.
    oi_query = urlencode({"instType": "SWAP", "instId": "BTC-USDT-SWAP"})
    oi_payload = get_json(f"https://www.okx.com/api/v5/public/open-interest?{oi_query}")
    oi_rows = oi_payload.get("data", [])
    if not oi_rows:
        raise RuntimeError("OKX returned no BTC swap open-interest data")
    oi_row = oi_rows[0]
    oi_usd = float(oi_row.get("oiUsd") or 0)
    oi_timestamp = int(oi_row.get("ts") or 0)

    funding_query = urlencode({"instId": "BTC-USDT-SWAP"})
    funding_payload = get_json(f"https://www.okx.com/api/v5/public/funding-rate?{funding_query}")
    funding_rows = funding_payload.get("data", [])
    if not funding_rows:
        raise RuntimeError("OKX returned no BTC swap funding-rate data")
    funding_row = funding_rows[0]
    funding_rate = float(funding_row.get("fundingRate") or 0)
    next_funding_rate = float(funding_row.get("nextFundingRate") or funding_rate)
    return {"oi_usd": oi_usd, "oi_timestamp": oi_timestamp,
            "funding_rate": funding_rate, "next_funding_rate": next_funding_rate}


def analyze_market():
    derivatives = fetch_derivatives()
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

    previous_close = candles_15m[-2]["close"]
    price_change_pct = ((price - previous_close) / previous_close * 100) if previous_close else 0
    oi_previous = float(load_state().get("last_reading", {}).get("oi_usd", 0) or 0)
    oi_change_pct = ((derivatives["oi_usd"] - oi_previous) / oi_previous * 100) if oi_previous else None
    if oi_change_pct is not None and oi_change_pct >= 0.5:
        if price_change_pct > 0:
            long_score += 10
        elif price_change_pct < 0:
            short_score += 10

    funding = derivatives["funding_rate"]
    funding_warning = ""
    if funding >= 0.0005:
        funding_warning = "Funding positif tinggi: posisi Long berpotensi padat."
    elif funding <= -0.0005:
        funding_warning = "Funding negatif tinggi: posisi Short berpotensi padat."

    return {
        "price": price, "ema20_15m": ema20_15m, "ema50_15m": ema50_15m,
        "ema20_1h": ema20_1h, "ema50_1h": ema50_1h, "ema200_1h": ema200_1h,
        "rsi": rsi, "volume_ratio": volume_ratio,
        "oi_usd": derivatives["oi_usd"], "oi_change_pct": oi_change_pct,
        "funding_rate": funding, "next_funding_rate": derivatives["next_funding_rate"],
        "funding_warning": funding_warning,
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

    # Keep a timestamped copy in the runner workspace; workflow uploads it as an artifact.
    archive_alert_image(image, directory=os.getenv("TELEGRAM_ARCHIVE_DIR", "telegram-archive"),
                        label="btc-long-short-alert")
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



def fetch_signal_snapshot():
    """Capture Binance BTC price, MRD and 24h 8R at the alert decision time."""
    def binance(path):
        req = Request("https://fapi.binance.com" + path,
                      headers={"User-Agent": "BTC-Market-Intelligence/1.0"})
        with urlopen(req, timeout=12) as response:
            return json.loads(response.read().decode("utf-8"))

    ticker, oi_rows, premium, k15, k1h = (
        binance("/fapi/v1/ticker/24hr?symbol=BTCUSDT"),
        binance("/futures/data/openInterestHist?symbol=BTCUSDT&period=1h&limit=25"),
        binance("/fapi/v1/premiumIndex?symbol=BTCUSDT"),
        binance("/fapi/v1/klines?symbol=BTCUSDT&interval=15m&limit=100"),
        binance("/fapi/v1/klines?symbol=BTCUSDT&interval=1h&limit=260"),
    )
    price = float(ticker["lastPrice"])
    price_change = float(ticker["priceChangePercent"])
    oi_rows = sorted(oi_rows, key=lambda row: int(row["timestamp"]))
    if len(oi_rows) < 24 or int(oi_rows[-1]["timestamp"]) - int(oi_rows[0]["timestamp"]) < 23 * 60 * 60 * 1000:
        raise RuntimeError("Binance OI history is shorter than 24h")
    oi_first, oi_last = float(oi_rows[0]["sumOpenInterest"]), float(oi_rows[-1]["sumOpenInterest"])
    oi_change = (oi_last - oi_first) / oi_first * 100 if oi_first else 0.0
    funding = float(premium["lastFundingRate"])

    def regime(rows, timeframe):
        now_ms = int(time.time() * 1000)
        closed = [row for row in rows if int(row[6]) < now_ms]
        closes = [float(row[4]) for row in closed]
        if len(closes) < (201 if timeframe == "1h" else 51):
            raise RuntimeError("Not enough closed Binance candles for " + timeframe)
        e20, e50 = ema(closes, 20), ema(closes, 50)
        e200 = ema(closes, 200) if timeframe == "1h" else None
        rsi_value, close = calculate_rsi(closes), closes[-1]
        if close > e20 > e50 and rsi_value >= 50:
            strong = (e50 > e200 and close > e200 and rsi_value >= 55) if timeframe == "1h" else rsi_value >= 60
            return "bullish", "Bullish kuat" if strong else "Bullish ringan"
        if close < e20 < e50 and rsi_value <= 50:
            strong = (e50 < e200 and close < e200 and rsi_value <= 45) if timeframe == "1h" else rsi_value <= 40
            return "bearish", "Bearish kuat" if strong else "Bearish ringan"
        return "sideways", "Sideways"

    r15, r1h = regime(k15, "15m"), regime(k1h, "1h")
    mrd = r15[1] + " / " + r1h[1]
    if r15[0] == r1h[0]:
        mrd = r15[1] if r15[1] == r1h[1] else r15[1] + " / " + r1h[1]
    p_dir = "up" if price_change > 0 else "down" if price_change < 0 else "flat"
    oi_dir = "up" if oi_change > 0.01 else "down" if oi_change < -0.01 else "flat"
    f_dir = "positive" if funding > 0 else "negative" if funding < 0 else "neutral"
    rule_map = {
        ("up", "up", "positive"): 1, ("up", "up", "negative"): 2,
        ("up", "down", "positive"): 3, ("up", "down", "negative"): 4,
        ("down", "down", "negative"): 5, ("down", "down", "positive"): 6,
        ("down", "up", "negative"): 7, ("down", "up", "positive"): 8,
    }
    rule = rule_map.get((p_dir, oi_dir, f_dir))
    return {"btc_price_snapshot": price, "mrd": mrd,
            "rule_8r": "Rule #" + str(rule) if rule else "Netral",
            "price24h_pct": price_change, "oi24h_pct": oi_change,
            "funding_rate": funding}



def main():
    data = fetch()
    market = analyze_market()
    state = load_state()
    previous = state.get("last_reading") or {}
    old_ratio = float(previous.get("ratio", 0) or 0)
    change = ((data["ratio"] - old_ratio) / old_ratio * 100) if old_ratio else None

    cooldown = env_int("ALERT_COOLDOWN_MINUTES", 30)
    now = int(time.time())

    # Long/Short ratio is positioning context, not a standalone directional trigger.
    long_crowded = data["ratio"] >= env_float("LONG_RATIO_THRESHOLD", 2.0)
    short_crowded = data["ratio"] <= env_float("SHORT_RATIO_THRESHOLD", 0.5)

    kind = headline = explanation = None
    score_gap = market["long_score"] - market["short_score"]
    if market["long_score"] >= 35 and score_gap >= 10:
        kind, headline = "LONG_CONFIRMED", "LONG TERKONFIRMASI"
        explanation = "Tren EMA, RSI, dan/atau volume mendukung arah naik."
    elif market["short_score"] >= 35 and score_gap <= -10:
        kind, headline = "SHORT_CONFIRMED", "SHORT TERKONFIRMASI"
        explanation = "Tren EMA, RSI, dan/atau volume mendukung arah turun."

    crowding_note = ""
    if kind == "LONG_CONFIRMED" and long_crowded:
        crowding_note = "PERHATIAN: posisi akun Long sangat padat; risiko long squeeze meningkat."
    elif kind == "SHORT_CONFIRMED" and short_crowded:
        crowding_note = "PERHATIAN: posisi akun Short sangat padat; risiko short squeeze meningkat."

    signal_snapshot = None
    if kind:
        try:
            signal_snapshot = fetch_signal_snapshot()
        except Exception as snapshot_error:
            print(f"Signal snapshot unavailable: {snapshot_error}", file=sys.stderr)

    alerts = state.get("last_alerts") or {}
    sent = False
    if kind and now - int(alerts.get(kind, 0)) >= cooldown * 60:
        change_line = f"Perubahan rasio: {change:+.1f}%\n" if change is not None else ""
        message = (
            f"₿ BTC — {headline}\n\n"
            f"Skor tahap 1: LONG {market['long_score']}/55 | SHORT {market['short_score']}/55\n"
            f"Harga BTC: {market['price']:,.2f} USDT\n"
            f"EMA 15m: 20={market['ema20_15m']:,.2f} | 50={market['ema50_15m']:,.2f}\n"
            f"EMA 1h: 20={market['ema20_1h']:,.2f} | 50={market['ema50_1h']:,.2f} | 200={market['ema200_1h']:,.2f}\n"
            f"RSI 15m: {market['rsi']:.1f}\n"
            f"Volume 15m: {market['volume_ratio']:.2f}x rata-rata 20 candle\n"
            f"Open Interest BTC swap: {market['oi_usd']:,.0f} USD"
            f" ({market['oi_change_pct']:+.2f}% sejak pembacaan tersimpan)\n"
            f"Funding Rate: {market['funding_rate'] * 100:.4f}%"
            f" | Prediksi berikutnya: {market['next_funding_rate'] * 100:.4f}%\n"
            f"Rasio Long/Short akun: {data['ratio']:.3f} "
            f"(Long {data['long_pct']:.1f}% / Short {data['short_pct']:.1f}%)\n"
            f"{change_line}"
            f"Waktu candle: {market['market_time']}\n\n"
            f"Alasan: {explanation}\n"
            f"{crowding_note + chr(10) if crowding_note else ''}"
            f"{market['funding_warning'] + chr(10) if market['funding_warning'] else ''}"
            "Catatan: skor tahap 2 mencakup EMA, RSI, volume, dan perubahan OI. Funding dipakai sebagai peringatan kepadatan posisi.\n"
            "Sumber: OKX"
        )
        card = make_alert_image(data, headline, change, explanation)
        send_telegram_photo(card, message)
        alerts[kind] = now
        sent = True

    state["last_reading"] = {
        "ratio": data["ratio"], "timestamp": data["timestamp"],
        "oi_usd": market["oi_usd"], "price": market["price"],
    }
    state["last_alerts"] = alerts
    STATE.write_text(json.dumps(state, indent=2), encoding="utf-8")
    print(
        f"BTC ratio={data['ratio']:.4f}; price={market['price']:.2f}; "
        f"RSI={market['rsi']:.2f}; volume_ratio={market['volume_ratio']:.2f}; "
        f"OI_USD={market['oi_usd']:.0f}; OI_change={market['oi_change_pct']}; "
        f"funding={market['funding_rate']}; "
        f"long_score={market['long_score']}; short_score={market['short_score']}; "
        f"signal={kind or 'none'}; alert_sent={sent}; "
        f"btc_price_snapshot={signal_snapshot['btc_price_snapshot']:.2f}; "
        f"mrd={signal_snapshot['mrd']}; rule_8r={signal_snapshot['rule_8r']}"
        if signal_snapshot else
        f"signal={kind or 'none'}; alert_sent={sent}; btc_price_snapshot=unavailable; mrd=unavailable; rule_8r=unavailable"
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Monitor error: {exc}", file=sys.stderr)
        raise
