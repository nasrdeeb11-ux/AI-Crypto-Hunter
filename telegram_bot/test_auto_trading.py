import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(__file__))
from simulator import PaperEngine


def candidate(symbol="BTCUSDT"):
    return {
        "symbol": symbol, "signal": "شراء محتمل", "score": 82.0,
        "quote_volume": 12_000_000.0, "price": 100.0,
        "stop_loss": 90.0, "targets": [105.0, 110.0, 120.0],
    }


class PaperAutoTradingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = PaperEngine(os.path.join(self.tmp.name, "paper.db"))
        self.engine._account(123)
        self.engine.db.execute("UPDATE accounts SET balance=1000, auto_trade_amount=20 WHERE chat_id=123")
        self.engine.db.commit()

    def tearDown(self):
        self.engine.db.close()
        self.tmp.cleanup()

    @patch("crypto_scanner.get_spot_price", return_value=100.0)
    @patch("crypto_scanner.scan_market", return_value=([candidate()], []))
    def test_enabled_cycle_opens_bounded_paper_position(self, scan, price):
        self.engine.set_auto_enabled(123, True)
        with patch("simulator.get_spot_price", return_value=100.0):
            events = self.engine.auto_cycle(123)
        self.assertEqual(len(events), 1)
        row = self.engine.db.execute(
            "SELECT * FROM positions WHERE chat_id=123 AND status='OPEN'"
        ).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["is_auto"], 1)
        self.assertEqual(row["stake"], 20.0)
        self.assertEqual(row["stop_loss"], 90.0)
        self.assertEqual(row["take_profit"], 110.0)
        self.assertAlmostEqual(self.engine.portfolio_balance(123), 980.0)

    @patch("crypto_scanner.get_spot_price", return_value=100.0)
    @patch("crypto_scanner.scan_market", return_value=([candidate()], []))
    def test_paused_account_does_not_open_new_position(self, scan, price):
        self.engine.set_auto_enabled(123, True)
        self.engine.set_paused(123, True)
        events = self.engine.auto_cycle(123)
        self.assertEqual(events, [])
        count = self.engine.db.execute(
            "SELECT COUNT(*) FROM positions WHERE chat_id=123"
        ).fetchone()[0]
        self.assertEqual(count, 0)
        scan.assert_not_called()

    @patch("crypto_scanner.get_spot_price", return_value=111.0)
    @patch("crypto_scanner.scan_market", return_value=([candidate("ETHUSDT")], []))
    def test_open_position_is_protected_while_paused(self, scan, price):
        self.engine.set_auto_enabled(123, True)
        with patch("crypto_scanner.get_spot_price", return_value=100.0), \
             patch("simulator.get_spot_price", return_value=100.0):
            self.engine.auto_cycle(123)
        scan.reset_mock()
        self.engine.set_paused(123, True)
        with patch("crypto_scanner.get_spot_price", return_value=111.0), \
             patch("simulator.get_spot_price", return_value=111.0):
            events = self.engine.auto_cycle(123)
        row = self.engine.db.execute(
            "SELECT status FROM positions WHERE chat_id=123"
        ).fetchone()
        self.assertEqual(row["status"], "CLOSED")
        self.assertTrue(any("هدف الربح" in event for event in events))
        scan.assert_not_called()

    @patch("crypto_scanner.scan_market")
    def test_disabled_engine_does_not_scan_or_trade(self, scan):
        events = self.engine.auto_cycle(123)
        self.assertEqual(events, [])
        scan.assert_not_called()


if __name__ == "__main__":
    unittest.main()
