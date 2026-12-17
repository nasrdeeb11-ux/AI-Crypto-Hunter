import asyncio
import hashlib
import hmac
import json
import logging
import os
from pathlib import Path
from urllib.parse import parse_qsl

import telegram.ext._updater as ptb_updater
import tornado.web
from telegram import Update
from telegram.ext import Application, CommandHandler
from telegram.ext._utils.webhookhandler import WebhookAppClass

import bot

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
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


class HealthWebhookApp(WebhookAppClass):
    """Keep PTB's secure Telegram route and add a separate health route."""

    def __init__(self, webhook_path, bot, update_queue, secret_token=None):
        super().__init__(webhook_path, bot, update_queue, secret_token)
        self.add_handlers(r".*$", [(r"/health/?", HealthHandler), (r"/app/?", MiniAppHandler), (r"/api/dashboard/?", DashboardAPIHandler)])


# PTB's run_webhook creates its Tornado app through this module-level class.
# Extend that app so both /telegram and /health share Render's assigned port.
ptb_updater.WebhookAppClass = HealthWebhookApp


def main():
    if not TOKEN:
        raise SystemExit("Missing TELEGRAM_BOT_TOKEN environment variable")
    if not WEBHOOK_SECRET:
        raise SystemExit("Missing WEBHOOK_SECRET environment variable")
    if not BASE_URL:
        raise SystemExit("Missing RENDER_EXTERNAL_URL environment variable")

    app = Application.builder().token(TOKEN).build()

    handlers = [
        ("start", bot.start), ("help", bot.help_cmd), ("myid", bot.myid),
        ("cryptosignals", bot.crypto_signals), ("autostart", bot.autostart),
        ("autostop", bot.autostop), ("markets", bot.markets),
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
