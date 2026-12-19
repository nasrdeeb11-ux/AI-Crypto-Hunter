import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from simulator import PaperEngine


class PaperEngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = PaperEngine(str(Path(self.tmp.name) / "test.db"))
        self.chat = 12345
        self.engine._account(self.chat)
        self.engine.db.execute("UPDATE accounts SET balance=1000 WHERE chat_id=?", (self.chat,))
        self.engine.db.commit()

    def tearDown(self):
        self.engine.db.close()
        self.tmp.cleanup()

    @patch("simulator.get_spot_price", return_value=100.0)
    def test_buy_respects_risk_limit(self, price):
        with self.assertRaises(ValueError):
            self.engine.buy(self.chat, "BTCUSDT", "BUY", 30)

    @patch("simulator.get_spot_price", side_effect=[100.0, 110.0])
    def test_buy_and_sell_uses_changing_market_price(self, price):
        self.engine.set_risk(self.chat, 10)
        self.engine.buy(self.chat, "BTCUSDT", "BUY", 20)
        result = self.engine.sell(self.chat, 1)
        self.assertIn("+1.9470", result)
        self.assertIn("الصفقات المغلقة: 1", self.engine.performance(self.chat))

    @patch("simulator.get_spot_price", side_effect=[100.0, 105.0, 95.0])
    def test_open_position_value_tracks_market_changes(self, price):
        self.engine.set_risk(self.chat, 10)
        self.engine.buy(self.chat, "ETHUSDT", "BUY", 20)
        up = self.engine.portfolio(self.chat)
        down = self.engine.portfolio(self.chat)
        self.assertIn("+1.00", up)
        self.assertIn("-1.00", down)

    @patch("simulator.get_spot_price", return_value=100.0)
    def test_stop_blocks_new_positions(self, price):
        self.engine.set_paused(self.chat, True)
        with self.assertRaises(ValueError):
            self.engine.buy(self.chat, "BTCUSDT", "BUY", 10)


if __name__ == "__main__":
    unittest.main()
