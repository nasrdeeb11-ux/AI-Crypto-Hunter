"""Read-only Binance Spot market scanner with liquidity ranking and ATR risk levels."""
import json
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

BASE = "https://data-api.binance.vision/api/v3"
QUOTE_ASSET = "USDT"
MIN_QUOTE_VOLUME = 5_000_000.0
UNIVERSE_LIMIT = 50
MAX_WORKERS = 8
INTERVAL = "1h"
EXCLUDED_SUFFIXES = ("UPUSDT", "DOWNUSDT", "BULLUSDT", "BEARUSDT")


def _get_json(path):
    request = urllib.request.Request(
        BASE + path,
        headers={"Accept": "application/json", "User-Agent": "AI-Crypto-Hunter/2.0"},
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if isinstance(payload, dict) and payload.get("code") is not None:
        raise RuntimeError(payload.get("msg", "Binance API error"))
    return payload


def _ema(values, period):
    if len(values) < period:
        raise ValueError("بيانات غير كافية لحساب EMA")
    alpha = 2.0 / (period + 1.0)
    result = sum(values[:period]) / period
    for value in values[period:]:
        result = alpha * value + (1.0 - alpha) * result
    return result


def _rsi(values, period=14):
    if len(values) < period + 1:
        raise ValueError("بيانات غير كافية لحساب RSI")
    changes = [b - a for a, b in zip(values, values[1:])]
    gains = [max(change, 0.0) for change in changes[:period]]
    losses = [max(-change, 0.0) for change in changes[:period]]
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    for change in changes[period:]:
        avg_gain = (avg_gain * (period - 1) + max(change, 0.0)) / period
        avg_loss = (avg_loss * (period - 1) + max(-change, 0.0)) / period
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def _atr(candles, period=14):
    if len(candles) < period + 1:
        raise ValueError("بيانات غير كافية لحساب ATR")
    true_ranges = []
    previous_close = float(candles[0][4])
    for candle in candles[1:]:
        high, low, close = float(candle[2]), float(candle[3]), float(candle[4])
        true_ranges.append(max(high - low, abs(high - previous_close), abs(low - previous_close)))
        previous_close = close
    return sum(true_ranges[-period:]) / period


def discover_symbols(limit=UNIVERSE_LIMIT, min_quote_volume=MIN_QUOTE_VOLUME):
    """Discover active USDT spot pairs and rank them by 24h quote volume."""
    exchange_info = _get_json("/exchangeInfo")
    tickers = _get_json("/ticker/24hr")
    volume_by_symbol = {
        row["symbol"]: float(row.get("quoteVolume", 0.0))
        for row in tickers if row.get("symbol")
    }
    eligible = []
    for item in exchange_info.get("symbols", []):
        symbol = item.get("symbol", "")
        if (
            item.get("status") == "TRADING"
            and item.get("quoteAsset") == QUOTE_ASSET
            and item.get("isSpotTradingAllowed", False)
            and not any(symbol.endswith(suffix) for suffix in EXCLUDED_SUFFIXES)
        ):
            volume = volume_by_symbol.get(symbol, 0.0)
            if volume >= min_quote_volume:
                eligible.append((symbol, volume))
    eligible.sort(key=lambda pair: pair[1], reverse=True)
    return eligible[:limit]


def scan_symbol(symbol, quote_volume=0.0):
    query = urllib.parse.urlencode({"symbol": symbol, "interval": INTERVAL, "limit": 100})
    candles = _get_json("/klines?" + query)
    # Ignore the currently forming candle; use closed candles only.
    candles = candles[:-1]
    if len(candles) < 30:
        raise ValueError("بيانات شموع مغلقة غير كافية")
    closes = [float(candle[4]) for candle in candles]
    volumes = [float(candle[5]) for candle in candles]
    price = closes[-1]
    ema9, ema21 = _ema(closes, 9), _ema(closes, 21)
    rsi = _rsi(closes, 14)
    atr = _atr(candles, 14)
    avg_volume = sum(volumes[-21:-1]) / 20.0
    volume_ratio = volumes[-1] / avg_volume if avg_volume > 0 else 0.0
    trend_pct = ((ema9 - ema21) / price) * 100.0 if price else 0.0

    # Transparent heuristic score, not a machine-learning prediction.
    trend_score = min(abs(trend_pct) / 0.35, 1.0) * 40.0
    rsi_score = max(0.0, 1.0 - abs(rsi - 59.0) / 22.0) * 35.0
    volume_score = min(volume_ratio / 1.8, 1.0) * 25.0
    score = round(trend_score + rsi_score + volume_score, 1)

    if ema9 > ema21 and 50.0 <= rsi <= 68.0 and score >= 55.0:
        signal = "شراء محتمل"
        stop_loss = price - (1.5 * atr)
        targets = [price + (1.0 * atr), price + (2.0 * atr), price + (3.0 * atr)]
    elif ema9 < ema21 and 32.0 <= rsi <= 50.0 and score >= 55.0:
        signal = "اتجاه هابط"
        stop_loss = price + (1.5 * atr)
        targets = [price - (1.0 * atr), price - (2.0 * atr), price - (3.0 * atr)]
    else:
        signal = "انتظار"
        stop_loss = None
        targets = []

    risk_distance = abs(price - stop_loss) if stop_loss is not None else None
    risk_pct = (risk_distance / price * 100.0) if risk_distance and price else None
    target_pcts = [
        ((target - price) / price * 100.0) if signal == "شراء محتمل"
        else ((price - target) / price * 100.0)
        for target in targets
    ]
    risk_rewards = [
        (abs(target - price) / risk_distance) if risk_distance else None
        for target in targets
    ]

    return {
        "symbol": symbol, "price": price, "ema9": ema9, "ema21": ema21,
        "rsi": rsi, "atr": atr, "volume_ratio": volume_ratio,
        "quote_volume": quote_volume, "trend_pct": trend_pct,
        "score": score, "signal": signal, "stop_loss": stop_loss,
        "targets": targets, "target_pcts": target_pcts,
        "risk_pct": risk_pct, "risk_rewards": risk_rewards,
        "interval": INTERVAL,
    }


def scan_market(symbols=None, max_workers=MAX_WORKERS):
    errors = []
    if symbols is None:
        try:
            universe = discover_symbols()
            symbols = [symbol for symbol, _ in universe]
            volumes = dict(universe)
        except Exception as exc:
            return [], [("Binance universe", str(exc))]
    else:
        symbols = list(symbols)
        volumes = {}

    results = []
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {
            pool.submit(scan_symbol, symbol, volumes.get(symbol, 0.0)): symbol
            for symbol in symbols
        }
        for future in as_completed(futures):
            symbol = futures[future]
            try:
                results.append(future.result())
            except Exception as exc:
                errors.append((symbol, str(exc)))

    priority = {"شراء محتمل": 0, "اتجاه هابط": 1, "انتظار": 2}
    results.sort(key=lambda row: (priority[row["signal"]], -row["score"], -row["quote_volume"]))
    return results, errors


def format_report(results, errors):
    """Format only the five highest-scoring bullish candidates with full risk levels."""
    buys = [row for row in results if row["signal"] == "شراء محتمل"]
    sells = [row for row in results if row["signal"] == "اتجاه هابط"]
    lines = [
        "🛰️ AI CRYPTO HUNTER V2 — Binance Spot",
        "الفترة: شمعة ساعة مغلقة | EMA 9/21 | RSI 14 | ATR 14",
        f"تحليل ناجح: {len(results)} | تعذر: {len(errors)}",
        f"🟢 شراء محتمل: {len(buys)} | 🔴 ضغط هابط: {len(sells)}",
        "أفضل 5 فرص شراء مرتبة حسب الدرجة الفنية والسيولة:",
        "",
    ]
    candidates = sorted(
        buys, key=lambda row: (row["score"], row["quote_volume"]), reverse=True
    )[:5]
    if not candidates:
        lines.append("لا توجد فرص شراء تستوفي الشروط حالياً. لا تدخل صفقة لمجرد وجود حركة.")
    for index, row in enumerate(candidates, 1):
        targets = row["targets"]
        target_pcts = row.get("target_pcts", [])
        risk_rewards = row.get("risk_rewards", [])
        target_lines = []
        for n, target in enumerate(targets):
            pct = target_pcts[n] if n < len(target_pcts) else 0.0
            rr = risk_rewards[n] if n < len(risk_rewards) else 0.0
            target_lines.append(f"T{n+1}: {target:.8g} (+{pct:.2f}%, R:R {rr:.2f}:1)")
        lines.append(
            f"{index}) 🟢 {row['symbol']} — الدرجة {row['score']:.0f}/100\n"
            f"الدخول المرجعي: {row['price']:.8g} USDT | RSI: {row['rsi']:.1f}\n"
            f"EMA9: {row['ema9']:.8g} | EMA21: {row['ema21']:.8g} | حجم التداول: {row['volume_ratio']:.2f}x\n"
            f"وقف الخسارة: {row['stop_loss']:.8g} (-{row.get('risk_pct', 0.0):.2f}%)\n"
            + "الأهداف: " + " | ".join(target_lines)
        )
    if errors:
        lines.append(f"\nملاحظة: تعذر تحليل {len(errors)} زوجاً؛ قد تكون هناك قيود اتصال أو بيانات.")
    lines.append(
        "\nالإشارات تعليمية مبنية على قواعد فنية وليست تنبؤاً مضموناً. "
        "نسب العائد/المخاطرة حسابية قبل الرسوم والانزلاق، والمستويات ليست أوامر تداول. "
        "لا ينفذ البوت أي صفقة حقيقية."
    )
    return "\n".join(lines)


def get_spot_price(symbol):
    """Fetch a live reference price from Binance Spot."""
    symbol = str(symbol).strip().upper()
    if not symbol.endswith(QUOTE_ASSET) or not symbol[:-len(QUOTE_ASSET)].isalnum():
        raise ValueError("استخدم زوج Binance Spot بصيغة عملةUSDT مثل BTCUSDT.")
    query = urllib.parse.urlencode({"symbol": symbol})
    payload = _get_json("/ticker/price?" + query)
    if not isinstance(payload, dict) or payload.get("symbol") != symbol:
        raise ValueError(f"الزوج {symbol} غير متاح في Binance Spot.")
    price = float(payload["price"])
    if price <= 0:
        raise RuntimeError(f"سعر Binance غير صالح للزوج {symbol}.")
    return price


def get_market_tickers(limit=15):
    """Return live Binance Spot USDT tickers ranked by 24h quote volume."""
    exchange_info = _get_json("/exchangeInfo")
    tickers = _get_json("/ticker/24hr")
    eligible = set()
    for item in exchange_info.get("symbols", []):
        symbol = item.get("symbol", "")
        if (item.get("status") == "TRADING"
            and item.get("quoteAsset") == QUOTE_ASSET
            and item.get("isSpotTradingAllowed", False)
            and not any(symbol.endswith(suffix) for suffix in EXCLUDED_SUFFIXES)):
            eligible.add(symbol)
    rows = []
    for ticker in tickers:
        symbol = ticker.get("symbol")
        if symbol not in eligible:
            continue
        volume = float(ticker.get("quoteVolume", 0.0))
        if volume < MIN_QUOTE_VOLUME:
            continue
        rows.append({
            "symbol": symbol,
            "price": float(ticker["lastPrice"]),
            "change_pct": float(ticker.get("priceChangePercent", 0.0)),
            "quote_volume": volume,
        })
    rows.sort(key=lambda row: row["quote_volume"], reverse=True)
    return rows[:max(1, int(limit))]


def analyze_order_flow(symbol, band_pct=0.005):
    """Bookmap-inspired read-only liquidity and taker-flow snapshot from public Binance data."""
    query = urllib.parse.urlencode({"symbol": symbol, "limit": 1000})
    depth = _get_json("/depth?" + urllib.parse.urlencode({"symbol": symbol, "limit": 1000}))
    trades = _get_json("/aggTrades?" + query)
    bids = [(float(p), float(q)) for p, q in depth.get("bids", []) if float(q) > 0]
    asks = [(float(p), float(q)) for p, q in depth.get("asks", []) if float(q) > 0]
    if not bids or not asks or not trades:
        raise ValueError("بيانات دفتر الأوامر أو الصفقات غير كافية")

    best_bid, best_ask = bids[0][0], asks[0][0]
    mid = (best_bid + best_ask) / 2.0
    if mid <= 0:
        raise ValueError("سعر منتصف دفتر الأوامر غير صالح")
    lower, upper = mid * (1.0 - band_pct), mid * (1.0 + band_pct)
    bid_band = [(p, q, p * q) for p, q in bids if lower <= p <= mid]
    ask_band = [(p, q, p * q) for p, q in asks if mid <= p <= upper]
    bid_notional = sum(item[2] for item in bid_band)
    ask_notional = sum(item[2] for item in ask_band)
    total_book = bid_notional + ask_notional
    if total_book <= 0:
        raise ValueError("لا توجد سيولة كافية ضمن نطاق التحليل")
    book_imbalance = (bid_notional - ask_notional) / total_book

    buy_taker = sell_taker = 0.0
    for trade in trades:
        notional = float(trade.get("p", 0)) * float(trade.get("q", 0))
        # Binance m=true means the buyer was maker, so the seller was aggressor.
        if trade.get("m") is True:
            sell_taker += notional
        else:
            buy_taker += notional
    total_flow = buy_taker + sell_taker
    if total_flow <= 0:
        raise ValueError("لا توجد صفقات حديثة كافية لقياس تدفق الأوامر")
    taker_delta = (buy_taker - sell_taker) / total_flow

    bid_sizes = sorted(item[2] for item in bid_band)
    ask_sizes = sorted(item[2] for item in ask_band)
    bid_median = bid_sizes[len(bid_sizes) // 2] if bid_sizes else 0.0
    ask_median = ask_sizes[len(ask_sizes) // 2] if ask_sizes else 0.0
    bid_wall = max(bid_sizes, default=0.0)
    ask_wall = max(ask_sizes, default=0.0)
    bid_wall_ratio = bid_wall / bid_median if bid_median else 0.0
    ask_wall_ratio = ask_wall / ask_median if ask_median else 0.0

    if book_imbalance >= 0.10 and taker_delta >= 0.05:
        side = "BUY"
        signal = "سيولة وتدفق شرائي"
    elif book_imbalance <= -0.10 and taker_delta <= -0.05:
        side = "SELL"
        signal = "سيولة وتدفق بيعي"
    else:
        side = "MIXED"
        signal = "توازن أو تعارض في السيولة والتدفق"

    score = round(min(100.0, abs(book_imbalance) * 45.0
                      + abs(taker_delta) * 45.0
                      + min(max(bid_wall_ratio, ask_wall_ratio) / 8.0, 1.0) * 10.0), 1)
    return {
        "available": True, "side": side, "signal": signal, "score": score,
        "book_imbalance_pct": round(book_imbalance * 100.0, 1),
        "taker_delta_pct": round(taker_delta * 100.0, 1),
        "bid_depth_usdt": round(bid_notional, 2),
        "ask_depth_usdt": round(ask_notional, 2),
        "bid_wall_ratio": round(bid_wall_ratio, 2),
        "ask_wall_ratio": round(ask_wall_ratio, 2),
        "trades_count": len(trades), "band_pct": round(band_pct * 100.0, 2),
    }


async def capture_liquidity_heatmap(symbol, duration=6.0, frame_interval=0.5, levels=24):
    """Capture a short, sequence-synchronised Binance diff-depth stream for a real-time liquidity heatmap."""
    import asyncio
    import time
    import websockets

    symbol = str(symbol).upper().strip()
    if not symbol.endswith("USDT") or not symbol[:-4].isalnum():
        raise ValueError("زوج Binance Spot غير صالح.")
    snapshot = await asyncio.to_thread(
        _get_json, "/depth?" + urllib.parse.urlencode({"symbol": symbol, "limit": 1000})
    )
    last_update_id = int(snapshot.get("lastUpdateId", 0))
    bids = {float(p): float(q) for p, q in snapshot.get("bids", []) if float(q) > 0}
    asks = {float(p): float(q) for p, q in snapshot.get("asks", []) if float(q) > 0}
    if not bids or not asks or not last_update_id:
        raise ValueError("تعذر مزامنة لقطة دفتر الأوامر الأولية.")

    uri = f"wss://stream.binance.com:9443/ws/{symbol.lower()}@depth@100ms"
    frames = []
    started = time.monotonic()
    next_frame = started
    synced = False
    async with websockets.connect(uri, ping_interval=20, close_timeout=2, max_size=2**20) as ws:
        while time.monotonic() - started < duration:
            remaining = duration - (time.monotonic() - started)
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=max(0.5, min(2.0, remaining)))
            except asyncio.TimeoutError:
                continue
            event = json.loads(raw)
            first_id, final_id = int(event.get("U", 0)), int(event.get("u", 0))
            if final_id <= last_update_id:
                continue
            if not synced:
                if not (first_id <= last_update_id + 1 <= final_id):
                    if first_id > last_update_id + 1:
                        raise RuntimeError("انقطع تسلسل تحديثات دفتر الأوامر؛ أعد المحاولة.")
                    continue
                synced = True
            elif first_id > last_update_id + 1:
                raise RuntimeError("فجوة في تحديثات السيولة؛ أعد المحاولة.")
            for price, qty in event.get("b", []):
                p, q = float(price), float(qty)
                if q == 0:
                    bids.pop(p, None)
                else:
                    bids[p] = q
            for price, qty in event.get("a", []):
                p, q = float(price), float(qty)
                if q == 0:
                    asks.pop(p, None)
                else:
                    asks[p] = q
            last_update_id = final_id
            now = time.monotonic()
            if now >= next_frame:
                best_bid = max(bids) if bids else 0.0
                best_ask = min(asks) if asks else 0.0
                if best_bid > 0 and best_ask > best_bid:
                    mid = (best_bid + best_ask) / 2.0
                    band = mid * 0.005
                    low, high = mid - band, mid + band
                    step = (high - low) / levels
                    buckets = [0.0] * levels
                    for p, q in bids.items():
                        if low <= p < mid:
                            idx = min(levels - 1, max(0, int((p - low) / step)))
                            buckets[idx] += p * q
                    for p, q in asks.items():
                        if mid <= p <= high:
                            idx = min(levels - 1, max(0, int((p - low) / step)))
                            buckets[idx] += p * q
                    frames.append({
                        "time": round(now - started, 2),
                        "mid": mid,
                        "buckets": [round(v, 2) for v in buckets],
                    })
                    next_frame = now + frame_interval

    if not synced or len(frames) < 3:
        raise RuntimeError("لم تصل تحديثات كافية لبناء خريطة السيولة.")
    reference_mid = frames[-1]["mid"]
    band = reference_mid * 0.005
    low, high = reference_mid - band, reference_mid + band
    step = (high - low) / levels
    max_value = max((v for frame in frames for v in frame["buckets"]), default=0.0)
    rows = []
    for idx in reversed(range(levels)):
        price = low + (idx + 0.5) * step
        values = [frame["buckets"][idx] for frame in frames]
        zone_lower = low + idx * step
        zone_upper = zone_lower + step
        rows.append({
            "price": price,
            "lower": zone_lower,
            "upper": zone_upper,
            "side": "BID" if price < reference_mid else "ASK",
            "values": values,
            "persistence": (sum(1 for value in values if value > 0) / len(values)) if values else 0.0,
        })
    strongest = sorted(
        ({"price": row["price"], "lower": row["lower"], "upper": row["upper"],
          "side": row["side"], "notional": max(row["values"], default=0.0),
          "persistence": row["persistence"]} for row in rows),
        key=lambda item: (item["persistence"], item["notional"]), reverse=True
    )[:3]
    return {
        "symbol": symbol, "mid": reference_mid, "low": low, "high": high,
        "frames": [frame["time"] for frame in frames],
        "rows": rows, "max_notional": max_value, "strongest_zones": strongest,
        "duration_seconds": round(time.monotonic() - started, 1),
        "source": "Binance Spot diff-depth WebSocket",
    }
