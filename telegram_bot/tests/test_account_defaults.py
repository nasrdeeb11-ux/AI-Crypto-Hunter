import os
import tempfile
import unittest

from simulator import PaperEngine


class NewPaperAccountDefaultsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = PaperEngine(os.path.join(self.tmp.name, "accounts.db"))

    def tearDown(self):
        self.engine.db.close()
        self.tmp.cleanup()

    def test_new_account_uses_safe_paper_defaults(self):
        account = self.engine._account(24680)
        self.assertEqual(account["balance"], 10)
        self.assertEqual(account["risk_pct"], 1)
        self.assertEqual(account["auto_trade_amount"], 5)

    def test_existing_user_selected_values_are_not_overwritten(self):
        self.engine._account(24680)
        self.engine.db.execute(
            "UPDATE accounts SET balance=7.217, auto_trade_amount=5, risk_pct=2 WHERE chat_id=?",
            (24680,)
        )
        self.engine.db.commit()
        account = self.engine._account(24680)
        self.assertAlmostEqual(account["balance"], 7.217)
        self.assertEqual(account["auto_trade_amount"], 5)
        self.assertEqual(account["risk_pct"], 2)


if __name__ == "__main__":
    unittest.main()
