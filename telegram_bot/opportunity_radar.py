"""Opportunity radar built on the existing read-only Binance Spot scanner.

The radar ranks candidate setups; it does not place orders or promise outcomes.
"""
from crypto_scanner import scan_market
from compounding import plan_paper_target


def rank_opportunities(results, limit=8):
    """Return bullish opportunities and bearish risk warnings separately."""
    bullish = [row for row in results if row.get("signal") == "شراء محتمل"]
    bearish = [row for row in results if row.get("signal") == "اتجاه هابط"]

    # Existing scanner score is a transparent EMA/RSI/volume heuristic.
    # Liquidity is a tie-breaker only, not a hidden score multiplier.
    bullish.sort(
        key=lambda row: (float(row.get("score", 0)), float(row.get("quote_volume", 0))),
        reverse=True,
    )
    bearish.sort(
        key=lambda row: (float(row.get("score", 0)), float(row.get("quote_volume", 0))),
        reverse=True,
    )
    return bullish[:max(1, int(limit))], bearish[:max(1, int(limit))]


def format_radar_report(results, errors, limit=8):
    bullish, bearish = rank_opportunities(results, limit=limit)
    lines = [
        "🛰️ AI HUNTER RADAR — Binance Spot",
        "المصدر: بيانات السوق العامة | الإطار: شمعة ساعة مغلقة",
        f"الأزواج المحللة: {len(results)} | تعذر تحليل: {len(errors)}",
        "",
        f"🟢 فرص صعود محتملة: {len([r for r in results if r.get('signal') == 'شراء محتمل'])}",
    ]
    if not bullish:
        lines.append("لا توجد فرصة صعود تستوفي شروط الماسح حالياً.")
    for index, row in enumerate(bullish, 1):
        stop = row.get("stop_loss")
        stop_text = f"{stop:.8g}" if stop is not None else "غير محدد"
        score = float(row.get("score", 0))
        plan = plan_paper_target(1.0, score, row.get("signal"))
        target_text = f"هدف محاكاة متغير: {plan['target_pct']:.0f}%" if plan else "لا يوجد هدف"
        lines.append(
            f"{index}. {row['symbol']} | التقييم الفني {score:.0f}/100\n"
            f"السعر المرجعي: {float(row['price']):.8g} USDT | RSI {float(row['rsi']):.1f}\n"
            f"نشاط الحجم: {float(row.get('volume_ratio', 0)):.2f}x | "
            f"حجم 24h: {float(row.get('quote_volume', 0)):,.0f} USDT\n"
            f"وقف مرجعي حسابي: {stop_text} | {target_text}"
        )

    lines.extend(["", f"🔴 تحذيرات اتجاه هابط: {len([r for r in results if r.get('signal') == 'اتجاه هابط'])}"])
    if not bearish:
        lines.append("لا توجد تحذيرات هبوط قوية وفق شروط الماسح.")
    else:
        lines.append("هذه التحذيرات ليست توصيات بيع أو فتح مراكز قصيرة.")
        for row in bearish[:min(3, len(bearish))]:
            lines.append(
                f"• {row['symbol']} | تقييم {float(row.get('score', 0)):.0f}/100 | "
                f"RSI {float(row.get('rsi', 0)):.1f}"
            )

    if errors:
        lines.append(f"\nتنبيه جودة البيانات: تعذر فحص {len(errors)} زوجاً؛ النتائج لا تغطي كامل السوق.")
    lines.extend([
        "",
        "الترتيب مبني على قواعد EMA9/EMA21 وRSI14 والحجم، وليس نموذجاً تنبؤياً.",
        "هدف المحاكاة 3-5% حسب الدرجة الفنية؛ ليس ربحاً مضموناً ولا يتم فتح أي صفقة تلقائياً.",
        "تداول تجريبي فقط — لا توجد أوامر حقيقية.",
    ])
    return "\n".join(lines)


def run_radar(limit=8):
    results, errors = scan_market()
    return results, errors, format_radar_report(results, errors, limit=limit)
