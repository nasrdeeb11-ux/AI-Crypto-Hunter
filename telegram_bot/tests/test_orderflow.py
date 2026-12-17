import unittest

from orderflow import score_orderflow


class OrderFlowScoringTests(unittest.TestCase):
    def base(self):
        return {
            "imbalance": 0.0, "cvd_ratio": 0.0, "large_trade_bias": 0.0,
            "absorption": "none", "liquidity_change": 0.0, "heatmap_bias": 0.0,
        }

    def test_neutral_score_is_zero(self):
        self.assertEqual(score_orderflow(self.base()), 0.0)

    def test_bullish_inputs_score_positive(self):
        metrics = self.base()
        metrics.update({
            "imbalance": 0.8, "cvd_ratio": 0.7, "large_trade_bias": 0.01,
            "absorption": "buy_absorption", "liquidity_change": 0.4,
            "heatmap_bias": 0.6,
        })
        self.assertGreater(score_orderflow(metrics), 0)

    def test_score_is_clamped(self):
        metrics = self.base()
        metrics.update({
            "imbalance": 10, "cvd_ratio": 10, "large_trade_bias": 1,
            "absorption": "buy_absorption", "liquidity_change": 10,
            "heatmap_bias": 10,
        })
        self.assertEqual(score_orderflow(metrics), 100.0)


if __name__ == "__main__":
    unittest.main()
