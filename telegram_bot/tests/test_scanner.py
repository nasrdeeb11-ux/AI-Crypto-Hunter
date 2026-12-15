import unittest
from unittest.mock import patch

import crypto_scanner as scanner


def candle(index, close, volume=1000.0):
    return [
        index, str(close), str(close + 1.0), str(close - 1.0),
        str(close), str(volume), index + 1, "0", 10, "0", "0", "0"
    ]


class IndicatorTests(unittest.TestCase):
    def test_ema_returns_last_value_for_constant_series(self):
        self.assertAlmostEqual(scanner._ema([5.0] * 40, 9), 5.0)

    def test_rsi_is_neutral_for_flat_series(self):
        self.assertAlmostEqual(scanner._rsi([10.0] * 20), 50.0)

    def test_rsi_is_high_for_rising_series(self):
        values = [float(i) for i in range(1, 31)]
        self.assertGreater(scanner._rsi(values), 99.0)

    def test_atr_is_positive(self):
        candles = [candle(i, 100.0 + i) for i in range(20)]
        self.assertGreater(scanner._atr(candles), 0.0)


class MarketDiscoveryTests(unittest.TestCase):
    @patch.object(scanner, "_get_json")
    def test_discovery_filters_inactive_low_volume_and_leveraged_pairs(self, get_json):
        get_json.side_effect = [
            {"symbols": [
                {"symbol": "BTCUSDT", "status": "TRADING", "quoteAsset": "USDT", "isSpotTradingAllowed": True},
                {"symbol": "LOWUSDT", "status": "TRADING", "quoteAsset": "USDT", "isSpotTradingAllowed": True},
                {"symbol": "BTCUPUSDT", "status": "TRADING", "quoteAsset": "USDT", "isSpotTradingAllowed": True},
                {"symbol": "OLDUSDT", "status": "BREAK", "quoteAsset": "USDT", "isSpotTradingAllowed": True},
            ]},
            [
                {"symbol": "BTCUSDT", "quoteVolume": "9000000"},
                {"symbol": "LOWUSDT", "quoteVolume": "1000"},
                {"symbol": "BTCUPUSDT", "quoteVolume": "9000000"},
                {"symbol": "OLDUSDT", "quoteVolume": "9000000"},
            ],
        ]
        self.assertEqual(scanner.discover_symbols(), [("BTCUSDT", 9000000.0)])

class ReportTests(unittest.TestCase):
    def test_report_limits_output_to_five_buy_candidates(self):
        rows = []
        for index in range(7):
            rows.append({
                "symbol": f"COIN{index}USDT", "signal": "شراء محتمل",
                "score": 99-index, "quote_volume": 10_000_000-index,
                "price": 100.0, "rsi": 58.0, "ema9": 101.0, "ema21": 100.0,
                "volume_ratio": 1.5, "stop_loss": 98.5, "risk_pct": 1.5,
                "targets": [101.0, 102.0, 103.0],
                "target_pcts": [1.0, 2.0, 3.0],
                "risk_rewards": [0.67, 1.33, 2.0],
            })
        rows.append({
            "symbol": "BEARUSDT", "signal": "اتجاه هابط", "score": 100,
            "quote_volume": 99_000_000, "price": 100.0, "rsi": 40.0,
            "ema9": 99.0, "ema21": 100.0, "volume_ratio": 1.0,
            "stop_loss": 101.5, "risk_pct": 1.5,
            "targets": [99.0, 98.0, 97.0],
            "target_pcts": [1.0, 2.0, 3.0],
            "risk_rewards": [0.67, 1.33, 2.0],
        })
        report = scanner.format_report(rows, [])
        self.assertIn("أفضل 5 فرص شراء", report)
        self.assertIn("COIN0USDT", report)
        self.assertIn("COIN4USDT", report)
        self.assertNotIn("COIN5USDT", report)
        self.assertNotIn("BEARUSDT", report)
        self.assertIn("R:R 2.00:1", report)


if __name__ == "__main__":
    unittest.main()
