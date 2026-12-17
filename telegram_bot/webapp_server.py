"""Authenticated Telegram Mini App HTTP server for the paper-trading dashboard."""
import hashlib
import hmac
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
INDEX = ROOT / "webapp" / "index.html"


def validate_init_data(init_data, bot_token):
    if not init_data or not bot_token:
        raise ValueError("بيانات Telegram غير متاحة.")
    from urllib.parse import parse_qsl
    values = dict(parse_qsl(init_data, keep_blank_values=True))
    supplied_hash = values.pop("hash", "")
    if not supplied_hash:
        raise ValueError("تعذر التحقق من جلسة Telegram.")
    auth_date = int(values.get("auth_date", "0"))
    if auth_date <= 0 or abs(time.time() - auth_date) > 86400:
        raise ValueError("انتهت صلاحية الجلسة؛ أغلق اللوحة وافتحها مجدداً.")
    check_string = "\n".join(f"{key}={value}" for key, value in sorted(values.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, supplied_hash):
        raise ValueError("فشل التحقق الأمني من Telegram.")
    user = json.loads(values.get("user", "{}"))
    user_id = int(user.get("id", 0))
    if not user_id:
        raise ValueError("تعذر تحديد مستخدم Telegram.")
    return user_id


def start_webapp_server(engine, bot_token, admin_chat_id=""):
    port = int(os.getenv("PORT", "10000"))

    class Handler(BaseHTTPRequestHandler):
        def _send(self, status, payload, content_type="application/json; charset=utf-8"):
            body = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _identity(self):
            header = self.headers.get("Authorization", "")
            if not header.startswith("tma "):
                raise ValueError("افتح اللوحة من داخل بوت Telegram.")
            user_id = validate_init_data(header[4:], bot_token)
            if admin_chat_id and str(user_id) != str(admin_chat_id):
                raise ValueError("هذا الحساب غير مصرح له.")
            return user_id

        def do_GET(self):
            path = urlparse(self.path).path
            if path in ("/", "/app"):
                if not INDEX.exists():
                    return self._send(404, "Mini App files missing", "text/plain; charset=utf-8")
                return self._send(200, INDEX.read_bytes(), "text/html; charset=utf-8")
            if path == "/api/dashboard":
                try:
                    user_id = self._identity()
                    return self._send(200, engine.dashboard_snapshot(user_id))
                except Exception as exc:
                    return self._send(401, {"error": str(exc)})
            return self._send(404, {"error": "Not found"})

        def do_POST(self):
            if urlparse(self.path).path != "/api/action":
                return self._send(404, {"error": "Not found"})
            try:
                user_id = self._identity()
                length = min(int(self.headers.get("Content-Length", "0")), 4096)
                data = json.loads(self.rfile.read(length) or b"{}")
                action = data.get("action")
                if action == "pause":
                    engine.set_paused(user_id, True)
                    result = {"message": "تم إيقاف فتح الصفقات التجريبية."}
                elif action == "resume":
                    engine.set_paused(user_id, False)
                    result = {"message": "استؤنف التداول التجريبي."}
                elif action == "withdraw":
                    result = engine.withdraw_profit_percent(user_id, data.get("percent"))
                    result["message"] = f"تم تحويل {result['withdrawn']:.4f} USDT افتراضية إلى المحفظة الاحتياطية."
                else:
                    return self._send(400, {"error": "إجراء غير معروف."})
                result["dashboard"] = engine.dashboard_snapshot(user_id)
                return self._send(200, result)
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            except Exception as exc:
                return self._send(500, {"error": "تعذر تنفيذ العملية حالياً."})

        def log_message(self, *_args):
            return

    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    thread = threading.Thread(target=server.serve_forever, name="telegram-mini-app", daemon=True)
    thread.start()
    return server
