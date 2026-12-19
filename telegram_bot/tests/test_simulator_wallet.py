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
        self.engine._account(self.chat_id)
        self.engine.db.execute("UPDATE accounts SET balance=1000 WHERE chat_id=?", (self.chat_id,))
        self.engine.db.commit()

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

    def test_percentage_withdrawal_uses_only_unwithdrawn_realized_profit(self):
        from datetime import datetime, timezone
        self.engine.db.execute(
            "INSERT INTO positions(chat_id,market_id,outcome,entry_price,shares,stake,status,pnl,created_at,closed_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (self.chat_id, "BTCUSDT", "BUY", 100, 1, 100, "CLOSED", 10,
             datetime.now(timezone.utc).isoformat(), datetime.now(timezone.utc).isoformat())
        )
        self.engine.db.commit()
        result = self.engine.withdraw_profit_percent(self.chat_id, 50)
        self.assertEqual(result["withdrawn"], 5)
        self.assertEqual(result["wallet_balance"], 5)
        snapshot = self.engine.dashboard_snapshot(self.chat_id)
        self.assertEqual(snapshot["withdrawable_profit"], 5)
        paused = self.engine.db.execute(
            "SELECT paused FROM accounts WHERE chat_id=?", (self.chat_id,)
        ).fetchone()["paused"]
        self.assertEqual(paused, 0)

    def test_percentage_withdrawal_rejects_unrealized_or_missing_profit(self):
        with self.assertRaises(ValueError):
            self.engine.withdraw_profit_percent(self.chat_id, 25)
        with self.assertRaises(ValueError):
            self.engine.withdraw_profit_percent(self.chat_id, 40)

    def test_reserved_wallet_persists_after_engine_restart(self):
        self.engine.withdraw_to_reserved_wallet(self.chat_id, 125)
        self.engine.db.close()
        self.engine = PaperEngine(self.path)
        self.assertEqual(self.engine.reserved_wallet_balance(self.chat_id), 125)


if __name__ == "__main__":
    unittest.main()
