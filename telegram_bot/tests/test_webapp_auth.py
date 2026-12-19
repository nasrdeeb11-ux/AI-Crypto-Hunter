import hashlib
import hmac
import json
import os
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

TEST_DB = tempfile.TemporaryDirectory()
os.environ["DB_PATH"] = os.path.join(TEST_DB.name, "webapp-auth.db")
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import bot
import webhook


def make_init_data(user_id, token, auth_date=None):
    fields = {
        "auth_date": str(int(auth_date if auth_date is not None else time.time())),
        "user": json.dumps({"id": user_id, "first_name": "Test"}, separators=(",", ":")),
    }
    check_string = "\n".join(f"{key}={fields[key]}" for key in sorted(fields))
    secret_key = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret_key, check_string.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


class MiniAppOwnerAuthenticationTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        bot.engine.db.close()
        TEST_DB.cleanup()

    def test_duplicate_init_data_fields_are_rejected(self):
        data = make_init_data(12345, "test-token") + "&auth_date=1"
        with patch.object(webhook, "TOKEN", "test-token"), patch.object(bot, "ADMIN_CHAT_ID", "12345"):
            with self.assertRaisesRegex(ValueError, "حقولاً مكررة"):
                webhook.validate_webapp_init_data(data)

    def test_rate_limiter_enforces_limit_and_bounds_keys(self):
        store = {}
        self.assertTrue(webhook._allow_rate(store, "client-a", 2, 60, now=100))
        self.assertTrue(webhook._allow_rate(store, "client-a", 2, 60, now=101))
        self.assertFalse(webhook._allow_rate(store, "client-a", 2, 60, now=102))
        self.assertTrue(webhook._allow_rate(store, "client-b", 2, 60, now=103, max_keys=1))
        self.assertLessEqual(len(store), 1)

    def test_rate_limiter_resets_after_window(self):
        store = {}
        self.assertTrue(webhook._allow_rate(store, "client", 1, 60, now=100))
        self.assertTrue(webhook._allow_rate(store, "client", 1, 60, now=161))

    def test_missing_owner_id_fails_closed(self):
        data = make_init_data(12345, "test-token")
        with patch.object(webhook, "TOKEN", "test-token"), patch.object(bot, "ADMIN_CHAT_ID", ""):
            with self.assertRaisesRegex(ValueError, "المالك المصرح"):
                webhook.validate_webapp_init_data(data)

    def test_non_owner_is_rejected(self):
        data = make_init_data(67890, "test-token")
        with patch.object(webhook, "TOKEN", "test-token"), patch.object(bot, "ADMIN_CHAT_ID", "12345"):
            with self.assertRaisesRegex(ValueError, "المالك المصرح"):
                webhook.validate_webapp_init_data(data)

    def test_configured_owner_is_accepted(self):
        data = make_init_data(12345, "test-token")
        with patch.object(webhook, "TOKEN", "test-token"), patch.object(bot, "ADMIN_CHAT_ID", "12345"):
            self.assertEqual(webhook.validate_webapp_init_data(data), 12345)

    def test_future_dated_init_data_is_rejected(self):
        data = make_init_data(12345, "test-token", auth_date=time.time() + 600)
        with patch.object(webhook, "TOKEN", "test-token"), patch.object(bot, "ADMIN_CHAT_ID", "12345"):
            with self.assertRaisesRegex(ValueError, "توقيتها غير صالح"):
                webhook.validate_webapp_init_data(data)

    def test_stale_init_data_is_rejected(self):
        data = make_init_data(12345, "test-token", auth_date=time.time() - 7200)
        with patch.object(webhook, "TOKEN", "test-token"), patch.object(bot, "ADMIN_CHAT_ID", "12345"):
            with self.assertRaisesRegex(ValueError, "انتهت صلاحية"):
                webhook.validate_webapp_init_data(data)


if __name__ == "__main__":
    unittest.main()
