import unittest

from compounding import (
    allocate_realized_result,
    withdraw_to_wallet,
    plan_paper_target,
    select_profit_target,
)


class AdaptiveCompoundingTests(unittest.TestCase):
    def test_target_scales_with_signal_strength(self):
        self.assertEqual(select_profit_target(90, "شراء محتمل"), 5.0)
        self.assertEqual(select_profit_target(75, "شراء محتمل"), 4.0)
        self.assertEqual(select_profit_target(60, "شراء محتمل"), 3.0)
        self.assertIsNone(select_profit_target(90, "انتظار"))
        self.assertIsNone(select_profit_target(54, "شراء محتمل"))

    def test_target_profit_is_split_equally(self):
        plan = plan_paper_target(1.0, 75, "شراء محتمل")
        self.assertEqual(plan["target_pct"], 4.0)
        self.assertAlmostEqual(plan["gross_profit"], 0.04)
        self.assertAlmostEqual(plan["reinvested"], 0.02)
        self.assertAlmostEqual(plan["wallet_reserve"], 0.02)
        self.assertAlmostEqual(plan["next_stake_if_target_hit"], 1.02)

    def test_actual_net_profit_drives_next_stake(self):
        result = allocate_realized_result(1.0, 0.03)
        self.assertAlmostEqual(result.reinvested, 0.015)
        self.assertAlmostEqual(result.wallet_reserve, 0.015)
        self.assertAlmostEqual(result.next_stake, 1.015)
        self.assertFalse(result.paused)

    def test_loss_or_breakeven_pauses_without_compounding(self):
        for pnl in (-0.02, 0.0):
            result = allocate_realized_result(1.0, pnl)
            self.assertTrue(result.paused)
            self.assertEqual(result.next_stake, 1.0)
            self.assertEqual(result.reinvested, 0.0)
            self.assertEqual(result.wallet_reserve, 0.0)

    def test_manual_withdrawal_moves_selected_amount_to_wallet(self):
        result = withdraw_to_wallet(10.0, 1.5, 5.0)
        self.assertEqual(result.trading_balance, 5.0)
        self.assertEqual(result.wallet_balance, 6.5)
        self.assertEqual(result.withdrawn, 5.0)

    def test_manual_withdrawal_preserves_locked_open_position(self):
        result = withdraw_to_wallet(10.0, 0.0, 4.0, locked_amount=2.0)
        self.assertEqual(result.trading_balance, 6.0)
        with self.assertRaises(ValueError):
            withdraw_to_wallet(10.0, 0.0, 9.0, locked_amount=2.0)

    def test_manual_withdrawal_rejects_nonpositive_amount(self):
        with self.assertRaises(ValueError):
            withdraw_to_wallet(10.0, 0.0, 0.0)

    def test_invalid_stake_rejected(self):
        with self.assertRaises(ValueError):
            allocate_realized_result(0, 0.1)


if __name__ == "__main__":
    unittest.main()
