"""Read-only Binance historical backtester. All trades are simulated in memory."""
import json
import math
import re
import time
import urllib.parse
import urllib.request

BASE = "https://data-api.binance.vision/api/v3"
ALLOWED_INTERVALS = {"1m", "5m", "15m", "30m", "1h", "4h", "1d"}
FEE_RATE = 0.001
SLIPPAGE_RATE = 0.0005
STARTING_EQUITY = 1000.0
FAST_EMA = 9
SLOW_EMA = 21
RSI_PERIOD = 14
ATR_PERIOD = 14


def fetch_closed_klines(symbol="BTCUSDT", interval="1h", limit=500):
    symbol = str(symbol).upper().strip()
    if not re.fullmatch(r"[A-Z0-9]{5,20}", symbol):
        raise ValueError("رمز العملة غير صالح.")
    if interval not in ALLOWED_INTERVALS:
        raise ValueError("الفترة غير مدعومة. استخدم 5m أو 15m أو 30m أو 1h أو 4h أو 1d.")
    limit = max(100, min(1000, int(limit)))
    query = urllib.parse.urlencode({"symbol": symbol, "interval": interval, "limit": limit})
    request = urllib.request.Request(
        BASE + "/klines?" + query,
        headers={"Accept": "application/json", "User-Agent": "AI-Crypto-Hunter/2.1"},
    )
    with urllib.request.urlopen(request, timeout=25) as response:
        rows = json.loads(response.read().decode("utf-8"))
    if isinstance(rows, dict):
        raise RuntimeError(rows.get("msg", "Binance historical data error"))
    now_ms = int(time.time() * 1000)
    rows = [row for row in rows if int(row[6]) < now_ms]
    if len(rows) < 80:
        raise ValueError("لا توجد شموع مغلقة كافية للاختبار؛ حاول بفترة أو رمز آخر.")
    return [
        {"open": float(r[1]), "high": float(r[2]), "low": float(r[3]),
         "close": float(r[4]), "volume": float(r[5]), "close_time": int(r[6])}
        for r in rows
    ]


def _ema_series(values, period):
    result = [None] * len(values)
    if len(values) < period:
        return result
    current = sum(values[:period]) / period
    result[period - 1] = current
    alpha = 2.0 / (period + 1.0)
    for i in range(period, len(values)):
        current = alpha * values[i] + (1.0 - alpha) * current
        result[i] = current
    return result


def _rsi_series(closes, period=RSI_PERIOD):
    result = [None] * len(closes)
    if len(closes) <= period:
        return result
    changes = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    gain = sum(max(x, 0.0) for x in changes[:period]) / period
    loss = sum(max(-x, 0.0) for x in changes[:period]) / period
    def value(g, l):
        if l == 0:
            return 100.0 if g > 0 else 50.0
        return 100.0 - 100.0 / (1.0 + g / l)
    result[period] = value(gain, loss)
    for i in range(period + 1, len(closes)):
        change = changes[i - 1]
        gain = (gain * (period - 1) + max(change, 0.0)) / period
        loss = (loss * (period - 1) + max(-change, 0.0)) / period
        result[i] = value(gain, loss)
    return result


def _atr_series(candles, period=ATR_PERIOD):
    result = [None] * len(candles)
    true_ranges = []
    for i, candle in enumerate(candles):
        previous = candles[i - 1]["close"] if i else candle["close"]
        true_ranges.append(max(
            candle["high"] - candle["low"],
            abs(candle["high"] - previous),
            abs(candle["low"] - previous),
        ))
        if i >= period:
            result[i] = sum(true_ranges[i - period + 1:i + 1]) / period
    return result


def _max_drawdown(equity_curve):
    peak = STARTING_EQUITY
    worst = 0.0
    for equity in equity_curve:
        peak = max(peak, equity)
        if peak:
            worst = max(worst, (peak - equity) / peak * 100.0)
    return worst


def _simulate(candles, strategy):
    closes = [c["close"] for c in candles]
    fast = _ema_series(closes, FAST_EMA)
    slow = _ema_series(closes, SLOW_EMA)
    rsi = _rsi_series(closes)
    atr = _atr_series(candles)
    volumes = [c["volume"] for c in candles]
    equity = STARTING_EQUITY
    curve = [equity]
    trades = []
    i = SLOW_EMA

    while i < len(candles) - 1:
        if fast[i - 1] is None or slow[i - 1] is None or fast[i] is None or slow[i] is None or atr[i] is None:
            i += 1
            continue
        crossed_up = fast[i - 1] <= slow[i - 1] and fast[i] > slow[i]
        rsi_ok = rsi[i] is not None and 50.0 <= rsi[i] <= 68.0
        avg_volume = sum(volumes[max(0, i - 20):i]) / min(i, 20)
        volume_ok = avg_volume > 0 and volumes[i] >= avg_volume * 1.2
        enter = crossed_up
        if strategy in ("ema_rsi", "ema_rsi_volume"):
            enter = enter and rsi_ok
        if strategy == "ema_rsi_volume":
            enter = enter and volume_ok
        if not enter or atr[i] <= 0:
            i += 1
            continue

        entry_index = i + 1
        entry = candles[entry_index]["open"] * (1.0 + SLIPPAGE_RATE)
        stop = entry - 1.5 * atr[i]
        target = entry + 3.0 * atr[i]
        exit_price = None
        exit_index = entry_index
        reason = "نهاية البيانات"

        for j in range(entry_index, len(candles)):
            bar = candles[j]
            # Conservative intrabar rule: if both levels are touched, assume stop first.
            if bar["low"] <= stop:
                exit_price = stop * (1.0 - SLIPPAGE_RATE)
                exit_index, reason = j, "وقف الخسارة"
                break
            if bar["high"] >= target:
                exit_price = target * (1.0 - SLIPPAGE_RATE)
                exit_index, reason = j, "الهدف"
                break
            if j > entry_index and fast[j - 1] is not None and slow[j - 1] is not None:
                crossed_down = fast[j - 1] <= slow[j - 1] and fast[j - 2] > slow[j - 2] if j >= 2 and fast[j - 2] is not None and slow[j - 2] is not None else False
                if crossed_down:
                    exit_price = bar["open"] * (1.0 - SLIPPAGE_RATE)
                    exit_index, reason = j, "تقاطع هابط"
                    break

        if exit_price is None:
            exit_index = len(candles) - 1
            exit_price = candles[exit_index]["close"] * (1.0 - SLIPPAGE_RATE)
        gross_return = exit_price / entry - 1.0
        net_return = (1.0 + gross_return) * (1.0 - FEE_RATE) / (1.0 + FEE_RATE) - 1.0
        equity *= (1.0 + net_return)
        curve.append(equity)
        trades.append({
            "entry_index": entry_index, "exit_index": exit_index,
            "net_return_pct": net_return * 100.0, "reason": reason,
        })
        i = exit_index + 1

    wins = [t for t in trades if t["net_return_pct"] > 0]
    gains = sum(t["net_return_pct"] for t in trades if t["net_return_pct"] > 0)
    losses = abs(sum(t["net_return_pct"] for t in trades if t["net_return_pct"] < 0))
    return {
        "strategy": strategy, "trades": len(trades),
        "win_rate": (len(wins) / len(trades) * 100.0) if trades else 0.0,
        "net_return_pct": (equity / STARTING_EQUITY - 1.0) * 100.0,
        "max_drawdown_pct": _max_drawdown(curve),
        "profit_factor": gains / losses if losses else (float("inf") if gains else 0.0),
        "ending_equity": equity, "trade_log": trades,
    }


def compare_strategies(candles):
    if len(candles) < 80:
        raise ValueError("يلزم 80 شمعة مغلقة على الأقل.")
    results = [_simulate(candles, name) for name in ("ema_cross", "ema_rsi", "ema_rsi_volume")]
    return sorted(results, key=lambda row: (row["net_return_pct"], row["profit_factor"]), reverse=True)


def format_comparison(symbol, interval, candles, results):
    names = {
        "ema_cross": "EMA 9/21",
        "ema_rsi": "EMA 9/21 + RSI 50-68",
        "ema_rsi_volume": "EMA + RSI + حجم تداول",
    }
    lines = [
        "🧪 AI CRYPTO HUNTER — اختبار تاريخي افتراضي",
        f"الزوج: {symbol} | الفترة: {interval} | الشموع المغلقة: {len(candles)}",
        "رأس المال الافتراضي: 1,000 USDT | الرسوم: 0.10% لكل جانب | انزلاق: 0.05%",
        "الدخول عند افتتاح الشمعة التالية للإشارة؛ وعند لمس الوقف والهدف معاً يُحتسب الوقف أولاً.",
        "النتائج ليست ضماناً للأداء المستقبلي ولا تنفذ أي أوامر حقيقية.",
        "",
    ]
    for rank, row in enumerate(results, 1):
        pf = "∞" if math.isinf(row["profit_factor"]) else f"{row['profit_factor']:.2f}"
        lines.extend([
            f"{rank}) {names[row['strategy']]}",
            f"   العائد الصافي: {row['net_return_pct']:+.2f}% | الرصيد النهائي: {row['ending_equity']:.2f}",
            f"   الصفقات: {row['trades']} | نجاح: {row['win_rate']:.1f}% | أقصى تراجع: {row['max_drawdown_pct']:.2f}%",
            f"   Profit Factor: {pf}",
        ])
    if not results or not results[0]["trades"]:
        lines.append("لم تنتج الاستراتيجيات صفقات في هذه العينة؛ لا تُفسر ذلك كإشارة شراء أو بيع.")
    lines.append("\nللاختبار على زوج آخر: /backtest ETHUSDT 4h 500")
    return "\n".join(lines)
