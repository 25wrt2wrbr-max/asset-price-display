import time
import unittest
from unittest import mock

import crypto
import interesting
import recent


class InterestingTests(unittest.TestCase):
    closes = [10, 11, 14, 12, 10, 8, 10, 12, 16, 13, 11, 9, 11, 12]

    def setUp(self):
        today = int(time.time())
        self.stamps = [today - (len(self.closes) - i) * 86400
                       for i in range(len(self.closes))]

    def test_both_swings_need_two_completed_closes_afterward(self):
        match = interesting.rising_swings(self.stamps, self.closes)
        self.assertEqual(match["swingHigh"], [14, 16])
        self.assertEqual(match["swingLow"], [8, 9])
        self.assertEqual(match["patternSince"], recent.utc_day(self.stamps[-1]))
        self.assertIsNone(interesting.rising_swings(
            self.stamps, self.closes, cutoff=self.stamps[-1]))

    def test_equal_lows_and_old_patterns_do_not_match(self):
        closes = [*self.closes[:-3], 8, 11, 12]
        self.assertIsNone(interesting.rising_swings(self.stamps, closes))
        stamps = [*self.stamps, *(self.stamps[-1] + i * 86400 for i in range(1, 16))]
        self.assertIsNone(interesting.rising_swings(stamps, self.closes + [12] * 15))

    def test_higher_low_must_rise_more_than_daily_noise(self):
        closes = [*self.closes[:-3], 8.25, 11, 12]
        self.assertIsNone(interesting.rising_swings(self.stamps, closes))

    def test_extended_hours_print_cannot_hide_a_confirmed_pattern(self):
        row = interesting.price_row(
            self.stamps, [*self.closes[:-1], 7], [0] * len(self.closes),
            "US", "ABC", "ABC", "Example", "USD",
            regular_close=[self.stamps[-1], self.closes[-1]])
        self.assertEqual(row["swingLow"], [8, 9])

    def test_spcx_breakout_can_match_before_the_next_swing_high(self):
        # Yahoo daily high, low and close, Nov 23 through Dec 14.
        candles = [
            (141.87, 133.10, 133.35), (132.50, 123.52, 125.81), (128.45, 112.93, 127.44),
            (134.44, 129.10, 133.59), (138.50, 130.06, 137.92), (140.41, 137.20, 137.50),
            (140.28, 135.25, 139.87), (140.76, 137.71, 138.74), (137.68, 130.69, 132.01),
            (132.72, 126.88, 128.20), (135.65, 127.98, 135.13), (139.34, 130.78, 137.98),
            (143.29, 137.38, 139.22), (146.90, 136.60, 144.76), (148.83, 143.79, 146.95),
        ]
        stamps = list(range(0, len(candles) * 86400, 86400))
        ranges = [[stamp, high, low] for stamp, (high, low, _) in zip(stamps, candles)]
        closes = [close for _, _, close in candles]

        def scan(candle_ranges, *, cutoff=None):
            return interesting.price_row(
                stamps, closes, [0] * len(stamps), "US", "SPCX", "SPCX", "SPCX",
                "USD", ranges=candle_ranges, cutoff=cutoff)

        match = scan(ranges)
        self.assertEqual(match["swingLow"], [112.93, 126.88])
        self.assertEqual(match["swingHigh"], [140.76, 148.83])
        self.assertEqual(match["patternStage"], "Breakout")
        self.assertEqual(match["patternSince"], recent.utc_day(stamps[-1]))
        self.assertIsNone(scan(ranges, cutoff=stamps[13]))
        self.assertIsNone(scan(ranges[:-2] + ranges[-1:]))

    def test_aster_consolidation_is_excluded_by_traded_highs_and_lows(self):
        # Binance daily high, low and close from Nov 27 through Dec 14.
        candles = [
            (.5121, .4960, .5048), (.5071, .4873, .4920), (.5022, .4870, .4962),
            (.4976, .4612, .4785), (.4915, .4717, .4818), (.4856, .4676, .4701),
            (.4746, .3792, .4020), (.4095, .3200, .3409), (.3934, .3330, .3849),
            (.4010, .3831, .3944), (.3972, .3766, .3895), (.3960, .3860, .3905),
            (.4026, .3835, .3991), (.4063, .3910, .3986), (.4027, .3861, .3932),
            (.4011, .3869, .3976), (.4043, .3875, .3957), (.4007, .3826, .3844),
        ]
        last_day = int(time.time()) // 86400 * 86400
        stamps = [last_day - (len(candles) - 1 - i) * 86400 for i in range(len(candles))]
        bars = [[stamp * 1000, close, high, low, close, 1, (stamp + 86400) * 1000 - 1]
                for stamp, (high, low, close) in zip(stamps, candles)]
        coin = {"symbol": "ASTER", "ticker": "ASTERUSDT", "name": "Aster", "rank": 64}
        self.assertIsNone(interesting.rising_swings(
            stamps, [close for _, _, close in candles], cutoff=last_day))
        with mock.patch.object(crypto, "coin", return_value=coin), \
             mock.patch.object(crypto, "_bars", return_value=(bars, "Binance")), \
             mock.patch.object(recent.cryptobull, "candidates", return_value=[coin]):
            _, stats = recent.crypto_rows()
        self.assertEqual(stats["scanned"], 1)
        self.assertNotIn("interesting", stats)

    def test_plain_neutral_asset_can_be_the_only_row_in_scan(self):
        record = {"ticker": "ABC", "chartSymbol": "ABC", "name": "Example"}
        no_rows = ([], {})
        with mock.patch.object(recent, "shelf_universe", return_value=([record], True)), \
             mock.patch("recent_rows.labeled_onset", return_value=(None, None)), \
             mock.patch("onset.steady_lean", return_value=None), \
             mock.patch.object(recent, "rate_rows", return_value=no_rows), \
             mock.patch.object(recent, "crypto_rows", return_value=no_rows), \
             mock.patch.object(recent, "bond_rows", return_value=no_rows), \
             mock.patch.object(recent, "fund_rows", return_value=no_rows), \
             mock.patch.object(recent, "ondo_portfolio_rows", return_value=no_rows), \
             mock.patch.object(recent, "ondo_yield_rows", return_value=no_rows), \
             mock.patch.object(recent.markets, "php_per_usd", return_value=None):
            payload = recent.scan(fetch_us_bars=lambda _: {
                "ABC": (self.stamps, self.closes, [0] * len(self.closes))})
        self.assertEqual(payload["rows"], [])
        self.assertEqual(payload["leaning"], [])
        self.assertEqual([row["ticker"] for row in payload["interesting"]], ["ABC"])
        self.assertEqual(payload["interesting"][0]["direction"], "neutral")
