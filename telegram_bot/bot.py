import asyncio
import logging
import os
import tempfile
import time
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup, WebAppInfo
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes
from dotenv import load_dotenv
from simulator import PaperEngine
from crypto_scanner import scan_market, format_report, get_market_tickers
from backtester import fetch_closed_klines, compare_strategies, format_comparison
from binary_market_maker import simulate_binary_ladder, format_quant_comparison
from orderflow import collect_orderflow, format_orderflow_report
from opportunity_radar import run_radar

load_dotenv()
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
ADMIN_CHAT_ID = os.getenv("ADMIN_CHAT_ID", "").strip()
DB_PATH = os.getenv("DB_PATH", "paper_trading.db")
WEBAPP_URL = os.getenv("RENDER_EXTERNAL_URL", "").strip().rstrip("/") + "/app" if os.getenv("RENDER_EXTERNAL_URL", "").strip() else ""
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("ai-trading-hunter")
engine = PaperEngine(DB_PATH)



def main_menu():
    if WEBAPP_URL:
        return ReplyKeyboardMarkup(
            [[KeyboardButton("✨ فتح الواجهة الرئيسية", web_app=WebAppInfo(url=WEBAPP_URL))]],
            resize_keyboard=True,
            is_persistent=True,
        )
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🤖 التداول الآلي", callback_data="page:portfolio")]
    ])

SECTION_PAGES = {
    "markets": ("📊 أسعار السوق", "عرض أسعار Binance Spot وتغير 24 ساعة وحجم التداول.", "cmd:markets", "عرض الأسعار"),
    "signals": ("🎯 الإشارات", "فحص أزواج USDT وعرض المؤشرات الفنية والإشارات المحتملة.", "cmd:cryptosignals", "فحص السوق"),
    "radar": ("🛰️ رادار صيد الفرص", "يمسح أزواج USDT السائلة ويرتب فرص الصعود المحتملة مع تحذيرات الهبوط.", "cmd:radar", "ابدأ المسح"),
    "orderflow": ("🌊 تدفق الأوامر", "تحليل دفتر الأوامر والصفقات العامة لتقدير ضغط الشراء والبيع. المؤشرات تقريبية وليست Bookmap الأصلي.", "cmd:orderflow", "تحليل BTCUSDT"),
    "backtest": ("🧪 الاختبارات التاريخية", "اختبار الاستراتيجيات على بيانات تاريخية مع مقارنة النتائج.", "menu:backtest", "اختيار الاختبار"),
    "quant": ("⚖️ الاختبار الكمي", "مقارنة استراتيجيات الاتجاه مع محاكاة سلم UP/DOWN. محاكاة فقط.", "cmd:quantbacktest", "تشغيل المقارنة"),
    "portfolio": ("🤖 التداول الآلي — تجريبي", "محرك تجريبي يفحص السوق كل 5 دقائق، ويفتح صفقة آلية افتراضية واحدة فقط في كل مرة، ويدير وقف الخسارة وهدف الربح آلياً. لا تُنفذ أي أوامر بأموال حقيقية.", "cmd:portfolio", "عرض لوحة التداول"),
    "performance": ("📈 الأداء", "عرض ملخص الأداء والنتائج المسجلة للمحاكاة.", "cmd:performance", "عرض الأداء"),
    "trades": ("📂 سجل الصفقات", "عرض الصفقات الافتراضية المفتوحة والسابقة ونتائجها.", "cmd:trades", "عرض الصفقات"),
    "alerts": ("🔔 التنبيهات", "إدارة الفحص الدوري للسوق. التنبيهات لا تنفذ صفقات حقيقية.", "cmd:autostart", "تشغيل الفحص الدوري"),
}


def section_page(section):
    page = SECTION_PAGES.get(section)
    if not page:
        return None
    title, description, action, action_label = page
    rows = [[InlineKeyboardButton("▶️ " + action_label, callback_data=action)]]
    if section == "alerts":
        rows.append([InlineKeyboardButton("⏹ إيقاف التنبيهات", callback_data="cmd:autostop")])
    if section == "portfolio":
        rows.append([InlineKeyboardButton("💰 تحويل نصف الرصيد المتاح للاحتياطي", callback_data="wallet:half")])
        rows.append([InlineKeyboardButton("✍️ تحويل مبلغ أحدده", callback_data="wallet:custom")])
    rows.append([InlineKeyboardButton("⬅️ القائمة الرئيسية", callback_data="menu:home")])
    return title + "\n\n" + description + "\n\nالحالة: تداول تجريبي فقط.", InlineKeyboardMarkup(rows)

def backtest_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("BTC · ساعة · 500", callback_data="run:backtest:BTCUSDT:1h:500"),
         InlineKeyboardButton("ETH · ساعة · 500", callback_data="run:backtest:ETHUSDT:1h:500")],
        [InlineKeyboardButton("BTC · 15 دقيقة · 500", callback_data="run:backtest:BTCUSDT:15m:500")],
        [InlineKeyboardButton("⬅️ القائمة الرئيسية", callback_data="menu:home")]
    ])


async def button_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query:
        return
    await query.answer()
    data = query.data or ""
    if not await guard(update):
        return
    if data == "menu:home":
        await query.message.reply_text("🤖 التداول الآلي — القائمة الرئيسية (وضع تجريبي فقط).", reply_markup=main_menu())
        return
    if data.startswith("page:"):
        section = data.split(":", 1)[1]
        if section == "portfolio":
            await portfolio(update, context)
            return
        page = section_page(section)
        if page:
            await query.message.reply_text(page[0], reply_markup=page[1])
        return
    if data == "trade:pause":
        engine.set_paused(update.effective_chat.id, True)
        await query.message.reply_text("⏸️ تم إيقاف فتح الصفقات الافتراضية. تبقى الأرصدة وسجل الصفقات محفوظة.")
        await portfolio(update, context)
        return
    if data == "trade:resume":
        chat_id = update.effective_chat.id
        if context.job_queue is None:
            await query.message.reply_text("تعذر استئناف المحرك: خدمة الجدولة غير متاحة حالياً.")
            return
        engine.set_paused(chat_id, False)
        engine.set_auto_enabled(chat_id, True)
        schedule_auto_trade(context.application, chat_id)
        await query.message.reply_text(
            "▶️ استؤنف التداول التجريبي، وأُعيد تشغيل الرادار وفحص السوق تلقائياً. "
            "سيبدأ أول فحص خلال ثوانٍ ثم يتكرر كل 5 دقائق. الصفقات افتراضية فقط."
        )
        await portfolio(update, context)
        return
    if data == "menu:backtest":
        await query.message.reply_text("اختر اختباراً تاريخياً:", reply_markup=backtest_menu())
        return
    if data == "wallet:half":
        try:
            balance = engine.portfolio_balance(update.effective_chat.id)
            result = engine.withdraw_to_reserved_wallet(update.effective_chat.id, balance / 2)
            await query.message.reply_text(
                f"✅ تم التحويل الدفتري التجريبي: {result['withdrawn']:.2f} USDT\n"
                f"رصيد التداول المتبقي: {result['trading_balance']:.2f} USDT\n"
                f"المحفظة الاحتياطية: {result['wallet_balance']:.2f} USDT\n"
                "لم يتم إيقاف التداول أو تغيير حالة المحاكاة."
            )
        except ValueError as exc:
            await query.message.reply_text(str(exc))
        return
    if data == "wallet:custom":
        await query.message.reply_text(
            "لتحديد المبلغ يدوياً أرسل: /withdraw 5\n"
            "مثال: /withdraw 5 يحوّل 5 USDT افتراضية إلى المحفظة الاحتياطية. "
            "لا يتوقف الفحص أو التداول التجريبي."
        )
        return
    if data.startswith("run:backtest:"):
        context._args = data.split(":")[2:]
        await backtest(update, context)
        return
    routes = {
        "cmd:markets": markets, "cmd:cryptosignals": crypto_signals, "cmd:radar": radar,
        "cmd:quantbacktest": quantbacktest, "cmd:orderflow": orderflow,
        "cmd:portfolio": portfolio, "cmd:performance": performance,
        "cmd:trades": trades, "cmd:autostart": autostart,
        "cmd:autostop": autostop, "cmd:help": help_cmd,
    }
    handler = routes.get(data)
    if handler:
        context._args = []
        await handler(update, context)


def allowed(update: Update) -> bool:
    # Fail closed: never expose bot commands when the owner allow-list is missing.
    chat = update.effective_chat
    return bool(ADMIN_CHAT_ID) and chat is not None and str(chat.id) == ADMIN_CHAT_ID


async def guard(update: Update) -> bool:
    if not allowed(update):
        await update.effective_message.reply_text("هذا البوت خاص بالمستخدم المصرح له.")
        return False
    return True


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    await update.effective_message.reply_text(
        "🤖 AI CRYPTO HUNTER V2\nافتح الواجهة الرئيسية الملونة للوصول إلى جميع أقسام البوت. التداول تجريبي فقط ولا توجد أوامر حقيقية.",
        reply_markup=main_menu()
    )


async def myid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    chat_id = update.effective_chat.id
    await update.effective_message.reply_text(
        f"معرّف محادثتك Telegram هو: {chat_id}\n"
        "أضفه في GitHub Secrets باسم ADMIN_CHAT_ID لحصر البوت بحسابك."
    )


async def crypto_signals(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    message = await update.effective_message.reply_text("⏳ جارٍ فحص أزواج USDT من Binance Spot...")
    try:
        results, errors = await asyncio.to_thread(scan_market)
        await message.edit_text(format_report(results, errors))
    except Exception as exc:
        log.exception("Live crypto scan failed")
        await message.edit_text(f"تعذر إكمال الفحص الآن: {exc}\nحاول لاحقاً.")


async def radar(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    raw_limit = context.args[0] if context.args else "8"
    try:
        limit = int(raw_limit)
        if not 1 <= limit <= 10:
            raise ValueError
    except ValueError:
        await update.effective_message.reply_text("الصيغة: /radar 8 — عدد النتائج من 1 إلى 10.")
        return
    message = await update.effective_message.reply_text(
        "⏳ رادار AI Hunter يمسح أزواج USDT السائلة ويقيّم الإشارات الفنية...\n"
        "قد يستغرق الفحص بعض الوقت. تداول تجريبي فقط."
    )
    try:
        _, _, report = await asyncio.to_thread(run_radar, limit)
        await message.edit_text(report)
    except Exception as exc:
        log.exception("Opportunity radar scan failed")
        await message.edit_text(f"تعذر إكمال مسح الرادار: {exc}")


async def backtest(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    symbol = context.args[0].upper() if context.args else "BTCUSDT"
    interval = context.args[1] if len(context.args) > 1 else "1h"
    raw_limit = context.args[2] if len(context.args) > 2 else "500"
    try:
        limit = int(raw_limit)
        if not 100 <= limit <= 1000:
            raise ValueError
    except ValueError:
        await update.effective_message.reply_text("الصيغة: /backtest BTCUSDT 1h 500 — عدد الشموع من 100 إلى 1000.")
        return
    message = await update.effective_message.reply_text(
        f"⏳ جارٍ اختبار 3 استراتيجيات على {symbol} ({interval})... الاختبار تاريخي وافتراضي فقط."
    )
    try:
        candles = await asyncio.to_thread(fetch_closed_klines, symbol, interval, limit)
        results = await asyncio.to_thread(compare_strategies, candles)
        report = format_comparison(symbol, interval, candles, results)
        await message.edit_text(report)
    except Exception as exc:
        log.exception("Historical paper backtest failed")
        await message.edit_text(f"تعذر إكمال الاختبار: {exc}")


async def quantbacktest(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    symbol = context.args[0].upper() if context.args else "BTCUSDT"
    raw_limit = context.args[1] if len(context.args) > 1 else "1000"
    try:
        limit = int(raw_limit)
        if not 100 <= limit <= 1000:
            raise ValueError
    except ValueError:
        await update.effective_message.reply_text("الصيغة: /quantbacktest BTCUSDT 1000 — شموع الدقيقة من 100 إلى 1000.")
        return
    message = await update.effective_message.reply_text(
        f"⏳ جارٍ تشغيل مقارنة كمية لـ {symbol}: استراتيجيات الاتجاه مقابل سلم UP/DOWN لخمس دقائق. محاكاة فقط."
    )
    try:
        candles = await asyncio.to_thread(fetch_closed_klines, symbol, "1m", limit)
        baseline = await asyncio.to_thread(compare_strategies, candles)
        maker = await asyncio.to_thread(simulate_binary_ladder, candles)
        await message.edit_text(format_quant_comparison(symbol, candles, baseline, maker))
    except Exception as exc:
        log.exception("Quantitative paper comparison failed")
        await message.edit_text(f"تعذر إكمال المقارنة الكمية: {exc}")



async def orderflow(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    symbol = context.args[0].upper() if context.args else "BTCUSDT"
    raw_seconds = context.args[1] if len(context.args) > 1 else "30"
    try:
        seconds = int(raw_seconds)
        if not 10 <= seconds <= 60:
            raise ValueError
    except ValueError:
        await update.effective_message.reply_text("الصيغة: /orderflow BTCUSDT 30 — مدة الرصد من 10 إلى 60 ثانية.")
        return
    message = await update.effective_message.reply_text(
        f"⏳ أتصل ببيانات Binance العامة وأحلل دفتر الأوامر والصفقات لـ {symbol} لمدة {seconds} ثانية. تحليل ورقي فقط..."
    )
    try:
        metrics = await collect_orderflow(symbol, seconds)
        await message.edit_text(format_orderflow_report(metrics))
    except Exception as exc:
        log.exception("Live Binance order-flow analysis failed")
        await message.edit_text(f"تعذر تحليل تدفق الأوامر: {exc}")

async def scheduled_scan(context: ContextTypes.DEFAULT_TYPE):
    chat_id = context.job.chat_id
    try:
        results, errors = await asyncio.to_thread(scan_market)
        candidates = [row for row in results if row["signal"] in ("شراء محتمل", "اتجاه هابط")]
        if candidates:
            await context.bot.send_message(chat_id=chat_id, text=format_report(results, errors))
    except Exception:
        log.exception("Scheduled Binance scan failed")
        await context.bot.send_message(chat_id=chat_id, text="تعذر إكمال الفحص الدوري؛ سيُعاد المحاولة في الموعد التالي.")


async def auto_trade_tick(context: ContextTypes.DEFAULT_TYPE):
    chat_id = context.job.chat_id
    try:
        events = await asyncio.to_thread(engine.auto_cycle, chat_id)
        for event in events:
            await context.bot.send_message(chat_id=chat_id, text=event)
    except Exception:
        log.exception("Paper auto-trading cycle failed for chat %s", chat_id)


def schedule_auto_trade(application, chat_id):
    job_name = f"paper_auto_trade_{chat_id}"
    for job in application.job_queue.get_jobs_by_name(job_name):
        job.schedule_removal()
    application.job_queue.run_repeating(
        auto_trade_tick, interval=300, first=5, chat_id=chat_id, name=job_name
    )


async def restore_auto_jobs(application: Application):
    """Restore users' explicitly enabled paper auto-trading jobs after a restart."""
    if application.job_queue is None:
        log.error("JobQueue unavailable; paper auto-trading jobs cannot be restored")
        return
    enabled = engine.enabled_auto_accounts()
    for chat_id in enabled:
        schedule_auto_trade(application, chat_id)
    log.info("Restored paper auto-trading jobs for %s accounts", len(enabled))


async def autotradeon(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    if context.job_queue is None:
        await update.effective_message.reply_text("ميزة الجدولة غير متاحة حالياً.")
        return
    chat_id = update.effective_chat.id
    engine.set_auto_enabled(chat_id, True)
    schedule_auto_trade(context.application, chat_id)
    await update.effective_message.reply_text(
        "🤖 تم تشغيل محرك التداول الآلي التجريبي. يفحص السوق كل 5 دقائق، "
        "ويفتح صفقات افتراضية فقط عند تحقق الشروط. صفقة آلية واحدة فقط في كل مرة، "
        "وحجم الصفقة هو المبلغ الذي تحدده يدوياً من لوحة التداول. "
        "وقف الخسارة وهدف الربح يُداران آلياً. استخدم /autotradeoff للإيقاف."
    )


async def autotradeoff(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    chat_id = update.effective_chat.id
    engine.set_auto_enabled(chat_id, False)
    job_name = f"paper_auto_trade_{chat_id}"
    if context.job_queue is not None:
        jobs = context.job_queue.get_jobs_by_name(job_name)
        if engine.has_open_auto_positions(chat_id):
            if not jobs:
                schedule_auto_trade(context.application, chat_id)
        else:
            for job in jobs:
                job.schedule_removal()
    await update.effective_message.reply_text(
        "⏹️ تم إيقاف فتح الصفقات الآلية الجديدة. "
        "ستستمر مراقبة الصفقات الآلية المفتوحة لتطبيق وقف الخسارة وهدف الربح حتى إغلاقها."
    )


async def autostart(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    if context.job_queue is None:
        await update.effective_message.reply_text("ميزة الجدولة غير متاحة حالياً. تحقق من تثبيت إضافات job-queue.")
        return
    chat_id = update.effective_chat.id
    interval_minutes = max(15, min(1440, int(os.getenv("SCAN_INTERVAL_MINUTES", "60"))))
    job_name = f"binance_scan_{chat_id}"
    for job in context.job_queue.get_jobs_by_name(job_name):
        job.schedule_removal()
    context.job_queue.run_repeating(
        scheduled_scan, interval=interval_minutes * 60, first=5,
        chat_id=chat_id, name=job_name
    )
    await update.effective_message.reply_text(
        f"✅ بدأ الفحص الدوري لأسواق Binance Spot كل {interval_minutes} دقيقة. "
        "ستصلك رسالة عند ظهور إشارات وفق الشروط الفنية. استخدم /autostop لإيقافه."
    )


async def autostop(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    if context.job_queue is None:
        await update.effective_message.reply_text("ميزة الجدولة غير متاحة حالياً.")
        return
    job_name = f"binance_scan_{update.effective_chat.id}"
    jobs = context.job_queue.get_jobs_by_name(job_name)
    for job in jobs:
        job.schedule_removal()
    await update.effective_message.reply_text(
        "⏹️ تم إيقاف الفحص الدوري." if jobs else "لا يوجد فحص دوري نشط لهذه المحادثة."
    )


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    await update.effective_message.reply_text(
        "📚 الاختصارات\n"
        "/markets — أسعار السوق\n/cryptosignals — الإشارات\n"
        "/backtest BTCUSDT 1h 500 — اختبار الاستراتيجيات\n"
        "/quantbacktest BTCUSDT 1000 — الاختبار الكمي\n"
        "/radar 8 — رادار صيد الفرص\n"
        "/orderflow BTCUSDT 30 — تدفق الأوامر\n"
        "/portfolio — المحفظة | /trades — الصفقات\n"
        "/performance — الأداء | /autostart — التنبيهات\n"
        "/autostop — إيقاف التنبيهات\n"
        "للقائمة التفاعلية اكتب /start.",
        reply_markup=main_menu()
    )


async def markets(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    message = await update.effective_message.reply_text("⏳ جارٍ جلب أسعار Binance Spot الحقيقية...")
    try:
        rows = await asyncio.to_thread(get_market_tickers, 15)
        if not rows:
            await message.edit_text("لم تصل بيانات أسعار من Binance حالياً. حاول بعد قليل.")
            return
        lines = ["📊 أسعار Binance Spot الحقيقية — USDT", "السعر الحالي | تغير 24 ساعة | حجم التداول:"]
        for row in rows:
            lines.append(
                f"\n{row['symbol']} — {row['price']:.8g} USDT"
                f"\nالتغير: {row['change_pct']:+.2f}% | الحجم: {row['quote_volume']:,.0f} USDT"
            )
        lines.append("\nالبيانات مباشرة من Binance؛ التداول افتراضي فقط.")
        await message.edit_text("\n".join(lines))
    except Exception as exc:
        log.exception("Binance market prices failed")
        await message.edit_text(f"تعذر جلب الأسعار الحقيقية من Binance: {exc}")


async def signals(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await crypto_signals(update, context)


async def paperbuy(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    if len(context.args) != 3:
        await update.message.reply_text("الصيغة: /paperbuy BTCUSDT BUY 20")
        return
    market_id, outcome, raw_amount = context.args
    try:
        result = engine.buy(update.effective_chat.id, market_id.upper(), outcome.upper(), float(raw_amount))
        await update.message.reply_text(result)
    except Exception as exc:
        log.exception("Paper buy failed")
        await update.message.reply_text(f"تعذر تنفيذ الصفقة الافتراضية بسعر السوق الحقيقي: {exc}")


async def portfolio(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    chat_id = update.effective_chat.id
    account = engine._account(chat_id)
    paused = bool(account["paused"])
    rows = []
    if WEBAPP_URL:
        rows.append([InlineKeyboardButton("✨ فتح لوحة التداول الذهبية", web_app=WebAppInfo(url=WEBAPP_URL))])
    rows.extend([
        [InlineKeyboardButton("⏸️ إيقاف فتح الصفقات", callback_data="trade:pause"),
         InlineKeyboardButton("▶️ استئناف", callback_data="trade:resume")],
        [InlineKeyboardButton("💸 تحويل نصف الرصيد المتاح", callback_data="wallet:half"),
         InlineKeyboardButton("✍️ تحديد مبلغ", callback_data="wallet:custom")],
        [InlineKeyboardButton("⬅️ القائمة الرئيسية", callback_data="menu:home")],
    ])
    status = "⏸️ متوقف" if paused else "🟢 نشط"
    dashboard = (
        "🤖 AI CRYPTO HUNTER — التداول الآلي\n"
        f"الحالة: {status}\n\n"
        + engine.portfolio(chat_id)
        + "\n\nافتح لوحة الهاتف للحصول على الواجهة الرسومية التفاعلية. "
        "الأرصدة من المحاكاة التجريبية فقط."
    )
    await update.effective_message.reply_text(dashboard, reply_markup=InlineKeyboardMarkup(rows))


async def withdraw(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    if len(context.args) != 1:
        await update.effective_message.reply_text("الصيغة: /withdraw 5 — مبلغ افتراضي بعملة USDT.")
        return
    try:
        result = engine.withdraw_to_reserved_wallet(update.effective_chat.id, float(context.args[0]))
        await update.effective_message.reply_text(
            f"✅ تم التحويل الدفتري التجريبي: {result['withdrawn']:.2f} USDT\n"
            f"رصيد التداول المتبقي: {result['trading_balance']:.2f} USDT\n"
            f"المحفظة الاحتياطية: {result['wallet_balance']:.2f} USDT\n"
            "استمر الفحص والتداول التجريبي دون إيقاف."
        )
    except (ValueError, TypeError) as exc:
        await update.effective_message.reply_text(f"تعذر التحويل: {exc}")


_PAPER_BACKUP_LAST_REQUEST = {}

async def paperbackup(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Send an integrity-checked SQLite online backup only to the authorized owner."""
    if not await guard(update):
        return
    chat_id = update.effective_chat.id
    now = time.monotonic()
    previous = _PAPER_BACKUP_LAST_REQUEST.get(chat_id, 0)
    if now - previous < 3600:
        await update.effective_message.reply_text("يمكن إنشاء نسخة احتياطية واحدة كل ساعة.")
        return
    _PAPER_BACKUP_LAST_REQUEST[chat_id] = now
    fd, path = tempfile.mkstemp(prefix="paper-ledger-", suffix=".sqlite3")
    os.close(fd)
    try:
        result = await asyncio.to_thread(engine.backup_database, path)
        if result.get("integrity") != "ok" or result.get("bytes", 0) <= 0:
            raise RuntimeError("Backup verification failed.")
        if result["bytes"] > 20 * 1024 * 1024:
            raise RuntimeError("Backup exceeds the safe Telegram transfer limit.")
        with open(path, "rb") as snapshot:
            await update.effective_message.reply_document(
                document=snapshot,
                filename="ai_crypto_hunter_paper_backup.sqlite3",
                caption=(
                    "نسخة احتياطية موثقة لدفتر التداول التجريبي. "
                    "احتفظ بها في مكان خاص وآمن؛ لا ترسلها لأي شخص. "
                    "لم يتم تغيير الرصيد أو الصفقات."
                ),
                read_timeout=60,
                write_timeout=60,
                connect_timeout=30,
            )
    except Exception:
        log.exception("Owner paper-ledger backup export failed.")
        await update.effective_message.reply_text(
            "تعذر إنشاء أو إرسال النسخة الاحتياطية الآن. لم يتم تعديل دفتر التداول."
        )
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


async def trades(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    await update.message.reply_text(engine.trades(update.effective_chat.id))


async def sell(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    if len(context.args) != 1:
        await update.message.reply_text("الصيغة: /sell POSITION_ID")
        return
    try:
        await update.message.reply_text(engine.sell(update.effective_chat.id, int(context.args[0])))
    except (ValueError, KeyError) as exc:
        await update.message.reply_text(f"تعذر الإغلاق الافتراضي: {exc}")


async def performance(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    await update.message.reply_text(engine.performance(update.effective_chat.id))


async def risk(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    if len(context.args) != 1:
        await update.message.reply_text("حد الصفقة الحالي: استخدم /risk 2 لتحديد 2% من الرصيد.")
        return
    try:
        await update.message.reply_text(engine.set_risk(update.effective_chat.id, float(context.args[0])))
    except ValueError as exc:
        await update.message.reply_text(str(exc))


async def stop(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    engine.set_paused(update.effective_chat.id, True)
    await update.message.reply_text("⛔ تم إيقاف فتح الصفقات الافتراضية.")


async def resume(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    engine.set_paused(update.effective_chat.id, False)
    await update.message.reply_text("▶️ استؤنفت المحاكاة الافتراضية.")


async def resetdemo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return
    engine.reset(update.effective_chat.id)
    await update.message.reply_text("تمت إعادة المحفظة التجريبية إلى 10 USDT افتراضية وحذف صفقاتها.")


def main():
    if not TOKEN:
        raise SystemExit("Missing TELEGRAM_BOT_TOKEN environment variable")
    app = Application.builder().token(TOKEN).post_init(restore_auto_jobs).build()
    # Fibonacci-inspired hierarchy: one primary action, then paired analysis shortcuts.
    app.add_handler(CallbackQueryHandler(button_router))
    for command, handler in [
        ("start", start), ("help", help_cmd), ("myid", myid), ("menu", start),
        ("cryptosignals", crypto_signals), ("radar", radar), ("backtest", backtest), ("quantbacktest", quantbacktest),
        ("autostart", autostart), ("autostop", autostop), ("markets", markets), ("orderflow", orderflow),
        ("signals", signals), ("paperbuy", paperbuy), ("portfolio", portfolio),
        ("trades", trades), ("sell", sell), ("performance", performance), ("withdraw", withdraw),
        ("risk", risk), ("stop", stop), ("resume", resume), ("resetdemo", resetdemo), ("paperbackup", paperbackup)
    ]:
        app.add_handler(CommandHandler(command, handler))
    log.info("AI Crypto Hunter V2 paper-only Telegram bot starting")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
