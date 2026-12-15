import asyncio
import logging
import os
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes
from dotenv import load_dotenv
from simulator import PaperEngine, DEMO_MARKETS
from crypto_scanner import scan_market, format_report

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
        "لا يوجد اتصال بمنصة تداول ولا أموال حقيقية.\n"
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

async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update): return
    await update.message.reply_text(
        "📚 أوامر البوت\n"
        "/markets — أسواق تجريبية وهمية\n"
        "/cryptosignals — فحص حقيقي لأسعار Binance والمؤشرات الفنية\n"
        "/myid — عرض معرّف محادثتك لتأمين البوت\n"
        "/signals — أسواق افتراضية تعليمية\n"
        "/paperbuy ID YES|NO AMOUNT — شراء افتراضي\n"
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
    lines = ["📊 أسواق تعليمية اصطناعية (ليست أسعاراً حقيقية):"]
    for m in DEMO_MARKETS.values():
        lines.append(f"\n{m['id']} — {m['question']}\nYES: {m['yes']:.2f} | NO: {m['no']:.2f}")
    await update.message.reply_text("\n".join(lines))

async def signals(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update): return
    lines = ["🔎 إشارات توضيحية فقط — لا تمثل توصيات أو بيانات سوق حقيقية:"]
    for m in DEMO_MARKETS.values():
        gap = abs(m["yes"] - 0.5)
        label = "ميل افتراضي YES" if m["yes"] > 0.5 else "ميل افتراضي NO"
        lines.append(f"\n{m['id']} | {label} | السعر التجريبي {m['yes']:.2f} | بُعد عن 0.50: {gap:.2f}")
    await update.message.reply_text("\n".join(lines))

async def paperbuy(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update): return
    if len(context.args) != 3:
        await update.message.reply_text("الصيغة: /paperbuy DEMO01 YES 20")
        return
    market_id, outcome, raw_amount = context.args
    try:
        result = engine.buy(update.effective_chat.id, market_id.upper(), outcome.upper(), float(raw_amount))
        await update.message.reply_text(result)
    except (ValueError, KeyError) as exc:
        await update.message.reply_text(f"تعذر تنفيذ الصفقة الافتراضية: {exc}")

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
        ("cryptosignals", crypto_signals), ("markets", markets),
        ("signals", signals), ("paperbuy", paperbuy), ("portfolio", portfolio),
        ("trades", trades), ("sell", sell), ("performance", performance),
        ("risk", risk), ("stop", stop), ("resume", resume), ("resetdemo", resetdemo)
    ]:
        app.add_handler(CommandHandler(command, handler))
    log.info("AI Trading Hunter Telegram paper bot starting")
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
