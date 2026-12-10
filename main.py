import base64
import io
import json
import math
import ssl
import struct
import threading
import time
import urllib.request
import wave
import flet as ft

try:
    import flet_audio as fta
except Exception:
    fta = None


# ==========================================
# 0. HELPER KOMPATIBILITAS & GENERATOR SUARA
# ==========================================
def make_border(width: int, color: str):
    if hasattr(ft, "Border") and hasattr(ft.Border, "all"):
        return ft.Border.all(width, color)
    if hasattr(ft, "border") and hasattr(ft.border, "all"):
        return ft.border.all(width, color)
    return None


def make_padding(left: int = 0, right: int = 0, top: int = 0, bottom: int = 0):
    if hasattr(ft, "Padding") and hasattr(ft.Padding, "only"):
        return ft.Padding.only(left=left, right=right, top=top, bottom=bottom)
    if hasattr(ft, "padding") and hasattr(ft.padding, "only"):
        return ft.padding.only(left=left, right=right, top=top, bottom=bottom)
    return 16


def generate_alert_wav_uri() -> str:
    sample_rate = 22050
    tones = [(880.0, 0.18), (0.0, 0.06), (1174.66, 0.28)]
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        for freq, dur in tones:
            n_samples = int(sample_rate * dur)
            for i in range(n_samples):
                if freq == 0.0:
                    val = 0
                else:
                    fade = min(1.0, i / 400.0, (n_samples - i) / 600.0)
                    val = int(28000 * fade * math.sin(2 * math.pi * freq * i / sample_rate))
                wf.writeframes(struct.pack("<h", val))
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:audio/wav;base64,{b64}"


ALERT_WAV_URI = generate_alert_wav_uri()


# ==========================================
# 1. PENGAMBIL DATA HARGA LIVE
# ==========================================
def fetch_ohlc(symbol: str, interval: str = "15m", range_str: str = "5d"):
    ticker_map = {
        "XAUUSD": "GC=F",
        "BTCUSD": "BTC-USD",
        "EURUSD": "EURUSD=X",
        "GBPUSD": "GBPUSD=X",
    }
    ticker = ticker_map.get(symbol.upper(), symbol)
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?interval={interval}&range={range_str}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})

    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    with urllib.request.urlopen(req, timeout=12, context=ctx) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    result = data["chart"]["result"][0]
    quote = result["indicators"]["quote"][0]
    candles = []
    for o, h, l, c in zip(quote["open"], quote["high"], quote["low"], quote["close"]):
        if None not in (o, h, l, c):
            candles.append({
                "open": float(o),
                "high": float(h),
                "low": float(l),
                "close": float(c),
            })
    return candles


# ==========================================
# 2. PERHITUNGAN EMA 34, EMA 89 & ATR 14
# ==========================================
def calc_ema(values: list, period: int) -> list:
    ema = [values[0]]
    k = 2 / (period + 1)
    for price in values[1:]:
        ema.append(price * k + ema[-1] * (1 - k))
    return ema


def calc_atr(candles: list, period: int = 14) -> list:
    trs = []
    for i in range(len(candles)):
        h = candles[i]["high"]
        l = candles[i]["low"]
        if i == 0:
            tr = h - l
        else:
            prev_c = candles[i - 1]["close"]
            tr = max(h - l, abs(h - prev_c), abs(l - prev_c))
        trs.append(tr)

    atr = [sum(trs[:period]) / period]
    for tr in trs[period:]:
        atr.append((atr[-1] * (period - 1) + tr) / period)
    return [atr[0]] * (period - 1) + atr


# ==========================================
# 3. ENGINE EVALUASI 3 POIN & RENCANA EKSEKUSI
# ==========================================
def analyze_market(candles: list, tf_label: str, digits: int = 2):
    if len(candles) < 100:
        return {
            "is_valid_signal": False,
            "title": "DATA KURANG",
            "color": ft.Colors.RED_400,
            "kapan": "-",
            "harga_entry": "-",
            "harga_sl": "-",
            "harga_tp": "-",
            "poin1": "Data candle tidak cukup untuk menghitung EMA 89.",
            "poin2": "-",
            "poin3": "-",
        }

    closes = [c["close"] for c in candles]
    ema34 = calc_ema(closes, 34)
    ema89 = calc_ema(closes, 89)
    atr14 = calc_atr(candles, 14)

    sig = candles[-2]
    prev = candles[-3]
    curr_open = candles[-1]["open"]
    curr_price = candles[-1]["close"]

    e34_now, e34_prev = ema34[-2], ema34[-5]
    e89_now, e89_prev = ema89[-2], ema89[-5]
    atr_val = atr14[-2]
    sl_dist = 1.5 * atr_val

    slope34 = e34_now - e34_prev
    slope89 = e89_now - e89_prev
    ema_gap = abs(e34_now - e89_now)

    if ema_gap < (0.35 * atr_val):
        return {
            "is_valid_signal": False,
            "title": "NO-TRADE ZONE (SIDEWAYS)",
            "color": ft.Colors.ORANGE_400,
            "kapan": "JANGAN ENTRY — Pasar sedang sideways / garis EMA melilit.",
            "harga_entry": f"Harga Saat Ini: {round(curr_price, digits)} (Tahan Posisi)",
            "harga_sl": "-",
            "harga_tp": "-",
            "poin1": f"Jarak EMA 34 & EMA 89 menyempit ({round(ema_gap, digits)} < {round(0.35 * atr_val, digits)}).",
            "poin2": "Menunggu jarak kedua garis EMA melebar tegas.",
            "poin3": f"ATR(14): {round(atr_val, digits)} | Jarak SL Standar: {round(sl_dist, digits)}",
        }

    is_bullish = (sig["close"] > e34_now) and (e34_now > e89_now) and (slope34 > 0) and (slope89 > 0)
    is_bearish = (sig["close"] < e34_now) and (e34_now < e89_now) and (slope34 < 0) and (slope89 < 0)

    if not is_bullish and not is_bearish:
        return {
            "is_valid_signal": False,
            "title": "NO-TRADE ZONE (BELUM SELARAS)",
            "color": ft.Colors.ORANGE_400,
            "kapan": "JANGAN ENTRY — Arah harga, EMA 34, dan EMA 89 belum searah.",
            "harga_entry": f"Harga Saat Ini: {round(curr_price, digits)} (Tunggu Tren)",
            "harga_sl": "-",
            "harga_tp": "-",
            "poin1": f"Close: {round(sig['close'], digits)} | EMA 34: {round(e34_now, digits)} | EMA 89: {round(e89_now, digits)}.",
            "poin2": "Hindari FOMO sebelum kemiringan EMA 34 & 89 searah.",
            "poin3": f"ATR(14): {round(atr_val, digits)} | Jarak SL Standar: {round(sl_dist, digits)}",
        }

    if is_bullish and sig["close"] < e89_now:
        return {
            "is_valid_signal": False,
            "title": "SINYAL BATAL (TEMBUS EMA 89)",
            "color": ft.Colors.RED_400,
            "kapan": "DILARANG BUY — Momentum bullish rusak.",
            "harga_entry": "Dibatalkan",
            "harga_sl": "-",
            "harga_tp": "-",
            "poin1": "Struktur awal Bullish gagal bertahan.",
            "poin2": "Pullback jebol ke bawah EMA 89.",
            "poin3": f"Candle tutup penuh di bawah EMA 89 ({round(e89_now, digits)}).",
        }

    if is_bearish and sig["close"] > e89_now:
        return {
            "is_valid_signal": False,
            "title": "SINYAL BATAL (TEMBUS EMA 89)",
            "color": ft.Colors.RED_400,
            "kapan": "DILARANG SELL — Momentum bearish rusak.",
            "harga_entry": "Dibatalkan",
            "harga_sl": "-",
            "harga_tp": "-",
            "poin1": "Struktur awal Bearish gagal bertahan.",
            "poin2": "Pullback jebol ke atas EMA 89.",
            "poin3": f"Candle tutup penuh di atas EMA 89 ({round(e89_now, digits)}).",
        }

    if is_bullish:
        touched_zone = (sig["low"] <= e34_now and sig["low"] >= e89_now) or (prev["low"] <= e34_now and prev["low"] >= e89_now)
        body = abs(sig["close"] - sig["open"])
        lower_wick = min(sig["open"], sig["close"]) - sig["low"]
        is_rejection = (sig["close"] > e34_now) and (sig["close"] > sig["open"] or lower_wick > body)

        if touched_zone and is_rejection:
            entry = curr_open
            sl = round(min(sig["low"] - sl_dist, e89_now - (0.2 * atr_val)), digits)
            d = abs(entry - sl)
            tp1 = round(entry + (1.5 * d), digits)
            tp2 = round(entry + (2.5 * d), digits)

            return {
                "is_valid_signal": True,
                "title": "VALID BUY SEKARANG!",
                "color": ft.Colors.GREEN_400,
                "kapan": f"SEKARANG (Pembukaan candle {tf_label} berjalan setelah rejection valid).",
                "harga_entry": f"BUY di {round(entry, digits)} (Running: {round(curr_price, digits)})",
                "harga_sl": f"{sl} (Jarak {round(d, digits)} poin)",
                "harga_tp": f"TP 1: {tp1} (Geser BEP)\nTP 2: {tp2} (Atau close jika tembus EMA 34)",
                "poin1": f"Bullish Kuat: Harga > EMA 34 ({round(e34_now, digits)}) > EMA 89 ({round(e89_now, digits)}).",
                "poin2": "Pullback menyentuh zona EMA 34–89 & candle rejection tutup di atas EMA 34.",
                "poin3": f"ATR(14): {round(atr_val, digits)} | 1.5x ATR: {round(sl_dist, digits)} | Batas EMA 89: {round(e89_now, digits)}",
            }
        else:
            est_entry = round(e34_now, digits)
            est_sl = round(min(e34_now - sl_dist, e89_now - (0.2 * atr_val)), digits)
            est_d = abs(est_entry - est_sl)
            est_tp1 = round(est_entry + (1.5 * est_d), digits)
            est_tp2 = round(est_entry + (2.5 * est_d), digits)

            return {
                "is_valid_signal": False,
                "title": "TREN BULLISH — TUNGGU PULLBACK",
                "color": ft.Colors.CYAN_400,
                "kapan": f"Tunggu harga turun menyentuh area EMA 34–89, lalu tutup 1 candle rejection di atas EMA 34 ({tf_label}).",
                "harga_entry": f"Area BUY: {round(e89_now, digits)} – {est_entry} (Fokus EMA 34)",
                "harga_sl": f"Estimasi SL: {est_sl}",
                "harga_tp": f"Est. TP 1: {est_tp1} | Est. TP 2: {est_tp2}",
                "poin1": f"Momentum Bullish valid: EMA 34 ({round(e34_now, digits)}) > EMA 89 ({round(e89_now, digits)}).",
                "poin2": f"Harga sekarang ({round(curr_price, digits)}) masih di atas zona pullback atau belum ada rejection.",
                "poin3": f"ATR(14): {round(atr_val, digits)} | Jarak SL (1.5x ATR): {round(sl_dist, digits)}",
            }

    if is_bearish:
        touched_zone = (sig["high"] >= e34_now and sig["high"] <= e89_now) or (prev["high"] >= e34_now and prev["high"] <= e89_now)
        body = abs(sig["close"] - sig["open"])
        upper_wick = sig["high"] - max(sig["open"], sig["close"])
        is_rejection = (sig["close"] < e34_now) and (sig["close"] < sig["open"] or upper_wick > body)

        if touched_zone and is_rejection:
            entry = curr_open
            sl = round(max(sig["high"] + sl_dist, e89_now + (0.2 * atr_val)), digits)
            d = abs(sl - entry)
            tp1 = round(entry - (1.5 * d), digits)
            tp2 = round(entry - (2.5 * d), digits)

            return {
                "is_valid_signal": True,
                "title": "VALID SELL SEKARANG!",
                "color": ft.Colors.RED_400,
                "kapan": f"SEKARANG (Pembukaan candle {tf_label} berjalan setelah rejection valid).",
                "harga_entry": f"SELL di {round(entry, digits)} (Running: {round(curr_price, digits)})",
                "harga_sl": f"{sl} (Jarak {round(d, digits)} poin)",
                "harga_tp": f"TP 1: {tp1} (Geser BEP)\nTP 2: {tp2} (Atau close jika tembus EMA 34)",
                "poin1": f"Bearish Kuat: Harga < EMA 34 ({round(e34_now, digits)}) < EMA 89 ({round(e89_now, digits)}).",
                "poin2": "Pullback menyentuh zona EMA 34–89 & candle rejection tutup di bawah EMA 34.",
                "poin3": f"ATR(14): {round(atr_val, digits)} | 1.5x ATR: {round(sl_dist, digits)} | Batas EMA 89: {round(e89_now, digits)}",
            }
        else:
            est_entry = round(e34_now, digits)
            est_sl = round(max(e34_now + sl_dist, e89_now + (0.2 * atr_val)), digits)
            est_d = abs(est_sl - est_entry)
            est_tp1 = round(est_entry - (1.5 * est_d), digits)
            est_tp2 = round(est_entry - (2.5 * est_d), digits)

            return {
                "is_valid_signal": False,
                "title": "TREN BEARISH — TUNGGU PULLBACK",
                "color": ft.Colors.CYAN_400,
                "kapan": f"Tunggu harga naik menyentuh area EMA 34–89, lalu tutup 1 candle rejection di bawah EMA 34 ({tf_label}).",
                "harga_entry": f"Area SELL: {est_entry} – {round(e89_now, digits)} (Fokus EMA 34)",
                "harga_sl": f"Estimasi SL: {est_sl}",
                "harga_tp": f"Est. TP 1: {est_tp1} | Est. TP 2: {est_tp2}",
                "poin1": f"Momentum Bearish valid: EMA 34 ({round(e34_now, digits)}) < EMA 89 ({round(e89_now, digits)}).",
                "poin2": f"Harga sekarang ({round(curr_price, digits)}) belum naik ke zona pullback atau belum ada rejection.",
                "poin3": f"ATR(14): {round(atr_val, digits)} | Jarak SL (1.5x ATR): {round(sl_dist, digits)}",
            }


# ==========================================
# 4. TAMPILAN ANTARMUKA TENGAH (MOBILE)
# ==========================================
def main(page: ft.Page):
    page.title = "Sniper EMA 34/89 + ATR"
    page.theme_mode = ft.ThemeMode.DARK
    page.bgcolor = "#0F172A"
    page.padding = 0
    page.horizontal_alignment = ft.CrossAxisAlignment.CENTER
    page.scroll = ft.ScrollMode.AUTO

    audio_player = None
    if fta is not None:
        try:
            audio_player = fta.Audio(src=ALERT_WAV_URI, autoplay=False)
            if hasattr(page, "services"):
                page.services.append(audio_player)
            else:
                page.overlay.append(audio_player)
        except Exception:
            audio_player = None

    def trigger_sound(e=None):
        if audio_player is not None:
            try:
                res = audio_player.play()
                if hasattr(res, "__await__"):
                    page.run_task(lambda: res)
            except Exception:
                pass

    pair_dd = ft.Dropdown(
        label="Pair",
        value="XAUUSD",
        options=[
            ft.dropdown.Option("XAUUSD"),
            ft.dropdown.Option("BTCUSD"),
            ft.dropdown.Option("EURUSD"),
            ft.dropdown.Option("GBPUSD"),
        ],
        expand=True,
    )

    tf_dd = ft.Dropdown(
        label="Timeframe",
        value="15m",
        options=[
            ft.dropdown.Option("5m", "M5 Scalping"),
            ft.dropdown.Option("15m", "M15 Scalping"),
            ft.dropdown.Option("30m", "M30 Intraday"),
            ft.dropdown.Option("1h", "H1 Swing"),
            ft.dropdown.Option("4h", "H4 Swing"),
        ],
        expand=True,
    )

    status_title = ft.Text(
        "SIAP ANALISIS",
        size=18,
        weight=ft.FontWeight.BOLD,
        color=ft.Colors.WHITE,
        text_align=ft.TextAlign.CENTER,
    )
    sound_badge = ft.Text(
        "Suara Siaga: Aktif (Berbunyi saat BUY/SELL valid)",
        size=11,
        color=ft.Colors.GREY_400,
        text_align=ft.TextAlign.CENTER,
    )

    kapan_text = ft.Text("-", size=13, color=ft.Colors.WHITE, text_align=ft.TextAlign.CENTER)
    entry_text = ft.Text("-", size=14, weight=ft.FontWeight.BOLD, color=ft.Colors.AMBER_300, text_align=ft.TextAlign.CENTER)
    sl_text = ft.Text("-", size=13, weight=ft.FontWeight.W_600, color=ft.Colors.RED_300, text_align=ft.TextAlign.CENTER)
    tp_text = ft.Text("-", size=13, weight=ft.FontWeight.W_600, color=ft.Colors.GREEN_300, text_align=ft.TextAlign.CENTER)

    poin1_text = ft.Text("-", size=12, color=ft.Colors.GREY_300, text_align=ft.TextAlign.CENTER)
    poin2_text = ft.Text("-", size=12, color=ft.Colors.GREY_300, text_align=ft.TextAlign.CENTER)
    poin3_text = ft.Text("-", size=12, color=ft.Colors.GREY_300, text_align=ft.TextAlign.CENTER)
    loader = ft.ProgressBar(visible=False, color=ft.Colors.AMBER_400)

    def run_scan(e=None):
        loader.visible = True
        status_title.value = "MENGAMBIL DATA MARKET..."
        status_title.color = ft.Colors.WHITE
        try:
            page.update()
        except Exception:
            return

        try:
            sym = pair_dd.value
            tf = tf_dd.value
            tf_names = {"5m": "M5", "15m": "M15", "30m": "M30", "1h": "H1", "4h": "H4"}
            range_map = {"5m": "5d", "15m": "5d", "30m": "1mo", "1h": "1mo", "4h": "3mo"}
            digits = 5 if sym in ("EURUSD", "GBPUSD") else 2

            candles = fetch_ohlc(sym, interval=tf, range_str=range_map[tf])
            res = analyze_market(candles, tf_label=tf_names.get(tf, tf), digits=digits)

            status_title.value = res["title"]
            status_title.color = res["color"]
            kapan_text.value = res["kapan"]
            entry_text.value = res["harga_entry"]
            sl_text.value = res["harga_sl"]
            tp_text.value = res["harga_tp"]
            poin1_text.value = res["poin1"]
            poin2_text.value = res["poin2"]
            poin3_text.value = res["poin3"]

            if res.get("is_valid_signal"):
                sound_badge.value = "ALARM AKTIF! Sinyal Valid Terdeteksi!"
                sound_badge.color = ft.Colors.GREEN_300
                trigger_sound()
            else:
                sound_badge.value = "Suara Siaga: Aktif (Berbunyi saat BUY/SELL valid)"
                sound_badge.color = ft.Colors.GREY_400

        except Exception as err:
            status_title.value = "GAGAL AMBIL DATA"
            status_title.color = ft.Colors.RED_400
            kapan_text.value = f"Pastikan internet HP aktif. Detail: {err}"
            entry_text.value = "-"
            sl_text.value = "-"
            tp_text.value = "-"
        finally:
            loader.visible = False
            try:
                page.update()
            except Exception:
                pass

    radar_state = {"active": False}

    def radar_worker():
        while radar_state["active"]:
            time.sleep(30)
            if radar_state["active"]:
                run_scan()

    def toggle_radar(e):
        radar_state["active"] = e.control.value
        if radar_state["active"]:
            run_scan()
            threading.Thread(target=radar_worker, daemon=True).start()

    radar_switch = ft.Switch(label="Auto-Radar 30d", value=False, on_change=toggle_radar)

    ButtonCls = getattr(ft, "Button", None) or getattr(ft, "ElevatedButton")
    OutlinedBtnCls = getattr(ft, "OutlinedButton", None) or getattr(ft, "TextButton", None) or ButtonCls

    scan_btn = ButtonCls(
        "CEK SINYAL VALID (3 POIN)",
        icon=getattr(ft.Icons, "RADAR", None),
        on_click=run_scan,
        bgcolor=ft.Colors.AMBER_500,
        color=ft.Colors.BLACK,
        height=48,
        expand=True,
    )

    test_sound_btn = OutlinedBtnCls(
        "Tes Bunyi",
        icon=getattr(ft.Icons, "VOLUME_UP", None),
        on_click=trigger_sound,
        height=40,
    )

    execution_card = ft.Container(
        bgcolor="#1E293B",
        border=make_border(1, "#334155"),
        border_radius=14,
        padding=14,
        content=ft.Column(
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=6,
            controls=[
                status_title,
                sound_badge,
                ft.Divider(color="#334155"),
                ft.Text("KAPAN ENTRY", weight=ft.FontWeight.BOLD, color=ft.Colors.AMBER_400, size=12),
                kapan_text,
                ft.Container(height=2),
                ft.Text("HARGA ENTRY", weight=ft.FontWeight.BOLD, color=ft.Colors.AMBER_400, size=12),
                entry_text,
                ft.Container(height=2),
                ft.Text("STOP LOSS (SL)", weight=ft.FontWeight.BOLD, color=ft.Colors.RED_400, size=12),
                sl_text,
                ft.Container(height=2),
                ft.Text("TAKE PROFIT (TP)", weight=ft.FontWeight.BOLD, color=ft.Colors.GREEN_400, size=12),
                tp_text,
            ],
        ),
    )

    detail_card = ft.Container(
        bgcolor="#1E293B",
        border_radius=14,
        padding=14,
        content=ft.Column(
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=4,
            controls=[
                ft.Text("DETAIL FILTER 3 POIN", weight=ft.FontWeight.BOLD, color=ft.Colors.WHITE, size=13),
                ft.Divider(color="#334155"),
                ft.Text("Poin 1: Arah Momentum & Anti-Sideways", weight=ft.FontWeight.BOLD, color=ft.Colors.AMBER_300, size=12),
                poin1_text,
                ft.Container(height=4),
                ft.Text("Poin 2: Pullback & Candle Rejection", weight=ft.FontWeight.BOLD, color=ft.Colors.AMBER_300, size=12),
                poin2_text,
                ft.Container(height=4),
                ft.Text("Poin 3: ATR(14) & Batas EMA 89", weight=ft.FontWeight.BOLD, color=ft.Colors.AMBER_300, size=12),
                poin3_text,
            ],
        ),
    )

    main_container = ft.Container(
        width=420,
        padding=make_padding(left=16, right=16, top=12, bottom=24),
        content=ft.Column(
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=10,
            controls=[
                ft.Text(
                    "Sniper EMA 34/89 + ATR(14)",
                    size=21,
                    weight=ft.FontWeight.BOLD,
                    color=ft.Colors.AMBER_400,
                    text_align=ft.TextAlign.CENTER,
                ),
                ft.Text(
                    "Filter Objektif 3 Poin Anti-FOMO",
                    size=12,
                    color=ft.Colors.GREY_400,
                    text_align=ft.TextAlign.CENTER,
                ),
                ft.Row([pair_dd, tf_dd], spacing=10, alignment=ft.MainAxisAlignment.CENTER),
                ft.Row([scan_btn], alignment=ft.MainAxisAlignment.CENTER),
                ft.Row(
                    [radar_switch, test_sound_btn],
                    alignment=ft.MainAxisAlignment.SPACE_EVENLY,
                ),
                loader,
                execution_card,
                detail_card,
            ],
        ),
    )

    page.add(ft.SafeArea(main_container))


if hasattr(ft, "run"):
    ft.run(main)
else:
    ft.app(target=main)
