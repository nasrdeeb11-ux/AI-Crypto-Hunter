"""Binance Spot live order-flow indicators for paper research only.

Uses public partial-depth and aggregate-trade WebSocket streams. Liquidity
heatmap is an observed top-20 depth concentration proxy, not Bookmap's
historical event-level heatmap. Absorption/pulling are heuristic estimates.
"""
import asyncio
import json
import math
import statistics
import time
from collections import defaultdict, deque

import websockets

ALLOWED_SYMBOL = __import__("re").compile(r"^[A-Z0-9]{5,20}$")


def score_orderflow(metrics):
    """Deterministic transparent scoring layer; no external AI/API or execution."""
    score = 0.0
    score += max(-1.0, min(1.0, metrics["imbalance"])) * 25
    score += max(-1.0, min(1.0, metrics["cvd_ratio"])) * 25
    score += (1 if metrics["large_trade_bias"] > 0 else -1 if metrics["large_trade_bias"] < 0 else 0) * 10
    score += (1 if metrics["absorption"] == "buy_absorption" else -1 if metrics["absorption"] == "sell_absorption" else 0) * 15
    score += max(-1.0, min(1.0, metrics["liquidity_change"])) * 10
    score += max(-1.0, min(1.0, metrics["heatmap_bias"])) * 15
    return round(max(-100.0, min(100.0, score)), 1)


async def collect_orderflow(symbol="BTCUSDT", seconds=30):
    symbol = symbol.upper()
    if not ALLOWED_SYMBOL.fullmatch(symbol):
        raise ValueError("رمز التداول غير صالح.")
    seconds = max(10, min(60, int(seconds)))
    stream = f"{symbol.lower()}@depth20@100ms/{symbol.lower()}@aggTrade"
    url = f"wss://stream.binance.com:9443/stream?streams={stream}"

    bids = {}
    asks = {}
    prior_depth = None
    previous_price = None
    start = time.monotonic()
    last_depth = 0.0
    bid_peak = defaultdict(float)
    ask_peak = defaultdict(float)
    buy_quote = sell_quote = 0.0
    buy_qty = sell_qty = 0.0
    signed_large = 0.0
    large_count = 0
    trade_sizes = deque(maxlen=300)
    total_trades = 0
    mid_moves = []
    buy_absorption = sell_absorption = 0.0
    depth_samples = 0
    last_mid = None
    last_imbalance = 0.0
    last_liquidity_change = 0.0

    async with websockets.connect(url, ping_interval=20, ping_timeout=20, close_timeout=3) as ws:
        while time.monotonic() - start < seconds:
            timeout = max(0.1, seconds - (time.monotonic() - start))
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=timeout)
            except asyncio.TimeoutError:
                break
            packet = json.loads(raw)
            data = packet.get("data", {})
            event = data.get("e")

            if event == "depthUpdate" or ("bids" in data and "asks" in data):
                bids = {float(p): float(q) for p, q in data.get("bids", []) if float(q) > 0}
                asks = {float(p): float(q) for p, q in data.get("asks", []) if float(q) > 0}
                if not bids or not asks:
                    continue
                top_bids = sorted(bids.items(), reverse=True)[:20]
                top_asks = sorted(asks.items())[:20]
                bid_total = sum(q for _, q in top_bids)
                ask_total = sum(q for _, q in top_asks)
                denom = bid_total + ask_total
                last_imbalance = (bid_total - ask_total) / denom if denom else 0.0
                mid = (top_bids[0][0] + top_asks[0][0]) / 2
                last_mid = mid
                for p, q in top_bids:
                    bid_peak[round(p, 2)] = max(bid_peak[round(p, 2)], q)
                for p, q in top_asks:
                    ask_peak[round(p, 2)] = max(ask_peak[round(p, 2)], q)
                if prior_depth:
                    old_bid, old_ask = prior_depth
                    old_total = sum(old_bid.values()) + sum(old_ask.values())
                    new_total = bid_total + ask_total
                    last_liquidity_change = ((new_total - old_total) / old_total) if old_total else 0.0
                prior_depth = (dict((p, q) for p, q in top_bids), dict((p, q) for p, q in top_asks))
                depth_samples += 1
                last_depth = time.monotonic()

            elif event == "aggTrade":
                price = float(data["p"])
                qty = float(data["q"])
                quote = price * qty
                buyer_is_maker = bool(data["m"])
                # m=true means buyer was maker => aggressive seller.
                if buyer_is_maker:
                    sell_quote += quote
                    sell_qty += qty
                else:
                    buy_quote += quote
                    buy_qty += qty
                total_trades += 1
                typical = statistics.median(trade_sizes) if len(trade_sizes) >= 20 else 0.0
                if typical and qty >= typical * 5:
                    signed_large += -quote if buyer_is_maker else quote
                    large_count += 1
                trade_sizes.append(qty)
                if previous_price is not None and previous_price > 0:
                    mid_moves.append((price - previous_price) / previous_price)
                previous_price = price

    total_quote = buy_quote + sell_quote
    cvd_ratio = (buy_quote - sell_quote) / total_quote if total_quote else 0.0
    large_trade_bias = signed_large / max(1.0, buy_quote + sell_quote)
    heat_bid = sum(bid_peak.values())
    heat_ask = sum(ask_peak.values())
    heat_total = heat_bid + heat_ask
    heatmap_bias = (heat_bid - heat_ask) / heat_total if heat_total else 0.0

    # Heuristic absorption: aggressive flow is large while price movement stays small.
    avg_move = sum(abs(x) for x in mid_moves) / len(mid_moves) if mid_moves else 0.0
    absorption = "none"
    if total_quote > 0 and avg_move < 0.00015:
        if buy_quote > sell_quote * 1.8:
            absorption = "sell_absorption"
        elif sell_quote > buy_quote * 1.8:
            absorption = "buy_absorption"

    metrics = {
        "symbol": symbol,
        "duration_seconds": round(time.monotonic() - start, 1),
        "last_price": previous_price or last_mid,
        "imbalance": round(last_imbalance, 4),
        "cvd_ratio": round(cvd_ratio, 4),
        "buy_quote": round(buy_quote, 2),
        "sell_quote": round(sell_quote, 2),
        "large_trade_bias": round(large_trade_bias, 5),
        "large_trades": large_count,
        "absorption": absorption,
        "liquidity_change": round(max(-1.0, min(1.0, last_liquidity_change)), 4),
        "heatmap_bias": round(heatmap_bias, 4),
        "heatmap_bid_levels": len(bid_peak),
        "heatmap_ask_levels": len(ask_peak),
        "depth_samples": depth_samples,
        "trades": total_trades,
        "depth_stale": (time.monotonic() - last_depth) > 5 if last_depth else True,
    }
    metrics["score"] = score_orderflow(metrics)
    metrics["signal"] = (
        "ميل صعودي" if metrics["score"] >= 25 else
        "ميل هبوطي" if metrics["score"] <= -25 else "محايد / غير حاسم"
    )
    return metrics


def format_orderflow_report(m):
    price = f"{m['last_price']:.8g}" if m["last_price"] else "غير متاح"
    return "\n".join([
        f"📡 تدفق الأوامر — {m['symbol']} (Binance Spot)",
        f"السعر المرصود: {price} USDT | مدة الرصد: {m['duration_seconds']} ثانية",
        "",
        f"دفتر الأوامر / imbalance: {m['imbalance']:+.2%}",
        f"CVD نسبة ضغط الشراء: {m['cvd_ratio']:+.2%}",
        f"الصفقات الكبيرة المرصودة: {m['large_trades']} | انحيازها: {m['large_trade_bias']:+.3%}",
        f"امتصاص السيولة (تقديري): {m['absorption']}",
        f"تغير عمق السيولة: {m['liquidity_change']:+.2%}",
        f"خريطة السيولة التقريبية: {m['heatmap_bid_levels']} مستويات شراء / {m['heatmap_ask_levels']} مستويات بيع",
        "",
        f"درجة التحليل الموزونة: {m['score']:+.1f}/100 — {m['signal']}",
        f"عينات العمق: {m['depth_samples']} | الصفقات: {m['trades']}",
        "",
        "ملاحظة: الامتصاص وسحب السيولة وخريطة الحرارة تقديرات من تدفقات Binance العامة وليست قياسات Bookmap الأصلية.",
        "تحليل فقط؛ لا توجد أوامر حقيقية. لا تفتح صفقة ورقية تلقائياً من هذه القراءة."
    ])
