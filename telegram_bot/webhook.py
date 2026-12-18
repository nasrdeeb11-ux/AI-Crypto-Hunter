import asyncio
import hashlib
import hmac
import json
import logging
import os
import time
from pathlib import Path
from urllib.parse import parse_qsl

import telegram.ext._updater as ptb_updater
import tornado.web
from telegram import Update
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, MessageHandler, filters
from telegram.ext._utils.webhookhandler import WebhookAppClass

import bot
from backtester import fetch_closed_klines

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
# httpx logs full Telegram Bot API URLs at INFO, which contain the bot token.
# Keep those URLs out of Render logs; never expose credentials in request logs.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
log = logging.getLogger("ai-trading-hunter-webhook")

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "").strip()
BASE_URL = os.getenv("RENDER_EXTERNAL_URL", "").rstrip("/")
PORT = int(os.getenv("PORT", "10000"))
WEBHOOK_PATH = "telegram"


class HealthHandler(tornado.web.RequestHandler):
    """Simple public health check for hosting monitors."""

    def get(self):
        self.set_header("Content-Type", "text/plain; charset=utf-8")
        self.set_header("Cache-Control", "no-store")
        self.write("ok")



def validate_webapp_init_data(init_data):
    """Validate Telegram Mini App initData and return the authenticated user."""
    if not init_data or not TOKEN:
        raise ValueError("افتح اللوحة من داخل Telegram لتأكيد هويتك.")
    fields = dict(parse_qsl(init_data, keep_blank_values=True))
    received_hash = fields.pop("hash", "")
    if not received_hash:
        raise ValueError("بيانات جلسة Telegram غير مكتملة.")
    try:
        auth_date = int(fields.get("auth_date", "0"))
    except ValueError as exc:
        raise ValueError("تاريخ جلسة Telegram غير صالح.") from exc
    if not auth_date or abs(time.time() - auth_date) > 86400:
        raise ValueError("انتهت صلاحية جلسة Telegram؛ أعد فتح اللوحة.")
    check_string = "\n".join(f"{key}={fields[key]}" for key in sorted(fields))
    secret_key = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    expected_hash = hmac.new(secret_key, check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_hash, received_hash):
        raise ValueError("تعذر التحقق من جلسة Telegram.")
    user = json.loads(fields.get("user", "{}"))
    user_id = int(user.get("id", 0))
    if not user_id:
        raise ValueError("تعذر تحديد حساب Telegram.")
    if bot.ADMIN_CHAT_ID and str(user_id) != bot.ADMIN_CHAT_ID:
        raise ValueError("هذا التطبيق مخصص للمستخدم المصرح له فقط.")
    return user_id


class MiniAppHandler(tornado.web.RequestHandler):
    def get(self):
        self.set_header("Content-Type", "text/html; charset=utf-8")
        self.set_header("Cache-Control", "no-store")
        self.write(Path(__file__).with_name("webapp.html").read_text(encoding="utf-8"))


class DashboardAPIHandler(tornado.web.RequestHandler):
    def set_default_headers(self):
        self.set_header("Content-Type", "application/json; charset=utf-8")
        self.set_header("Cache-Control", "no-store")

    async def post(self):
        try:
            payload = json.loads(self.request.body or b"{}")
            init_data = payload.get("init_data", "")
            log.warning("Mini App auth diagnostics: init_data_present=%s init_data_length=%s bot_token_present=%s", bool(init_data), len(init_data) if isinstance(init_data, str) else -1, bool(TOKEN))
            chat_id = validate_webapp_init_data(init_data)
            action = payload.get("action", "refresh")
            if action == "pause":
                bot.engine.set_paused(chat_id, True)
                data = {"message": "تم إيقاف فتح الصفقات الافتراضية."}
            elif action == "resume":
                bot.engine.set_paused(chat_id, False)
                bot.engine.set_auto_enabled(chat_id, True)
                application = getattr(bot, "application", None)
                if application is None or application.job_queue is None:
                    raise RuntimeError("جدولة التداول الآلي غير متاحة حالياً.")
                bot.schedule_auto_trade(application, chat_id)
                data = {"message": "استؤنف التداول التجريبي وبدأ فحص الرادار والسوق بالتزامن كل 5 دقائق."}
            elif action == "withdraw_profit":
                result = await asyncio.to_thread(
                    bot.engine.withdraw_profit_percent, chat_id, payload.get("percent")
                )
                data = {"message": f"تم تحويل {result['withdrawn']:.4f} USDT افتراضية إلى الاحتياطي."}
            elif action == "set_trade_amount":
                amount = await asyncio.to_thread(
                    bot.engine.set_auto_trade_amount, chat_id, payload.get("amount")
                )
                data = {"message": f"تم تحديد حجم الصفقة الجديدة على {amount:.4f} USDT افتراضية."}
            elif action == "market_chart":
                symbol = str(payload.get("symbol", "BTCUSDT")).upper()
                interval = str(payload.get("interval", "1h"))
                if symbol not in {"BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT"}:
                    raise ValueError("اختر زوجاً من القائمة المدعومة.")
                if interval not in {"15m", "1h", "4h"}:
                    raise ValueError("الفترة الزمنية غير مدعومة.")
                candles = await asyncio.to_thread(fetch_closed_klines, symbol, interval, 120)
                data = {
                    "symbol": symbol,
                    "interval": interval,
                    "candles": [
                        {
                            "time": int(row["close_time"] // 1000),
                            "open": row["open"],
                            "high": row["high"],
                            "low": row["low"],
                            "close": row["close"],
                        }
                        for row in candles
                    ],
                    "message": "شموع Binance Spot المغلقة — بيانات سوق حقيقية، دون تنفيذ أوامر.",
                }
            elif action == "radar_scan":
                from crypto_scanner import scan_market
                results, errors = await asyncio.to_thread(scan_market)
                buys = [row for row in results if row.get("signal") == "شراء محتمل"]
                qualified = [row for row in buys if float(row.get("score", 0)) >= 75
                             and float(row.get("quote_volume", 0)) >= 5_000_000
                             and row.get("stop_loss") is not None
                             and len(row.get("targets", [])) >= 2]
                top = sorted(results, key=lambda row: (float(row.get("score", 0)),
                            float(row.get("quote_volume", 0))), reverse=True)[:5]
                data = {
                    "scanned": len(results), "buy_count": len(buys),
                    "qualified_count": len(qualified),
                    "message": f"تم تحليل {len(results)} زوجاً؛ تعذر تحليل {len(errors)} زوجاً. الرادار يعرض فرصاً ولا يفتح صفقات.",
                    "top": [{"symbol": row["symbol"], "price": row["price"],
                             "signal": row["signal"], "score": row["score"],
                             "rsi": row["rsi"], "volume_ratio": row["volume_ratio"],
                             "reason": ("اجتازت شروط محرك التداول" if row in qualified else
                                        "تحتاج تأكيداً إضافياً قبل الدخول")}
                            for row in top]
                }
            elif action == "refresh":
                data = {}
            else:
                raise ValueError("طلب غير معروف.")
            data["snapshot"] = await asyncio.to_thread(bot.engine.dashboard_snapshot, chat_id)
            self.write(json.dumps({"ok": True, "data": data}, ensure_ascii=False))
        except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
            self.set_status(400)
            self.write(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        except Exception:
            log.exception("Mini App dashboard request failed")
            self.set_status(500)
            self.write(json.dumps({"ok": False, "error": "تعذر تحميل بيانات اللوحة حالياً."}, ensure_ascii=False))


class HealthWebhookApp(WebhookAppClass):
    """Keep PTB's secure Telegram route and add a separate health route."""

    def __init__(self, webhook_path, bot, update_queue, secret_token=None):
        super().__init__(webhook_path, bot, update_queue, secret_token)
        self.add_handlers(r".*$", [(r"/health/?", HealthHandler), (r"/app/?", MiniAppHandler), (r"/api/dashboard/?", DashboardAPIHandler)])


# PTB's run_webhook creates its Tornado app through this module-level class.
# Extend that app so both /telegram and /health share Render's assigned port.
ptb_updater.WebhookAppClass = HealthWebhookApp


async def webapp_data_handler(update, context):
    if not await bot.guard(update):
        return
    data = (update.effective_message.web_app_data.data or "").strip()
    if data == "help":
        await bot.help_cmd(update, context)
        return
    if data.startswith("page:"):
        section = data.split(":", 1)[1]
        if section == "portfolio":
            await bot.portfolio(update, context)
            return
        page = bot.section_page(section)
        if page:
            await update.effective_message.reply_text(page[0], reply_markup=page[1])
        else:
            await update.effective_message.reply_text("القسم غير متاح حالياً.")
        return
    await update.effective_message.reply_text("لم أتعرف على القسم المطلوب. أرسل /start لفتح القائمة.")

def main():
    if not TOKEN:
        raise SystemExit("Missing TELEGRAM_BOT_TOKEN environment variable")
    if not WEBHOOK_SECRET:
        raise SystemExit("Missing WEBHOOK_SECRET environment variable")
    if not BASE_URL:
        raise SystemExit("Missing RENDER_EXTERNAL_URL environment variable")

    app = Application.builder().token(TOKEN).post_init(bot.restore_auto_jobs).build()
    bot.application = app
    app.add_handler(CallbackQueryHandler(bot.button_router))
    app.add_handler(MessageHandler(filters.StatusUpdate.WEB_APP_DATA, webapp_data_handler))

    handlers = [
        ("start", bot.start), ("help", bot.help_cmd), ("myid", bot.myid),
        ("cryptosignals", bot.crypto_signals), ("radar", bot.radar),
        ("backtest", bot.backtest), ("quantbacktest", bot.quantbacktest),
        ("orderflow", bot.orderflow), ("withdraw", bot.withdraw),
        ("autostart", bot.autostart),
        ("autostop", bot.autostop), ("autotradeon", bot.autotradeon),
        ("autotradeoff", bot.autotradeoff), ("markets", bot.markets),
        ("signals", bot.signals), ("paperbuy", bot.paperbuy), ("portfolio", bot.portfolio),
        ("trades", bot.trades), ("sell", bot.sell), ("performance", bot.performance),
        ("risk", bot.risk), ("stop", bot.stop), ("resume", bot.resume),
        ("resetdemo", bot.resetdemo),
    ]
    for command, handler in handlers:
        app.add_handler(CommandHandler(command, handler))

    webhook_url = f"{BASE_URL}/{WEBHOOK_PATH}"
    log.info("Starting Telegram webhook server at %s", webhook_url)
    log.info("Health check available at %s/health", BASE_URL)
    app.run_webhook(
        listen="0.0.0.0",
        port=PORT,
        url_path=WEBHOOK_PATH,
        webhook_url=webhook_url,
        secret_token=WEBHOOK_SECRET,
        allowed_updates=Update.ALL_TYPES,
    )


if __name__ == "__main__":
    main()
