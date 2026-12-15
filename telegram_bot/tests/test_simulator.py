import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from simulator import PaperEngine


class PaperEngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = PaperEngine(str(Path(self.tmp.name) / "test.db"))
        self.chat = 12345
        self.t0 = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)

    def tearDown(self):
        self.engine.db.close()
        self.tmp.cleanup()

    def test_buy_respects_risk_limit(self):
        with self.assertRaises(ValueError):
            self.engine.buy(self.chat, "DEMO1", "YES", 30, now=self.t0)

    def test_buy_and_sell_records_mark_to_market_profit_or_loss(self):
        self.engine.set_risk(self.chat, 10)
        self.engine.buy(self.chat, "DEMO1", "YES", 20, now=self.t0)
        later = self.t0 + timedelta(minutes=17)
        entry = self.engine._price("DEMO01", "YES", self.t0)
        exit_price = self.engine._price("DEMO01", "YES", later)
        self.assertNotEqual(entry, exit_price)

        result = self.engine.sell(self.chat, 1, now=later)
        expected_pnl = (20 / entry) * exit_price - 20
        self.assertIn(f"{expected_pnl:+.2f}", result)
        self.assertIn(f"الرصيد النقدي: {1000 + expected_pnl:.2f}", self.engine.portfolio(self.chat, now=later))
        self.assertIn("الصفقات المغلقة: 1", self.engine.performance(self.chat, now=later))

    def test_open_position_shows_unrealized_pnl(self):
        self.engine.set_risk(self.chat, 10)
        self.engine.buy(self.chat, "DEMO1", "YES", 20, now=self.t0)
        later = self.t0 + timedelta(minutes=17)
        portfolio = self.engine.portfolio(self.chat, now=later)
        trades = self.engine.trades(self.chat, now=later)
        self.assertIn("الربح/الخسارة غير المحققة:", portfolio)
        self.assertIn("ربح/خسارة غير محققة", trades)

    def test_stop_blocks_new_positions(self):
        self.engine.set_paused(self.chat, True)
        with self.assertRaises(ValueError):
            self.engine.buy(self.chat, "DEMO1", "YES", 10, now=self.t0)


if __name__ == "__main__":
    unittest.main()
