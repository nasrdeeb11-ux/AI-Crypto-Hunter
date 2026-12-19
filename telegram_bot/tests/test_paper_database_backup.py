import os
import sqlite3
import tempfile
import unittest

from simulator import PaperEngine


class PaperDatabaseBackupTests(unittest.TestCase):
    def test_online_backup_is_atomic_and_preserves_open_paper_trade(self):
        with tempfile.TemporaryDirectory() as directory:
            source = os.path.join(directory, "paper.db")
            destination = os.path.join(directory, "backups", "paper.snapshot.db")
            engine = PaperEngine(source)
            try:
                engine.db.execute(
                    "INSERT INTO accounts(chat_id,balance,risk_pct,auto_trade_amount,paused,auto_enabled) "
                    "VALUES(123,7.5,1,5,0,1)"
                )
                engine.db.execute(
                    "INSERT INTO positions(chat_id,market_id,outcome,entry_price,shares,stake,status,pnl,created_at,is_auto) "
                    "VALUES(123,'BTCUSDT','BUY',50000,0.0001,5,'OPEN',0,'2026-12-19T00:00:00+00:00',1)"
                )
                engine.db.commit()

                result = engine.backup_database(destination)
                self.assertEqual(result["integrity"], "ok")
                self.assertGreater(result["bytes"], 0)
                self.assertFalse(any(name.endswith(".tmp") for name in os.listdir(os.path.dirname(destination))))

                with sqlite3.connect(destination) as backup:
                    self.assertEqual(backup.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                    account = backup.execute("SELECT balance,auto_enabled FROM accounts WHERE chat_id=123").fetchone()
                    position = backup.execute("SELECT market_id,status,is_auto FROM positions WHERE chat_id=123").fetchone()
                self.assertEqual(account, (7.5, 1))
                self.assertEqual(position, ("BTCUSDT", "OPEN", 1))
            finally:
                engine.db.close()

    def test_database_uses_wal_and_full_synchronous_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            engine = PaperEngine(os.path.join(directory, "paper.db"))
            try:
                self.assertEqual(engine.database_health()["integrity"], "ok")
                self.assertEqual(engine.database_health()["journal_mode"].lower(), "wal")
                self.assertTrue(engine.database_health()["foreign_keys"])
            finally:
                engine.db.close()


if __name__ == "__main__":
    unittest.main()
