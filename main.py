import json
import ssl
import urllib.request
import flet as ft


# ==========================================
# 1. PENGAMBIL DATA HARGA LIVE (KOMPATIBEL ANDROID)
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
    opens = quote["open"]
    highs = quote["high"]
    lows = quote["low"]
    closes = quote["close"]

    candles = []
    for o, h, l, c in zip(opens, highs, lows, closes):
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
# 3. ENGINE EVALUASI 3 POIN ATURAN SISTEM
# ==========================================
def analyze_market(candles: list, digits: int = 2):
    if len(candles) < 100:
        return {
            "title": "DATA KURANG",
            "color": ft.Colors.RED_400,
            "poin1": "Data candle tidak cukup untuk menghitung EMA 89.",
            "poin2": "-",
            "poin3": "-",
        }

    closes = [c["close"] for c in candles]
    ema34 = calc_ema(closes, 34)
    ema89 = calc_ema(closes, 89)
    atr14 = calc_atr(candles, 14)

    # Index -2 = candle terakhir yang baru tertutup sempurna (candle sinyal)
    # Index -1 = candle berjalan yang baru terbuka (titik entry)
    sig = candles[-2]
    prev = candles[-3]
    curr_open = candles[-1]["open"]

    e34_now, e34_prev = ema34[-2], ema34[-5]
    e89_now, e89_prev = ema89[-2], ema89[-5]
    atr_val = atr14[-2]

    # --- POIN 1: ARAH MOMENTUM & FILTER ANTI-SIDEWAYS ---
    slope34 = e34_now - e34_prev
    slope89 = e89_now - e89_prev
    ema_gap = abs(e34_now - e89_now)

    if ema_gap < (0.35 * atr_val):
        return {
            "title": "NO-TRADE ZONE (SIDEWAYS)",
            "color": ft.Colors.ORANGE_400,
            "poin1": f"Jarak EMA 34 & EMA 89 menyempit/melilit ({round(ema_gap, digits)} < {round(0.35 * atr_val, digits)}). Dilarang masuk pasar.",
            "poin2": "Menunggu jarak kedua garis EMA melebar tegas.",
            "poin3": f"ATR(14): {round(atr_val, digits)} | Status: Tidak ada posisi.",
        }

    is_bullish = (sig["close"] > e34_now) and (e34_now > e89_now) and (slope34 > 0) and (slope89 > 0)
    is_bearish = (sig["close"] < e34_now) and (e34_now < e89_now) and (slope34 < 0) and (slope89 < 0)

    if not is_bullish and not is_bearish:
        return {
            "title": "NO-TRADE ZONE (ARAH BELUM SELARAS)",
            "color": ft.Colors.ORANGE_400,
            "poin1": f"Harga ({round(sig['close'], digits)}), EMA 34 ({round(e34_now, digits)}), dan EMA 89 ({round(e89_now, digits)}) belum searah.",
            "poin2": "Jangan FOMO. Tunggu arah tren & kemiringan EMA jelas.",
            "poin3": f"ATR(14): {round(atr_val, digits)} | Status: Menunggu.",
        }

    # --- POIN 3: ATURAN SINYAL BATAL (TEMBUS EMA 89) ---
    if is_bullish and sig["close"] < e89_now:
        return {
            "title": "SINYAL BATAL (TEMBUS EMA 89)",
            "color": ft.Colors.RED_400,
            "poin1": "Struktur awal Bullish, namun momentum rusak.",
            "poin2": "Pullback gagal bertahan di zona EMA 34–89.",
            "poin3": f"Candle tutup penuh di bawah EMA 89 ({round(e89_now, digits)}). Dilarang BUY!",
        }

    if is_bearish and sig["close"] > e89_now:
        return {
            "title": "SINYAL BATAL (TEMBUS EMA 89)",
            "color": ft.Colors.RED_400,
            "poin1": "Struktur awal Bearish, namun momentum rusak.",
            "poin2": "Pullback gagal bertahan di zona EMA 34–89.",
            "poin3": f"Candle tutup penuh di atas EMA 89 ({round(e89_now, digits)}). Dilarang SELL!",
        }

    # --- POIN 2 & POIN 3: PULLBACK ENTRY + ATR SL & TP ---
    sl_dist = 1.5 * atr_val

    if is_bullish:
        touched_zone = (sig["low"] <= e34_now and sig["low"] >= e89_now) or (prev["low"] <= e34_now and prev["low"] >= e89_now)
        body = abs(sig["close"] - sig["open"])
        lower_wick = min(sig["open"], sig["close"]) - sig["low"]
        is_rejection = (sig["close"] > e34_now) and (sig["close"] > sig["open"] or lower_wick > body)

        if touched_zone and is_rejection:
            entry = curr_open
            sl = round(min(sig["low"] - sl_dist, e89_now - (0.2 * atr_val)), digits)
            actual_sl_dist = abs(entry - sl)
            tp1 = round(entry + (1.5 * actual_sl_dist), digits)
            tp2 = round(entry + (2.5 * actual_sl_dist), digits)

            return {
                "title": "SINYAL VALID: BUY SEKARANG",
                "color": ft.Colors.GREEN_400,
                "poin1": f"Bullish: Harga > EMA 34 ({round(e34_now, digits)}) > EMA 89 ({round(e89_now, digits)}) menanjak.",
                "poin2": "Pullback menyentuh area EMA 34–89 & candle rejection tutup di atas EMA 34.",
                "poin3": (
                    f"ATR(14): {round(atr_val, digits)} | Jarak SL (1.5x): {round(sl_dist, digits)}\n"
                    f"• Entry (Open Candle): {round(entry, digits)}\n"
                    f"• Stop Loss (SL): {sl}\n"
                    f"• TP 1 (1.5x SL - Geser BEP): {tp1}\n"
                    f"• TP 2 (2.5x SL / Tembus EMA 34): {tp2}"
                ),
            }
        else:
            return {
                "title": "TREN BULLISH — TUNGGU PULLBACK",
                "color": ft.Colors.CYAN_400,
                "poin1": f"Momentum Bullish valid. EMA 34 ({round(e34_now, digits)}) > EMA 89 ({round(e89_now, digits)}).",
                "poin2": "Harga belum masuk zona EMA 34–89 atau belum ada candle rejection tutup di atas EMA 34.",
                "poin3": f"ATR(14): {round(atr_val, digits)} | Estimasi Jarak SL: {round(sl_dist, digits)}.",
            }

    if is_bearish:
        touched_zone = (sig["high"] >= e34_now and sig["high"] <= e89_now) or (prev["high"] >= e34_now and prev["high"] <= e89_now)
        body = abs(sig["close"] - sig["open"])
        upper_wick = sig["high"] - max(sig["open"], sig["close"])
        is_rejection = (sig["close"] < e34_now) and (sig["close"] < sig["open"] or upper_wick > body)

        if touched_zone and is_rejection:
            entry = curr_open
            sl = round(max(sig["high"] + sl_dist, e89_now + (0.2 * atr_val)), digits)
            actual_sl_dist = abs(sl - entry)
            tp1 = round(entry - (1.5 * actual_sl_dist), digits)
            tp2 = round(entry - (2.5 * actual_sl_dist), digits)

            return {
                "title": "SINYAL VALID: SELL SEKARANG",
                "color": ft.Colors.RED_400,
                "poin1": f"Bearish: Harga < EMA 34 ({round(e34_now, digits)}) < EMA 89 ({round(e89_now, digits)}) menurun.",
                "poin2": "Pullback menyentuh area EMA 34–89 & candle rejection tutup di bawah EMA 34.",
                "poin3": (
                    f"ATR(14): {round(atr_val, digits)} | Jarak SL (1.5x): {round(sl_dist, digits)}\n"
                    f"• Entry (Open Candle): {round(entry, digits)}\n"
                    f"• Stop Loss (SL): {sl}\n"
                    f"• TP 1 (1.5x SL - Geser BEP): {tp1}\n"
                    f"• TP 2 (2.5x SL / Tembus EMA 34): {tp2}"
                ),
            }
        else:
            return {
                "title": "TREN BEARISH — TUNGGU PULLBACK",
                "color": ft.Colors.CYAN_400,
                "poin1": f"Momentum Bearish valid. EMA 34 ({round(e34_now, digits)}) < EMA 89 ({round(e89_now, digits)}).",
                "poin2": "Harga belum naik ke zona EMA 34–89 atau belum ada candle rejection tutup di bawah EMA 34.",
                "poin3": f"ATR(14): {round(atr_val, digits)} | Estimasi Jarak SL: {round(sl_dist, digits)}.",
            }


# ==========================================
# 4. TAMPILAN ANTARMUKA HP ANDROID
# ==========================================
def main(page: ft.Page):
    page.title = "Sniper EMA 34/89 + ATR"
    page.theme_mode = ft.ThemeMode.DARK
    page.bgcolor = "#0F172A"
    page.padding = 16
    page.scroll = ft.ScrollMode.AUTO

    pair_dd = ft.Dropdown(
        label="Pair",
        value="XAUUSD",
        options=[
            ft.dropdown.Option("XAUUSD"),
            ft.dropdown.Option("BTCUSD"),
            ft.dropdown.Option("EURUSD"),
            ft.dropdown.Option("GBPUSD"),
        ],
        width=145,
    )

    tf_dd = ft.Dropdown(
        label="Timeframe",
        value="15m",
        options=[
            ft.dropdown.Option("5m", "M5 (Scalping)"),
            ft.dropdown.Option("15m", "M15 (Scalping)"),
            ft.dropdown.Option("30m", "M30 (Intraday)"),
            ft.dropdown.Option("1h", "H1 (Swing)"),
            ft.dropdown.Option("4h", "H4 (Swing)"),
        ],
        width=165,
    )

    status_title = ft.Text("Siap Analisis", size=19, weight=ft.FontWeight.BOLD, color=ft.Colors.WHITE)
    poin1_text = ft.Text("-", size=13, color=ft.Colors.GREY_300)
    poin2_text = ft.Text("-", size=13, color=ft.Colors.GREY_300)
    poin3_text = ft.Text("-", size=14, weight=ft.FontWeight.W_600, color=ft.Colors.WHITE)
    loader = ft.ProgressBar(visible=False, color=ft.Colors.AMBER_400)

    def run_scan(e):
        loader.visible = True
        status_title.value = "Mengambil data market..."
        status_title.color = ft.Colors.WHITE
        page.update()

        try:
            sym = pair_dd.value
            tf = tf_dd.value
            range_map = {"5m": "5d", "15m": "5d", "30m": "1mo", "1h": "1mo", "4h": "3mo"}
            digits = 5 if sym in ("EURUSD", "GBPUSD") else 2

            candles = fetch_ohlc(sym, interval=tf, range_str=range_map[tf])
            res = analyze_market(candles, digits=digits)

            status_title.value = res.get("title", "SELESAI")
            status_title.color = res.get("color", ft.Colors.WHITE)
            poin1_text.value = res.get("poin1", "-")
            poin2_text.value = res.get("poin2", "-")
            poin3_text.value = res.get("poin3", "-")
        except Exception as err:
            status_title.value = "GAGAL AMBIL DATA"
            status_title.color = ft.Colors.RED_400
            poin1_text.value = f"Pastikan internet HP aktif. Detail: {err}"
            poin2_text.value = "-"
            poin3_text.value = "-"
        finally:
            loader.visible = False
            page.update()

    ButtonCls = getattr(ft, "Button", None) or getattr(ft, "ElevatedButton")
    scan_btn = ButtonCls(
        "CEK SINYAL VALID (3 POIN)",
        icon=getattr(ft.Icons, "RADAR", None),
        on_click=run_scan,
        bgcolor=ft.Colors.AMBER_500,
        color=ft.Colors.BLACK,
        height=48,
        width=330,
    )

    result_card = ft.Container(
        bgcolor="#1E293B",
        border_radius=12,
        padding=16,
        content=ft.Column(
            [
                status_title,
                ft.Divider(color="#334155"),
                ft.Text("Poin 1: Arah Momentum & Anti-Sideways", weight=ft.FontWeight.BOLD, color=ft.Colors.AMBER_300, size=13),
                poin1_text,
                ft.Container(height=6),
                ft.Text("Poin 2: Pullback & Candle Rejection", weight=ft.FontWeight.BOLD, color=ft.Colors.AMBER_300, size=13),
                poin2_text,
                ft.Container(height=6),
                ft.Text("Poin 3: ATR(14) Invalidation, SL & TP", weight=ft.FontWeight.BOLD, color=ft.Colors.AMBER_300, size=13),
                poin3_text,
            ],
            spacing=4,
        ),
    )

    page.add(
        ft.Text("Sniper EMA 34/89 + ATR(14)", size=22, weight=ft.FontWeight.BOLD, color=ft.Colors.AMBER_400),
        ft.Text("Filter Objektif 3 Poin Anti-FOMO", size=12, color=ft.Colors.GREY_400),
        ft.Row([pair_dd, tf_dd], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
        scan_btn,
        loader,
        result_card,
    )


if hasattr(ft, "run"):
    ft.run(main)
else:
    ft.app(target=main)
