import unittest
from binary_market_maker import simulate_binary_ladder, _up_probability


def make_minute_candles(count=240):
    rows = []
    price = 100.0
    base = 1_800_000_000_000  # aligned 5-minute boundary
    for i in range(count):
        drift = 0.12 if (i // 15) % 2 == 0 else -0.10
        open_price = price
        price = max(1.0, price + drift + (0.08 if i % 3 == 0 else -0.03))
        rows.append({
            "open": open_price,
            "high": max(open_price, price) + 0.18,
            "low": min(open_price, price) - 0.18,
            "close": price,
            "volume": 1000.0 + (i % 11) * 10,
            "close_time": base + i * 60_000 + 59_999,
        })
    return rows


class BinaryMarketMakerTests(unittest.TestCase):
    def test_probability_is_bounded_and_monotonic(self):
        low = _up_probability(99.0, 100.0, 0.001, 3)
        middle = _up_probability(100.0, 100.0, 0.001, 3)
        high = _up_probability(101.0, 100.0, 0.001, 3)
        self.assertGreater(middle, low)
        self.assertGreater(high, middle)
        self.assertTrue(0.0 <= low <= 1.0)

    def test_simulator_returns_paper_metrics(self):
        result = simulate_binary_ladder(make_minute_candles())
        self.assertEqual(result["strategy"], "binary_ladder_5m")
        self.assertGreater(result["rounds_seen"], 0)
        self.assertGreater(result["ending_equity"], 0)
        self.assertGreaterEqual(result["max_drawdown_pct"], 0)
        self.assertIn("assumed_fill_fraction_pct", result["assumptions"])

    def test_rejects_insufficient_data(self):
        with self.assertRaises(ValueError):
            simulate_binary_ladder(make_minute_candles(50))

    def test_risk_cap_is_validated(self):
        with self.assertRaises(ValueError):
            simulate_binary_ladder(make_minute_candles(), round_risk_fraction=0.2)


if __name__ == "__main__":
    unittest.main()
