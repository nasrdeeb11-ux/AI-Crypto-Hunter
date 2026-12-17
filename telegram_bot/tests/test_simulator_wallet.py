import os
import tempfile
import unittest

from simulator import PaperEngine


class ReservedWalletTests(unittest.TestCase):
    def setUp(self):
        handle, self.path = tempfile.mkstemp(suffix=".db")
        os.close(handle)
        self.engine = PaperEngine(self.path)
        self.chat_id = 12345

    def tearDown(self):
        self.engine.db.close()
        os.unlink(self.path)

    def test_transfer_moves_cash_without_pausing_simulation(self):
        result = self.engine.withdraw_to_reserved_wallet(self.chat_id, 250)
        self.assertEqual(result["trading_balance"], 750)
        self.assertEqual(result["wallet_balance"], 250)
        self.assertEqual(result["withdrawn"], 250)
        self.assertEqual(self.engine.reserved_wallet_balance(self.chat_id), 250)
        paused = self.engine.db.execute(
            "SELECT paused FROM accounts WHERE chat_id=?", (self.chat_id,)
        ).fetchone()["paused"]
        self.assertEqual(paused, 0)

    def test_transfer_rejects_amount_above_available_cash(self):
        with self.assertRaises(ValueError):
            self.engine.withdraw_to_reserved_wallet(self.chat_id, 1001)
        self.assertEqual(self.engine.portfolio_balance(self.chat_id), 1000)
        self.assertEqual(self.engine.reserved_wallet_balance(self.chat_id), 0)

    def test_transfer_rejects_nan_amount(self):
        with self.assertRaises(ValueError):
            self.engine.withdraw_to_reserved_wallet(self.chat_id, float("nan"))

    def test_reserved_wallet_persists_after_engine_restart(self):
        self.engine.withdraw_to_reserved_wallet(self.chat_id, 125)
        self.engine.db.close()
        self.engine = PaperEngine(self.path)
        self.assertEqual(self.engine.reserved_wallet_balance(self.chat_id), 125)


if __name__ == "__main__":
    unittest.main()
