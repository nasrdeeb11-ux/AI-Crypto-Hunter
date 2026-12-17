"""Paper-only 5-minute binary-market maker research simulator.

This is a deliberately approximate proxy model, NOT a Polymarket order-book replay.
It uses Binance 1-minute OHLCV candles to estimate a binary UP probability and
models passive limit-order touches. No exchange or prediction-market orders are sent.
"""
import math
import statistics

ROUND_MINUTES = 5
GRID_CENTS = tuple(range(1, 100))
DEFAULT_STARTING_EQUITY = 1000.0
DEFAULT_ROUND_RISK = 0.02
DEFAULT_MAKER_FEE = 0.001
DEFAULT_FILL_FRACTION = 0.25
VOL_LOOKBACK = 60


def _normal_cdf(value):
    return 0.5 * (1.0 + math.erf(value / math.sqrt(2.0)))


def _up_probability(price, round_open, sigma_per_minute, minutes_left):
    """Approximate P(close > round_open) under zero-drift lognormal returns."""
    if price <= 0 or round_open <= 0:
        return 0.5
    if minutes_left <= 0 or sigma_per_minute <= 0:
        return 0.999 if price > round_open else (0.001 if price < round_open else 0.5)
    scale = sigma_per_minute * math.sqrt(minutes_left)
    z = math.log(price / round_open) / max(scale, 1e-12)
    return min(0.999, max(0.001, _normal_cdf(z)))


def _volatility(closes):
    returns = []
    for previous, current in zip(closes[-(VOL_LOOKBACK + 1):-1], closes[-VOL_LOOKBACK:]):
        if previous > 0 and current > 0:
            returns.append(math.log(current / previous))
    if len(returns) < 20:
        return None
    value = statistics.pstdev(returns)
    return max(value, 1e-6)


def _five_minute_rounds(candles):
    buckets = {}
    for candle in candles:
        bucket = int(candle["close_time"]) // 300000
        buckets.setdefault(bucket, []).append(candle)
    rounds = []
    for bucket in sorted(buckets):
        rows = sorted(buckets[bucket], key=lambda row: row["close_time"])
        # Require five 1m candles. Partial current rounds are never settled.
        if len(rows) != ROUND_MINUTES:
            continue
        rounds.append((bucket, rows))
    return rounds


def simulate_binary_ladder(
    candles,
    starting_equity=DEFAULT_STARTING_EQUITY,
    round_risk_fraction=DEFAULT_ROUND_RISK,
    maker_fee=DEFAULT_MAKER_FEE,
    fill_fraction=DEFAULT_FILL_FRACTION,
):
    """Simulate a 1c..99c UP/DOWN bid ladder and hold fills to binary settlement.

    Orders are considered active during minutes 1-4 and cancelled for minute 5.
    1m OHLC candles approximate quote movement; refresh cadence, queue position,
    spread, and actual binary-market prices are unavailable and are not fabricated.
    """
    if len(candles) < VOL_LOOKBACK + 5:
        raise ValueError("يلزم 65 شمعة دقيقة على الأقل لمحاكاة سوق الخمس دقائق.")
    if not 0 < round_risk_fraction <= 0.05:
        raise ValueError("حد المخاطرة لكل سوق يجب أن يكون بين 0 و5%.")
    if not 0 <= maker_fee < 0.05:
        raise ValueError("رسوم المحاكاة غير صالحة.")
    if not 0 < fill_fraction <= 1:
        raise ValueError("نسبة التنفيذ المفترضة يجب أن تكون أكبر من صفر وحتى 100%.")

    rounds = _five_minute_rounds(candles)
    equity = float(starting_equity)
    peak = equity
    max_drawdown = 0.0
    filled_orders = 0
    settled_rounds = 0
    skipped_rounds = 0
    total_cost = 0.0
    total_payout = 0.0
    trade_pnls = []
    round_log = []
    historical_closes = [float(c["close"]) for c in candles]

    # Map each candle close_time to its position so volatility uses only prior data.
    index_by_close = {int(c["close_time"]): i for i, c in enumerate(candles)}

    for bucket, rows in rounds:
        first_index = index_by_close[int(rows[0]["close_time"])]
        sigma = _volatility(historical_closes[:first_index])
        if sigma is None:
            skipped_rounds += 1
            continue
        round_open = float(rows[0]["open"])
        settlement = float(rows[-1]["close"])
        if round_open <= 0 or settlement == round_open:
            skipped_rounds += 1
            continue
        winning_side = "UP" if settlement > round_open else "DOWN"
        budget = equity * round_risk_fraction
        if budget <= 0:
            break
        per_order_notional = budget / (len(GRID_CENTS) * 2)
        fills = []
        previous_up = None

        for minute_index, candle in enumerate(rows):
            # Cancel all resting orders for the final minute of the 5m market.
            if minute_index >= 4:
                break
            minutes_left = ROUND_MINUTES - minute_index
            low_up = _up_probability(float(candle["low"]), round_open, sigma, minutes_left)
            high_up = _up_probability(float(candle["high"]), round_open, sigma, minutes_left)
            close_up = _up_probability(float(candle["close"]), round_open, sigma, max(1, minutes_left - 1))
            if previous_up is None:
                previous_up = _up_probability(float(candle["open"]), round_open, sigma, minutes_left)

            for cents in GRID_CENTS:
                limit = cents / 100.0
                # A passive bid fills only on a downward crossing; marketable-at-entry
                # orders are excluded to avoid pretending they were maker fills.
                if previous_up > limit >= low_up:
                    fills.append(("UP", limit, per_order_notional / limit * fill_fraction))
                previous_down = 1.0 - previous_up
                low_down = 1.0 - high_up
                if previous_down > limit >= low_down:
                    fills.append(("DOWN", limit, per_order_notional / limit * fill_fraction))
            previous_up = close_up

        if not fills:
            continue

        round_cost = sum(price * shares for _, price, shares in fills)
        round_payout = sum(shares for side, _, shares in fills if side == winning_side)
        fees = round_cost * maker_fee
        pnl = round_payout - round_cost - fees
        equity += pnl
        peak = max(peak, equity)
        if peak > 0:
            max_drawdown = max(max_drawdown, (peak - equity) / peak * 100.0)
        settled_rounds += 1
        filled_orders += len(fills)
        total_cost += round_cost
        total_payout += round_payout
        trade_pnls.append(pnl)
        round_log.append({
            "bucket": bucket, "side_won": winning_side, "fills": len(fills),
            "cost": round_cost, "payout": round_payout, "pnl": pnl,
            "equity": equity,
        })

    gross_wins = sum(p for p in trade_pnls if p > 0)
    gross_losses = abs(sum(p for p in trade_pnls if p < 0))
    return {
        "strategy": "binary_ladder_5m",
        "rounds_seen": len(rounds),
        "settled_rounds": settled_rounds,
        "skipped_rounds": skipped_rounds,
        "filled_orders": filled_orders,
        "capital_deployed": total_cost,
        "payout": total_payout,
        "net_pnl": equity - starting_equity,
        "net_return_pct": (equity / starting_equity - 1.0) * 100.0 if starting_equity else 0.0,
        "max_drawdown_pct": max_drawdown,
        "profit_factor": gross_wins / gross_losses if gross_losses else (float("inf") if gross_wins else 0.0),
        "win_round_rate": (sum(1 for p in trade_pnls if p > 0) / len(trade_pnls) * 100.0) if trade_pnls else 0.0,
        "ending_equity": equity,
        "assumptions": {
            "risk_per_round_pct": round_risk_fraction * 100.0,
            "maker_fee_pct": maker_fee * 100.0,
            "assumed_fill_fraction_pct": fill_fraction * 100.0,
            "grid": "1c..99c on UP and DOWN",
            "cancel_final_minute": True,
            "refresh_proxy": "1-minute OHLC only; not 5-second refresh",
        },
        "round_log": round_log,
    }


def format_quant_comparison(symbol, candles, baseline_results, maker_result):
    names = {
        "ema_cross": "EMA 9/21",
        "ema_rsi": "EMA 9/21 + RSI",
        "ema_rsi_volume": "EMA + RSI + Volume",
    }
    rows = sorted(
        [(names.get(row["strategy"], row["strategy"]), row["net_return_pct"],
          row["max_drawdown_pct"], row["trades"], row["profit_factor"])
         for row in baseline_results],
        key=lambda item: item[1], reverse=True,
    )
    pf = maker_result["profit_factor"]
    pf_text = "∞" if math.isinf(pf) else f"{pf:.2f}"
    lines = [
        "🧪 AI CRYPTO HUNTER — مقارنة كمية تجريبية",
        f"الأصل: {symbol} | شموع Binance Spot الدقيقة: {len(candles)}",
        "تنبيه: محرك Binary Ladder يستخدم سعراً احتمالياً تقريبياً مشتقاً من حركة BTC/ETH/SOL، وليس أسعار عقود أو سجل دفتر أوامر Polymarket.",
        "لا يمكن استنتاج تنفيذ أوامر 5 ثوانٍ أو أولوية الطابور من شموع الدقيقة؛ لذلك لا تمثل النتائج إعادة تشغيل حقيقية للسوق.",
        "",
        "استراتيجيات الاتجاه:",
    ]
    for rank, (name, ret, dd, trades, factor) in enumerate(rows, 1):
        factor_text = "∞" if math.isinf(factor) else f"{factor:.2f}"
        lines.append(f"{rank}. {name}: العائد {ret:+.2f}% | التراجع {dd:.2f}% | الصفقات {trades} | PF {factor_text}")
    lines.extend([
        "",
        "محاكاة سلم UP/DOWN لخمس دقائق:",
        f"العائد على رصيد البداية: {maker_result['net_return_pct']:+.2f}% | صافي الربح: {maker_result['net_pnl']:+.2f} USDT",
        f"الرصيد النهائي: {maker_result['ending_equity']:.2f} | رأس المال المستخدم: {maker_result['capital_deployed']:.2f}",
        f"الأسواق المسوّاة: {maker_result['settled_rounds']} | الأوامر المنفذة افتراضياً: {maker_result['filled_orders']}",
        f"نسبة الأسواق الرابحة: {maker_result['win_round_rate']:.1f}% | أقصى تراجع: {maker_result['max_drawdown_pct']:.2f}% | PF: {pf_text}",
        f"الافتراضات: مخاطرة {maker_result['assumptions']['risk_per_round_pct']:.1f}% لكل سوق، تنفيذ مفترض {maker_result['assumptions']['assumed_fill_fraction_pct']:.0f}%، رسوم نموذجية {maker_result['assumptions']['maker_fee_pct']:.2f}%.",
        "",
        "هذه محاكاة بحثية تقريبية فقط. لا تستخدم أموالاً حقيقية ولا تتصل بـ Polymarket ولا ترسل أوامر إلى أي منصة.",
        "للمقارنة الفنية المعتادة: /backtest BTCUSDT 1h 500",
    ])
    return "\n".join(lines)
