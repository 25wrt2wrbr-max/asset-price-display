import unittest
from unittest import mock

import server
import fx_charts

# Yahoo's PKRUSD=X closes, 2026-10-19 .. 2026-11-30 (read 2026-12-01). The
# ~0.00362 bars match the State Bank of Pakistan's 276.41 per dollar; the
# ~0.00373 bars are a second feed no market traded.
PKRUSD = [0.003732, 0.003617, 0.003728, 0.003617, 0.003733, 0.003613,
          0.003613, 0.003618, 0.003618, 0.003736, 0.003734, 0.003618,
          0.003733, 0.003731, 0.003726, 0.003618, 0.003619, 0.003718,
          0.003619, 0.003725, 0.003737, 0.003736, 0.003736, 0.003621,
          0.003744, 0.003621, 0.003739, 0.003741, 0.003738, 0.003622]


def _points(closes):
    return [{"t": 1_790_000_000 + i * 86400, "c": c} for i, c in enumerate(closes)]


class TwoFeedTest(unittest.TestCase):
    def test_pkr_flips_are_caught(self):
        self.assertGreaterEqual(fx_charts.two_feed_flips(_points(PKRUSD)), 8)
        self.assertTrue(fx_charts.is_two_feed("PKRUSD=X", _points(PKRUSD)))
        self.assertTrue(fx_charts.is_two_feed("PKR=X",
                                              _points([1 / c for c in PKRUSD])))

    def test_one_way_move_is_not_two_feeds(self):
        # A devaluation: a 5% step that stays, then a steady drift.
        closes = [100.0] * 20 + [105.0 + i * 0.01 for i in range(40)]
        self.assertEqual(fx_charts.two_feed_flips(_points(closes)), 0)

    def test_a_few_odd_bars_are_not_two_feeds(self):
        closes = [56.0 + (i % 5) * 0.05 for i in range(66)]
        for i in (10, 30, 50):
            closes[i] = 54.0
        self.assertFalse(fx_charts.is_two_feed("PHP=X", _points(closes)))

    def test_no_usd_leg_is_left_alone(self):
        self.assertFalse(fx_charts.is_two_feed("EURPHP=X", _points(PKRUSD)))

    def test_repair_inverts_the_dollar_pair(self):
        clean = {"points": [{"t": 1, "c": 276.2}, {"t": 2, "c": 276.1}],
                 "historyTail": [{"t": 0, "c": 276.3}]}
        yahoo = {"symbol": "PKRUSD=X", "name": "PKR/USD", "currency": "USD",
                 "type": "CURRENCY", "marketPrice": 0.003738,
                 "points": _points(PKRUSD), "barVolumes": [0] * 30}
        with mock.patch.object(fx_charts, "tv_fx_chart",
                               return_value=clean) as tv:
            out = fx_charts.two_feed_repair("PKRUSD=X", "3mo", "1d", yahoo)
        tv.assert_called_once_with("PKR=X", "3mo", "1d")
        self.assertAlmostEqual(out["points"][-1]["c"], 1 / 276.1)
        self.assertAlmostEqual(out["historyTail"][0]["c"], 1 / 276.3)
        # Yahoo's live price sat on the bad feed, so the clean close stands.
        self.assertAlmostEqual(out["marketPrice"], 1 / 276.1)
        self.assertNotIn("barVolumes", out)
        self.assertEqual(out["name"], "PKR/USD")
        self.assertFalse(fx_charts.is_two_feed("PKRUSD=X", out["points"]))


if __name__ == "__main__":
    unittest.main()
