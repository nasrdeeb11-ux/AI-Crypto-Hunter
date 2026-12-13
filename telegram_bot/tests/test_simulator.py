import tempfile
import unittest
from pathlib import Path
from simulator import PaperEngine

class PaperEngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = PaperEngine(str(Path(self.tmp.name) / "test.db"))
        self.chat = 12345

    def tearDown(self):
        self.engine.db.close()
        self.tmp.cleanup()

    def test_buy_respects_risk_limit(self):
        with self.assertRaises(ValueError):
            self.engine.buy(self.chat, "DEMO1", "YES", 30)

    def test_buy_and_sell(self):
        self.engine.set_risk(self.chat, 10)
        msg = self.engine.buy(self.chat, "DEMO1", "YES", 20)
        self.assertIn("صفقة افتراضية", msg)
        self.assertIn("الرصيد النقدي: 980.00", self.engine.portfolio(self.chat))
        result = self.engine.sell(self.chat, 1)
        self.assertIn("الربح/الخسارة: +0.00", result)

    def test_stop_blocks_new_positions(self):
        self.engine.set_paused(self.chat, True)
        with self.assertRaises(ValueError):
            self.engine.buy(self.chat, "DEMO1", "YES", 10)

if __name__ == "__main__":
    unittest.main()
