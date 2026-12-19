import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
_test_db = tempfile.TemporaryDirectory()
os.environ["DB_PATH"] = os.path.join(_test_db.name, "bot-access-test.db")

import bot


class TelegramOwnerGuardTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        bot.engine.db.close()
        _test_db.cleanup()

    def test_missing_owner_id_denies_access(self):
        update = SimpleNamespace(effective_chat=SimpleNamespace(id=12345))
        with patch.object(bot, "ADMIN_CHAT_ID", ""):
            self.assertFalse(bot.allowed(update))

    def test_matching_owner_id_is_allowed(self):
        update = SimpleNamespace(effective_chat=SimpleNamespace(id=12345))
        with patch.object(bot, "ADMIN_CHAT_ID", "12345"):
            self.assertTrue(bot.allowed(update))

    def test_other_chat_is_denied(self):
        update = SimpleNamespace(effective_chat=SimpleNamespace(id=67890))
        with patch.object(bot, "ADMIN_CHAT_ID", "12345"):
            self.assertFalse(bot.allowed(update))

    def test_missing_chat_is_denied(self):
        update = SimpleNamespace(effective_chat=None)
        with patch.object(bot, "ADMIN_CHAT_ID", "12345"):
            self.assertFalse(bot.allowed(update))


if __name__ == "__main__":
    unittest.main()
