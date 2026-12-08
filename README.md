# BTC-Market-Intelligence

Telegram bot alert rasio Long/Short Bitcoin (BTCUSDT).

## Fitur
- Mengambil rasio global long/short akun BTCUSDT dari endpoint data publik Bybit linear USDT perpetual.
- Memeriksa data terbaru setiap 5 menit melalui GitHub Actions.
- Mengirim Telegram hanya saat rasio sangat berat ke satu sisi atau berubah tajam.
- Menyimpan status alert dalam GitHub Actions cache untuk mengurangi notifikasi berulang.

## Aturan default
- Long dominan: rasio >= 2.0
- Short dominan: rasio <= 0.5
- Perubahan tajam: perubahan >= 25% dari pembacaan sebelumnya
- Cooldown alert sejenis: 30 menit

Nilai dapat diubah melalui Actions Variables: LONG_RATIO_THRESHOLD, SHORT_RATIO_THRESHOLD, CHANGE_THRESHOLD_PCT, ALERT_COOLDOWN_MINUTES.

## Setup Telegram
Buka **Settings → Secrets and variables → Actions**, lalu tambahkan repository secrets:
- TELEGRAM_BOT_TOKEN — token bot dari BotFather
- TELEGRAM_CHAT_ID — ID chat pribadi atau grup tujuan

Lalu buka tab **Actions** dan aktifkan workflow jika diminta. Workflow berjalan otomatis setiap 5 menit; jalankan manual melalui **BTC Long/Short Monitor → Run workflow**.

Tidak memerlukan Binance API key. Data berasal dari endpoint publik Bybit:
`/v5/market/account-ratio?category=linear&symbol=BTCUSDT&period=5min&limit=2`

Rasio ini membandingkan jumlah akun net-long dengan akun net-short, bukan ukuran posisi dan bukan identifikasi trader individual.

## Menjalankan lokal
Python 3.12+; library standar Python saja.

```bash
export TELEGRAM_BOT_TOKEN="..."
export TELEGRAM_CHAT_ID="..."
python main.py
```

Ini adalah alat pemantauan, bukan sistem trading otomatis atau nasihat investasi.
