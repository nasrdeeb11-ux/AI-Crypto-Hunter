import asyncio
import logging
import os
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes
from dotenv import load_dotenv
from simulator import PaperEngine
from crypto_scanner import scan_market, format_report, get_market_tickers

load_dotenv()
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
ADMIN_CHAT_ID = os.getenv("ADMIN_CHAT_ID", "").strip()
DB_PATH = os.getenv("DB_PATH", "paper_trading.db")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("ai-trading-hunter")
engine = PaperEngine(DB_PATH)

def allowed(update: Update) -> bool:
    if not ADMIN_CHAT_ID:
        return True
    return str(update.effective_chat.id) == ADMIN_CHAT_ID

async def guard(update: Update) -> bool:
    if not allowed(update):
        await update.effective_message.reply_text("هذا البوت خاص بالمستخدم المصرح له.")
        return False
    return True

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update): return
    await update.message.reply_text(
        "🤖 AI Trading Hunter — وضع المحاكاة التعليمية\n\n"
        "الأسعار والبيانات من Binance Spot مباشرة، والصفقات افتراضية دون أموال حقيقية.\n"
        "استخدم /help لعرض الأوامر."
    )

async def myid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    await update.effective_message.reply_text(
        f"معرّف محادثتك Telegram هو: {chat_id}\n"
        "أضفه في GitHub Secrets باسم ADMIN_CHAT_ID لحصر البوت بحسابك."
    )

async def crypto_signals(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update): return
    message = await update.effective_message.reply_text("⏳ جارٍ فحص أزواج USDT من Binance Spot...")
    try:
        results, errors = await asyncio.to_thread(scan_market)
        await message.edit_text(format_report(results, errors))
    except Exception as exc:
        log.exception("Live crypto scan failed")
        await message.edit_text(f"تعذر إكمال الفحص الآن: {exc}\nحاول لاحقاً.")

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


async def autostart(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update): return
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
    if not await guard(update): return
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
    if not await guard(update): return
    await update.message.reply_text(
        "📚 أوامر البوت\n"
        "/markets — أسعار حقيقية مباشرة من Binance Spot\n"
        "/cryptosignals — أفضل 5 فرص شراء مع الأهداف والمخاطرة من Binance\n"
        "/autostart — تشغيل الفحص الدوري والإشعارات\n"
        "/autostop — إيقاف الفحص الدوري\n"
        "/myid — عرض معرّف محادثتك لتأمين البوت\n"
        "/signals — تحليل وإشارات مبنية على أسعار Binance الحقيقية\n"
        "/paperbuy SYMBOL BUY AMOUNT — شراء افتراضي (مثال: /paperbuy BTCUSDT BUY 20)\n"
        "/portfolio — المحفظة الافتراضية\n"
        "/trades — الصفقات المفتوحة\n"
        "/sell POSITION_ID — إغلاق صفقة افتراضية\n"
        "/performance — ملخص الأداء\n"
        "/risk PERCENT — حد الصفقة كنسبة من الرصيد (مثلاً /risk 2)\n"
        "/stop — إيقاف فتح صفقات افتراضية\n"
        "/resume — استئناف المحاكاة\n"
        "/resetdemo — إعادة المحفظة التجريبية إلى 1000"
    )

async def markets(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update): return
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
        lines.append("\nالبيانات مباشرة من Binance؛ قد تتغير لحظة بلحظة. التداول افتراضي فقط.")
        await message.edit_text("\n".join(lines))
    except Exception as exc:
        log.exception("Binance market prices failed")
        await message.edit_text(f"تعذر جلب الأسعار الحقيقية من Binance: {exc}")

async def signals(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await crypto_signals(update, context)

async def paperbuy(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update): return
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
    if not await guard(update): return
    await update.message.reply_text(engine.portfolio(update.effective_chat.id))

async def trades(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update): return
    await update.message.reply_text(engine.trades(update.effective_chat.id))

async def sell(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update): return
    if len(context.args) != 1:
        await update.message.reply_text("الصيغة: /sell POSITION_ID")
        return
    try:
        await update.message.reply_text(engine.sell(update.effective_chat.id, int(context.args[0])))
    except (ValueError, KeyError) as exc:
        await update.message.reply_text(f"تعذر الإغلاق الافتراضي: {exc}")

async def performance(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update): return
    await update.message.reply_text(engine.performance(update.effective_chat.id))

async def risk(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update): return
    if len(context.args) != 1:
        await update.message.reply_text("حد الصفقة الحالي: استخدم /risk 2 لتحديد 2% من الرصيد.")
        return
    try:
        await update.message.reply_text(engine.set_risk(update.effective_chat.id, float(context.args[0])))
    except ValueError as exc:
        await update.message.reply_text(str(exc))

async def stop(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update): return
    engine.set_paused(update.effective_chat.id, True)
    await update.message.reply_text("⛔ تم إيقاف فتح الصفقات الافتراضية.")

async def resume(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update): return
    engine.set_paused(update.effective_chat.id, False)
    await update.message.reply_text("▶️ استؤنفت المحاكاة الافتراضية.")

async def resetdemo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update): return
    engine.reset(update.effective_chat.id)
    await update.message.reply_text("تمت إعادة المحفظة التجريبية إلى 1000 وحدة افتراضية وحذف صفقاتها.")

def main():
    if not TOKEN:
        raise SystemExit("Missing TELEGRAM_BOT_TOKEN environment variable")
    app = Application.builder().token(TOKEN).build()
    for command, handler in [
        ("start", start), ("help", help_cmd), ("myid", myid),
        ("cryptosignals", crypto_signals), ("autostart", autostart), ("autostop", autostop), ("markets", markets),
        ("signals", signals), ("paperbuy", paperbuy), ("portfolio", portfolio),
        ("trades", trades), ("sell", sell), ("performance", performance),
        ("risk", risk), ("stop", stop), ("resume", resume), ("resetdemo", resetdemo)
    ]:
        app.add_handler(CommandHandler(command, handler))
    log.info("AI Trading Hunter Telegram paper bot starting")
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
