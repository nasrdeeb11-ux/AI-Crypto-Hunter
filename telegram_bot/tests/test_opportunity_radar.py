import unittest

from opportunity_radar import rank_opportunities, format_radar_report


def row(symbol, signal, score, volume):
    return {
        "symbol": symbol, "signal": signal, "score": score, "quote_volume": volume,
        "price": 100.0, "rsi": 58.0, "volume_ratio": 1.4, "stop_loss": 97.0,
    }


class OpportunityRadarTests(unittest.TestCase):
    def test_bullish_candidates_rank_by_score_then_liquidity(self):
        results = [
            row("AAAUSDT", "شراء محتمل", 70, 10),
            row("BBBUSDT", "شراء محتمل", 80, 5),
            row("CCCUSDT", "شراء محتمل", 80, 20),
            row("DDDUSDT", "اتجاه هابط", 90, 50),
        ]
        bullish, bearish = rank_opportunities(results, limit=2)
        self.assertEqual([item["symbol"] for item in bullish], ["CCCUSDT", "BBBUSDT"])
        self.assertEqual([item["symbol"] for item in bearish], ["DDDUSDT"])

    def test_radar_report_separates_opportunities_and_bearish_warnings(self):
        results = [row("AAAUSDT", "شراء محتمل", 75, 10), row("BBB", "اتجاه هابط", 65, 20)]
        report = format_radar_report(results, [("CCC", "timeout")])
        self.assertIn("فرص صعود محتملة", report)
        self.assertIn("تحذيرات اتجاه هابط", report)
        self.assertIn("تداول تجريبي فقط", report)
        self.assertIn("تعذر فحص 1 زوجاً", report)

    def test_report_shows_adaptive_target_for_bullish_candidate(self):
        report = format_radar_report([row('AAAUSDT', 'شراء محتمل', 75, 10)], [])
        self.assertIn('هدف محاكاة متغير: 4%', report)

    def test_empty_radar_does_not_invent_candidates(self):
        report = format_radar_report([], [])
        self.assertIn("لا توجد فرصة صعود", report)
        self.assertIn("لا توجد تحذيرات هبوط", report)


if __name__ == "__main__":
    unittest.main()
