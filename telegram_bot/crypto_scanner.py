"""Live public Binance Spot scanner; read-only, no order execution."""
import json
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

BASE = "https://data-api.binance.vision/api/v3"
SYMBOLS = [
    "BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT", "XRPUSDT",
    "ADAUSDT", "DOGEUSDT", "TRXUSDT", "AVAXUSDT", "DOTUSDT",
    "LINKUSDT", "SHIBUSDT", "LTCUSDT", "BCHUSDT", "UNIUSDT",
    "NEARUSDT", "APTUSDT", "ICPUSDT", "ETCUSDT", "FILUSDT",
    "ATOMUSDT", "ARBUSDT", "OPUSDT", "INJUSDT", "SUIUSDT",
    "SEIUSDT", "TIAUSDT", "RENDERUSDT", "AAVEUSDT", "MKRUSDT",
    "XLMUSDT", "HBARUSDT", "VETUSDT", "ALGOUSDT", "EOSUSDT",
    "THETAUSDT", "GRTUSDT", "MANAUSDT", "SANDUSDT", "AXSUSDT",
    "FLOWUSDT", "EGLDUSDT", "KAVAUSDT", "CRVUSDT", "COMPUSDT",
    "SNXUSDT", "DYDXUSDT", "FETUSDT", "RUNEUSDT", "JUPUSDT",
]


def _get_json(path):
    request = urllib.request.Request(
        BASE + path,
        headers={"Accept": "application/json", "User-Agent": "AI-Crypto-Hunter/1.0"},
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.loads(response.read().decode("utf-8"))


def _ema(values, period):
    alpha = 2.0 / (period + 1.0)
    result = values[0]
    for value in values[1:]:
        result = alpha * value + (1.0 - alpha) * result
    return result


def _rsi(values, period=14):
    changes = [b - a for a, b in zip(values, values[1:])][-period:]
    gains = sum(x for x in changes if x > 0) / period
    losses = -sum(x for x in changes if x < 0) / period
    if losses == 0:
        return 100.0
    rs = gains / losses
    return 100.0 - (100.0 / (1.0 + rs))


def scan_symbol(symbol):
    candles = _get_json(
        f"/klines?symbol={symbol}&interval=1h&limit=100"
    )
    closes = [float(candle[4]) for candle in candles]
    if len(closes) < 22:
        raise ValueError("بيانات غير كافية")
    ema9 = _ema(closes, 9)
    ema21 = _ema(closes, 21)
    rsi = _rsi(closes, 14)
    if ema9 > ema21 and 50.0 <= rsi <= 68.0:
        signal = "شراء محتمل"
    elif ema9 < ema21 and 32.0 <= rsi <= 50.0:
        signal = "بيع محتمل"
    else:
        signal = "انتظار"
    return {
        "symbol": symbol,
        "price": closes[-1],
        "ema9": ema9,
        "ema21": ema21,
        "rsi": rsi,
        "signal": signal,
    }


def scan_market(symbols=None, max_workers=8):
    symbols = symbols or SYMBOLS
    results, errors = [], []
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {pool.submit(scan_symbol, symbol): symbol for symbol in symbols}
        for future in as_completed(futures):
            symbol = futures[future]
            try:
                results.append(future.result())
            except Exception as exc:
                errors.append((symbol, str(exc)))
    order = {"شراء محتمل": 0, "بيع محتمل": 1, "انتظار": 2}
    results.sort(key=lambda row: (order[row["signal"]], row["symbol"]))
    return results, errors


def format_report(results, errors):
    buys = [row for row in results if row["signal"] == "شراء محتمل"]
    sells = [row for row in results if row["signal"] == "بيع محتمل"]
    lines = [
        "🛰️ AI CRYPTO HUNTER — فحص Binance Spot",
        "الإطار: ساعة واحدة | EMA 9/21 | RSI 14",
        f"تم تحليل {len(results)} من {len(results) + len(errors)} زوجاً",
        f"🟢 شراء محتمل: {len(buys)} | 🔴 بيع محتمل: {len(sells)}",
        "",
    ]
    selected = (buys + sells)[:12]
    if not selected:
        lines.append("لا توجد إشارات شراء أو بيع وفق شروط المؤشرات الحالية.")
    for row in selected:
        lines.append(
            f"{'🟢' if row['signal'] == 'شراء محتمل' else '🔴'} {row['symbol']} — {row['signal']}\n"
            f"السعر: {row['price']:.8g} USDT | RSI: {row['rsi']:.1f}\n"
            f"EMA9: {row['ema9']:.8g} | EMA21: {row['ema21']:.8g}"
        )
    if errors:
        lines.append(f"\nتعذر تحليل {len(errors)} زوجاً بسبب أخطاء اتصال أو بيانات.")
    lines.append("\nتنبيه: بيانات عامة ومؤشرات تعليمية؛ ليست توصية ولا تنفذ صفقات.")
    return "\n".join(lines)
