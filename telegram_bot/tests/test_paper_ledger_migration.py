import os
import tempfile
import unittest

from paper_ledger_migration import inspect_snapshot, migrate_snapshot
from simulator import PaperEngine


class PaperLedgerMigrationTests(unittest.TestCase):
    def test_snapshot_inspection_reports_counts_without_exposing_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            source = os.path.join(directory, "paper.db")
            snapshot = os.path.join(directory, "snapshot.db")
            engine = PaperEngine(source)
            try:
                engine.db.execute(
                    "INSERT INTO accounts(chat_id,balance,risk_pct,auto_trade_amount,paused,auto_enabled,compound_balance) "
                    "VALUES(123,7.5,1,5,0,1,0)"
                )
                engine.db.execute(
                    "INSERT INTO positions(chat_id,market_id,outcome,entry_price,shares,stake,status,pnl,created_at,is_auto) "
                    "VALUES(123,'BTCUSDT','BUY',50000,0.0001,5,'OPEN',0,'2026-12-19T00:00:00+00:00',1)"
                )
                engine.db.commit()
                engine.backup_database(snapshot)
                report = inspect_snapshot(snapshot)
                self.assertEqual(report["integrity"], "ok")
                self.assertEqual(report["counts"]["accounts"], 1)
                self.assertEqual(report["counts"]["positions"], 1)
                self.assertEqual(len(report["sha256"]), 64)
                self.assertNotIn("balance", report)
            finally:
                engine.db.close()

    def test_migration_is_dry_run_by_default(self):
        with tempfile.TemporaryDirectory() as directory:
            source = os.path.join(directory, "paper.db")
            snapshot = os.path.join(directory, "snapshot.db")
            engine = PaperEngine(source)
            try:
                engine.backup_database(snapshot)
                report = migrate_snapshot(snapshot, "postgresql://placeholder", apply=False)
                self.assertEqual(report["mode"], "dry-run")
                self.assertEqual(report["counts"]["accounts"], 0)
            finally:
                engine.db.close()


if __name__ == "__main__":
    unittest.main()
