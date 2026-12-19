import asyncio
import hashlib
import hmac
import json
import logging
import math
import os
import re
import time
from collections import deque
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
TRADINGVIEW_WEBHOOK_SECRET = os.getenv("TRADINGVIEW_WEBHOOK_SECRET", "").strip()
TRADINGVIEW_ALERTS = deque(maxlen=50)
TRADINGVIEW_ALERT_IDS = set()
TRADINGVIEW_ALERT_RATE = {}
DASHBOARD_REQUEST_RATE = {}
# TradingView accepts any syntactically valid Binance Spot USDT pair.
TRADINGVIEW_SYMBOL_PATTERN = re.compile(r"^[A-Z0-9]{2,24}USDT$")
LIQUIDITY_COLLECTOR_TASK = None


async def liquidity_collector_loop():
    """Sample the five most liquid Spot pairs while the free web service is awake."""
    from crypto_scanner import discover_symbols, capture_liquidity_heatmap
    from liquidity_history import initialize_database, save_observation, evaluate_pending

    try:
        await asyncio.to_thread(initialize_database)
        log.info("Liquidity history database initialized; collector active.")
    except Exception:
        log.exception("Liquidity history database unavailable; collector stopped.")
        return

    while True:
        try:
            universe = await asyncio.to_thread(discover_symbols, 5)
            symbols = [symbol for symbol, _ in universe]
            captures = await asyncio.gather(
                *(capture_liquidity_heatmap(symbol, duration=6.0, frame_interval=0.5, levels=24)
                  for symbol in symbols),
                return_exceptions=True,
            )
            saved = 0
            for result in captures:
                if isinstance(result, Exception):
                    log.warning("Liquidity capture failed: %s", str(result)[:180])
                    continue
                try:
                    await asyncio.to_thread(save_observation, result)
                    saved += 1
                except Exception:
                    log.exception("Could not persist liquidity observation for %s", result.get("symbol"))
            evaluated = await asyncio.to_thread(evaluate_pending)
            log.info("Liquidity history cycle: saved=%s evaluated=%s symbols=%s",
                     saved, evaluated, len(symbols))
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Liquidity history cycle failed.")
        await asyncio.sleep(60)


def ensure_liquidity_collector():
    global LIQUIDITY_COLLECTOR_TASK
    if not os.getenv("DATABASE_URL", "").strip():
        return False
    if LIQUIDITY_COLLECTOR_TASK is None or LIQUIDITY_COLLECTOR_TASK.done():
        LIQUIDITY_COLLECTOR_TASK = asyncio.create_task(liquidity_collector_loop())
    return True


class HealthHandler(tornado.web.RequestHandler):
    """Simple public health check for hosting monitors."""

    def get(self):
        self.set_header("Content-Type", "text/plain; charset=utf-8")
        self.set_header("Cache-Control", "no-store")
        self.write("ok")




def _allow_rate(store, key, limit, window_seconds, now=None, max_keys=1024):
    now = time.time() if now is None else now
    recent = [stamp for stamp in store.get(key, []) if 0 <= now - stamp < window_seconds]
    if len(recent) >= limit:
        store[key] = recent
        return False
    recent.append(now)
    if key not in store and len(store) >= max_keys:
        oldest_key = min(store, key=lambda item: max(store[item], default=0))
        store.pop(oldest_key, None)
    store[key] = recent
    return True


def _security_headers(handler):
    handler.set_header("X-Content-Type-Options", "nosniff")
    handler.set_header("Referrer-Policy", "strict-origin-when-cross-origin")
    handler.set_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    handler.set_header("Cache-Control", "no-store")


def validate_webapp_init_data(init_data):
    """Validate Telegram Mini App initData and return the authenticated user."""
    if not isinstance(init_data, str) or not init_data or len(init_data) > 16384 or not TOKEN:
        raise ValueError("افتح اللوحة من داخل Telegram لتأكيد هويتك.")
    try:
        pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True, max_num_fields=32)
    except ValueError as exc:
        raise ValueError("بيانات جلسة Telegram غير صالحة.") from exc
    if len({key for key, _ in pairs}) != len(pairs):
        raise ValueError("بيانات جلسة Telegram تحتوي حقولاً مكررة.")
    fields = dict(pairs)
    received_hash = fields.pop("hash", "")
    if not received_hash:
        raise ValueError("بيانات جلسة Telegram غير مكتملة.")
    try:
        auth_date = int(fields.get("auth_date", "0"))
    except ValueError as exc:
        raise ValueError("تاريخ جلسة Telegram غير صالح.") from exc
    now = time.time()
    if not auth_date or auth_date > now + 60 or now - auth_date > 3600:
        raise ValueError("انتهت صلاحية جلسة Telegram أو أن توقيتها غير صالح؛ أعد فتح اللوحة.")
    check_string = "\n".join(f"{key}={fields[key]}" for key in sorted(fields))
    secret_key = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    expected_hash = hmac.new(secret_key, check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_hash, received_hash):
        raise ValueError("تعذر التحقق من جلسة Telegram.")
    try:
        user = json.loads(fields.get("user", "{}"))
        if not isinstance(user, dict):
            raise ValueError("بيانات المستخدم غير صالحة.")
        user_id = int(user.get("id", 0))
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        raise ValueError("بيانات حساب Telegram غير صالحة.") from exc
    if not user_id:
        raise ValueError("تعذر تحديد حساب Telegram.")
    if not bot.ADMIN_CHAT_ID or str(user_id) != bot.ADMIN_CHAT_ID:
        raise ValueError("هذا التطبيق مخصص لحساب المالك المصرح به فقط؛ تحقق من إعداد ADMIN_CHAT_ID.")
    return user_id


class TradingViewAlertHandler(tornado.web.RequestHandler):
    """Receive TradingView alerts for radar display only; never place orders."""

    def set_default_headers(self):
        _security_headers(self)
        self.set_header("Content-Type", "application/json; charset=utf-8")

    def post(self):
        if not TRADINGVIEW_WEBHOOK_SECRET:
            self.set_status(503)
            self.write({"ok": False, "error": "TradingView webhook is not configured."})
            return
        if len(self.request.body or b"") > 8192:
            self.set_status(413)
            self.write({"ok": False, "error": "Payload too large."})
            return
        try:
            payload = json.loads(self.request.body or b"{}")
            if not isinstance(payload, dict):
                raise ValueError("Payload must be a JSON object.")
            supplied_secret = str(payload.get("secret", ""))
            if not hmac.compare_digest(supplied_secret, TRADINGVIEW_WEBHOOK_SECRET):
                self.set_status(401)
                self.write({"ok": False, "error": "Unauthorized."})
                return
            now = time.time()
            client_ip = self.request.remote_ip or "unknown"
            if not _allow_rate(TRADINGVIEW_ALERT_RATE, client_ip, 20, 60, now):
                self.set_status(429)
                self.write({"ok": False, "error": "Rate limit exceeded."})
                return
            alert_id = str(payload.get("alert_id", "")).strip()
            symbol = str(payload.get("symbol", "")).upper().strip()
            side = str(payload.get("action", "")).upper().strip()
            if not alert_id or len(alert_id) > 120:
                raise ValueError("alert_id is required.")
            if not TRADINGVIEW_SYMBOL_PATTERN.fullmatch(symbol) or len(symbol) <= 4:
                raise ValueError("Use a Binance Spot USDT pair, e.g. BTCUSDT.")
            if side not in {"BUY", "SELL"}:
                raise ValueError("action must be BUY or SELL.")
            if alert_id in TRADINGVIEW_ALERT_IDS:
                self.write({"ok": True, "duplicate": True})
                return
            timestamp = float(payload.get("timestamp", 0))
            if timestamp > 10000000000:
                timestamp /= 1000
            if not math.isfinite(timestamp) or timestamp <= 0 or abs(now - timestamp) > 300:
                raise ValueError("Alert timestamp is stale or invalid.")
            price = float(payload.get("price", 0))
            if not math.isfinite(price) or price <= 0:
                raise ValueError("Invalid alert price.")
            alert = {
                "id": alert_id, "symbol": symbol, "action": side,
                "price": price, "time": int(timestamp),
                "timeframe": str(payload.get("timeframe", ""))[:12],
                "comparison": "بانتظار مقارنة الرادار",
            }
            if len(TRADINGVIEW_ALERTS) == TRADINGVIEW_ALERTS.maxlen:
                TRADINGVIEW_ALERT_IDS.discard(TRADINGVIEW_ALERTS[-1]["id"])
            TRADINGVIEW_ALERTS.appendleft(alert)
            TRADINGVIEW_ALERT_IDS.add(alert_id)
            self.write({"ok": True, "received": True, "display": "radar"})
        except (ValueError, TypeError, json.JSONDecodeError):
            self.set_status(400)
            self.write({"ok": False, "error": "Invalid TradingView alert payload."})


class MiniAppHandler(tornado.web.RequestHandler):
    def get(self):
        _security_headers(self)
        self.set_header("Content-Type", "text/html; charset=utf-8")
        self.write(Path(__file__).with_name("webapp.html").read_text(encoding="utf-8"))


class DashboardAPIHandler(tornado.web.RequestHandler):
    def set_default_headers(self):
        _security_headers(self)
        self.set_header("Content-Type", "application/json; charset=utf-8")

    async def post(self):
        if len(self.request.body or b"") > 32768:
            self.set_status(413)
            self.write(json.dumps({"ok": False, "error": "Payload too large."}, ensure_ascii=False))
            return
        client_ip = self.request.remote_ip or "unknown"
        if not _allow_rate(DASHBOARD_REQUEST_RATE, client_ip, 90, 60):
            self.set_status(429)
            self.write(json.dumps({"ok": False, "error": "طلبات كثيرة؛ حاول بعد قليل."}, ensure_ascii=False))
            return
        try:
            payload = json.loads(self.request.body or b"{}")
            if not isinstance(payload, dict):
                raise ValueError("يجب أن يكون الطلب كائن JSON صالحاً.")
            init_data = payload.get("init_data", "")
            if not isinstance(init_data, str):
                raise ValueError("بيانات جلسة Telegram غير صالحة.")
            chat_id = validate_webapp_init_data(init_data)
            ensure_liquidity_collector()
            action = payload.get("action", "refresh")
            if not isinstance(action, str) or action not in {"pause", "resume", "withdraw_profit", "set_trade_amount", "market_chart", "liquidity_heatmap", "liquidity_history", "tradingview_alerts", "radar_scan", "refresh"}:
                raise ValueError("نوع العملية غير صالح.")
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
                if not TRADINGVIEW_SYMBOL_PATTERN.fullmatch(symbol) or len(symbol) <= 4:
                    raise ValueError("أدخل زوج Binance Spot USDT صالحاً.")
                if interval not in {"5m", "15m", "1h"}:
                    raise ValueError("الفترة الزمنية غير مدعومة.")
                from crypto_scanner import scan_symbol
                candles, analysis = await asyncio.gather(
                    asyncio.to_thread(fetch_closed_klines, symbol, interval, 120),
                    asyncio.to_thread(scan_symbol, symbol),
                    return_exceptions=True,
                )
                if isinstance(candles, Exception):
                    raise candles
                if isinstance(analysis, Exception):
                    log.warning("Chart technical levels unavailable for %s: %s", symbol, analysis)
                    analysis = None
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
                            "volume": row["volume"],
                        }
                        for row in candles
                    ],
                    "analysis": ({
                        "signal": analysis["signal"],
                        "score": analysis["score"],
                        "reference_entry": analysis["price"] if analysis["signal"] == "شراء محتمل" else None,
                        "stop_loss": analysis["stop_loss"],
                        "targets": analysis["targets"],
                        "target_pcts": analysis["target_pcts"],
                        "risk_pct": analysis["risk_pct"],
                        "signal_interval": analysis["interval"],
                        "ema9": analysis["ema9"],
                        "ema21": analysis["ema21"],
                    } if analysis else None),
                    "message": "شموع Binance Spot المغلقة — مستويات فنية إرشادية من تحليل ساعة واحدة، دون تنفيذ أوامر.",
                }
            elif action == "liquidity_heatmap":
                from crypto_scanner import capture_liquidity_heatmap
                symbol = str(payload.get("symbol", "BTCUSDT")).upper()
                if not TRADINGVIEW_SYMBOL_PATTERN.fullmatch(symbol) or len(symbol) <= 4:
                    raise ValueError("أدخل زوج Binance Spot USDT صالحاً.")
                data = await capture_liquidity_heatmap(symbol)
                from liquidity_history import database_configured, initialize_database, save_observation, history_report
                if database_configured():
                    try:
                        await asyncio.to_thread(initialize_database)
                        await asyncio.to_thread(save_observation, data)
                        data["history"] = await asyncio.to_thread(history_report, symbol)
                        data["history_saved"] = True
                    except Exception as exc:
                        log.exception("Could not save requested liquidity heatmap.")
                        data["history_saved"] = False
                        data["history_error"] = str(exc)[:180]
                else:
                    data["history_saved"] = False
                    data["history"] = {"database_configured": False, "samples": 0, "horizons": {}}
            elif action == "liquidity_history":
                from liquidity_history import database_configured, initialize_database, history_report
                if database_configured():
                    await asyncio.to_thread(initialize_database)
                    data = await asyncio.to_thread(history_report, payload.get("symbol"))
                else:
                    data = {"database_configured": False, "samples": 0, "horizons": {}}
            elif action == "tradingview_alerts":
                data = {
                    "configured": bool(TRADINGVIEW_WEBHOOK_SECRET),
                    "alerts": list(TRADINGVIEW_ALERTS)[:20],
                }
            elif action == "radar_scan":
                from crypto_scanner import scan_market, analyze_order_flow
                results, errors = await asyncio.to_thread(scan_market)
                now = time.time()
                # Only recent, authenticated TradingView webhook alerts count as a second source.
                latest_tv = {}
                for alert in TRADINGVIEW_ALERTS:
                    age = now - float(alert.get("time", 0))
                    if 0 <= age <= 900 and alert.get("symbol") not in latest_tv:
                        latest_tv[alert["symbol"]] = alert

                by_symbol = {row.get("symbol"): row for row in results}
                for alert in TRADINGVIEW_ALERTS:
                    match = by_symbol.get(alert["symbol"])
                    if match:
                        expected = "شراء محتمل" if alert["action"] == "BUY" else "اتجاه هابط"
                        alert["comparison"] = ("متوافق مع Binance" if match.get("signal") == expected
                                               else "متعارض مع Binance")
                        alert["radar_score"] = round(float(match.get("score", 0)), 1)
                    else:
                        alert["comparison"] = "لم تظهر العملة في نتائج الفحص"

                buys = [row for row in results if row.get("signal") == "شراء محتمل"]
                qualified = []
                top = sorted(results, key=lambda row: (float(row.get("score", 0)),
                            float(row.get("quote_volume", 0))), reverse=True)[:5]
                async def read_liquidity(row):
                    try:
                        return await asyncio.to_thread(analyze_order_flow, row["symbol"])
                    except Exception as exc:
                        return {"available": False, "side": "UNKNOWN", "error": str(exc)[:180]}

                flow_rows = await asyncio.gather(*(read_liquidity(row) for row in top))
                flow_by_symbol = {row["symbol"]: flow for row, flow in zip(top, flow_rows)}
                recommendations = []
                for row in top:
                    tv = latest_tv.get(row["symbol"])
                    flow = flow_by_symbol.get(row["symbol"], {"available": False, "side": "UNKNOWN"})
                    bn_side = ("BUY" if row.get("signal") == "شراء محتمل"
                               else "SELL" if row.get("signal") == "اتجاه هابط" else "WAIT")
                    tv_side = tv.get("action") if tv else None
                    flow_side = flow.get("side") if flow.get("available") else None
                    if tv_side and bn_side == tv_side == flow_side == "BUY":
                        agreement = 100
                        recommendation = "تأكيد ثلاثي للشراء — Binance وTradingView والسيولة"
                        reason = "المصادر الثلاثة متوافقة؛ تبقى إدارة المخاطر وملاءمة نقطة الدخول ضرورية."
                    elif tv_side and bn_side == tv_side == flow_side == "SELL":
                        agreement = 100
                        recommendation = "تأكيد ثلاثي للضغط الهابط — تجنب الشراء"
                        reason = "المصادر الثلاثة تشير للضغط البيعي؛ Spot فقط ولا توجد توصية بيع على المكشوف."
                    elif flow_side in {"BUY", "SELL"} and ((bn_side in {"BUY", "SELL"} and bn_side != flow_side) or (tv_side in {"BUY", "SELL"} and tv_side != flow_side)):
                        agreement = 0
                        recommendation = "تعارض في تدفق السيولة — انتظار"
                        reason = "محرك دفتر الأوامر وتدفق الصفقات لا يؤكد اتجاه المصادر الأخرى."
                    elif tv_side and bn_side == tv_side and flow.get("available"):
                        agreement = 67
                        recommendation = "توافق Binance وTradingView؛ السيولة غير حاسمة — انتظار"
                        reason = "إشارتان متوافقتان لكن بيانات السيولة لا تقدم تأكيداً واضحاً."
                    elif flow_side and bn_side == flow_side and not tv_side:
                        agreement = 67
                        recommendation = "توافق Binance والسيولة؛ انتظار TradingView"
                        reason = "دفتر الأوامر وتدفق الصفقات يؤيدان اتجاه Binance، لكن لا يوجد تنبيه TradingView حديث."
                    elif tv_side and bn_side in {"BUY", "SELL"} and tv_side != bn_side:
                        agreement = 0
                        recommendation = "تعارض بين Binance وTradingView — انتظار"
                        reason = "إشارة TradingView تخالف تحليل Binance."
                    elif tv_side:
                        agreement = 50
                        recommendation = "توافق جزئي — انتظار"
                        reason = "أحد المصادر لا يعطي اتجاهاً مطابقاً."
                    else:
                        agreement = None
                        recommendation = "بيانات غير مكتملة — انتظار تأكيد المصادر"
                        reason = "يلزم تنبيه TradingView وبيانات سيولة حديثة لتأكيد الاتجاه."
                    is_qualified = bool(
                        bn_side == "BUY" and tv_side == "BUY" and flow_side == "BUY"
                        and float(row.get("score", 0)) >= 75
                        and float(row.get("quote_volume", 0)) >= 5_000_000
                        and row.get("stop_loss") is not None
                        and len(row.get("targets", [])) >= 2
                    )
                    if is_qualified:
                        qualified.append(row)
                    recommendations.append({
                        "symbol": row["symbol"], "price": row["price"],
                        "signal": row["signal"], "score": row["score"],
                        "rsi": row["rsi"], "volume_ratio": row["volume_ratio"],
                        "agreement": agreement,
                        "sources": ("Binance + TradingView + Liquidity" if tv and flow.get("available")
                                   else "Binance + Liquidity" if flow.get("available")
                                   else "Binance + TradingView" if tv else "Binance فقط"),
                        "tv_action": tv_side, "liquidity": flow,
                        "source_checks": {
                            "binance": "متصل" if bn_side in {"BUY", "SELL"} else "لا توجد إشارة اتجاه",
                            "tradingview": (("تأكيد شراء" if tv_side == "BUY" else "تأكيد هبوط")
                                            if tv_side else "بانتظار تنبيه حديث"),
                            "liquidity": (("تأكيد شراء" if flow_side == "BUY" else "تأكيد بيع")
                                          if flow_side else
                                          "بيانات متاحة لكن غير حاسمة" if flow.get("available")
                                          else "بيانات غير متاحة"),
                        },
                        "recommendation": recommendation,
                        "reason": reason, "qualified": is_qualified,
                    })
                data = {
                    "scanned": len(results), "buy_count": len(buys),
                    "qualified_count": len(qualified),
                    "source_status": {
                        "binance": "متصل — بيانات Spot مباشرة",
                        "tradingview": (f"متصل — {len(latest_tv)} تنبيه حديث؛ استقبال مفتوح لأزواج Binance Spot USDT"
                                        if latest_tv else
                                        "Webhook مفتوح لأزواج Binance Spot USDT؛ بانتظار تنبيه حديث"),
                        "bookmap": ("محرك سيولة متصل عبر Binance — دفتر الأوامر وتدفق الصفقات"
                                    if any(flow.get("available") for flow in flow_rows)
                                    else "تعذر جلب بيانات السيولة حالياً"),
                    },
                    "message": (f"تم تحليل {len(results)} زوجاً؛ تعذر تحليل {len(errors)} زوجاً. "
                                "تأكيد الشراء يتطلب توافق Binance وTradingView ومحرك السيولة؛ "
                                "هذا محرك تحليل شبيه بـBookmap وليس اتصالاً ببرنامج Bookmap الأصلي. الرادار لا ينفذ أوامر."),
                    "top": recommendations,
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
        self.settings["max_body_size"] = 1048576
        self.add_handlers(r".*$", [
            (r"/health/?", HealthHandler),
            (r"/app/?", MiniAppHandler),
            (r"/api/dashboard/?", DashboardAPIHandler),
            (r"/api/tradingview/alert/?", TradingViewAlertHandler),
        ])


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
    if not bot.ADMIN_CHAT_ID or not bot.ADMIN_CHAT_ID.isdigit():
        raise SystemExit("Missing or invalid ADMIN_CHAT_ID; refusing to start without an owner allow-list.")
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
