import unittest
from backtester import compare_strategies, _ema_series, _rsi_series, _atr_series


def make_candles(count=180):
    rows = []
    price = 100.0
    for i in range(count):
        # Deterministic alternating trends for reproducible strategy comparisons.
        drift = 0.8 if (i // 24) % 2 == 0 else -0.65
        price += drift + (0.25 if i % 5 == 0 else -0.08)
        rows.append({
            "open": price - 0.1, "high": price + 1.0,
            "low": price - 1.0, "close": price,
            "volume": 1500.0 if i % 7 == 0 else 1000.0,
            "close_time": i,
        })
    return rows


class IndicatorSeriesTests(unittest.TestCase):
    def test_ema_series_starts_after_warmup(self):
        values = _ema_series([2.0] * 30, 9)
        self.assertIsNone(values[7])
        self.assertAlmostEqual(values[8], 2.0)
        self.assertAlmostEqual(values[-1], 2.0)

    def test_rsi_series_is_bounded(self):
        values = _rsi_series([100.0 + i * 0.1 for i in range(40)])
        self.assertTrue(all(0.0 <= x <= 100.0 for x in values[14:]))

    def test_atr_series_is_positive_after_warmup(self):
        values = _atr_series(make_candles())
        self.assertGreater(values[14], 0.0)


class BacktestTests(unittest.TestCase):
    def test_three_strategies_are_compared(self):
        results = compare_strategies(make_candles())
        self.assertEqual(len(results), 3)
        self.assertEqual({r["strategy"] for r in results}, {"ema_cross", "ema_rsi", "ema_rsi_volume"})
        for row in results:
            self.assertGreaterEqual(row["max_drawdown_pct"], 0.0)
            self.assertGreater(row["ending_equity"], 0.0)

    def test_insufficient_data_is_rejected(self):
        with self.assertRaises(ValueError):
            compare_strategies(make_candles(50))


if __name__ == "__main__":
    unittest.main()
