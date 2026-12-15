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


if __name__ == "__main__":
    unittest.main()
