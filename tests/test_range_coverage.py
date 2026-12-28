"""A requested range must either be covered or say how far back history goes.

Measured 2026-12-24, WENPHP asked for `6mo` drew only 76 bars from 2026-09-09
to 2026-12-24 while the headline still called it a "six-month move". Ondo
publishes `primaryMarketPrice` only from WEN's token launch day (2026-09-09).
Charts for 6mo, 1y, 2y and 5y prepend underlying share OHLC multiplied by
Ondo's current shares-per-token ratio, and mark those bars as proxy history.
Any chart whose source still falls short ships `coverage` so the page names
the real history instead of claiming the requested range.
"""

import calendar
import datetime as dt
import time
import unittest
from unittest import mock

import server  # noqa: F401 - first, so module aliases resolve
import chart_route
import coinsph
import market_days
import ondopeso
import phpcoins
import us_bars
import wise

DAY = 86400


def day(iso: str) -> int:
    return calendar.timegm(dt.date.fromisoformat(iso).timetuple())


NOW = day("2026-12-24") + 12 * 3600


def business_days(start: str, end: str) -> list[int]:
    first = dt.date.fromisoformat(start)
    last = dt.date.fromisoformat(end)
    out = []
    cursor = first
    while cursor <= last:
        if market_days.nyse_open_day(cursor):
            out.append(day(cursor.isoformat()))
        cursor += dt.timedelta(days=1)
    return out


class OndoExtensionTests(unittest.TestCase):
    def setUp(self):
        # Ondo WEN: 83 daily points from launch (2026-09-09), ~1.0007 share/token.
        self.onto_rows = [[stamp, 7.545313 + (stamp - day("2026-09-09")) / DAY * 0.01]
                          for stamp in range(day("2026-09-09"), day("2026-12-25"), DAY)]
        self.factor = 1.00070464
        stamps = business_days("2025-12-24", "2026-12-24")
        shares = {stamp: (7.545313 + (stamp - day("2026-09-09")) / DAY * 0.01) / self.factor
                  for stamp in stamps}
        self.shares = shares
        self.us_record = {
            "s": stamps,
            "c": [shares[stamp] for stamp in stamps],
            "v": [1_000_000.0] * len(stamps),
            "meta": {}, "tz": "America/New_York",
        }
        self.patch(ondopeso, "_history", return_value=self.onto_rows)
        self.patch(ondopeso, "saved_listing",
                   return_value={"WEN": ["assets/wenon", "Wendy's", "Tokenized stock"]})
        self.patch(us_bars, "get", return_value=self.us_record)

    def patch(self, target, name, **kwargs):
        patcher = mock.patch.object(target, name, **kwargs)
        out = patcher.start()
        self.addCleanup(patcher.stop)
        return out

    def share_proxy_setup(self):
        ratio = self.patch(ondopeso.ondo_quote, "_read",
                           return_value={"sharesPerToken": 1.25})
        stamps = business_days("2021-12-24", "2026-12-24")
        share_bars = [{"t": stamp + 12 * 3600, "o": 8, "h": 12, "l": 6, "c": 10}
                      for stamp in stamps]
        fetch = self.patch(ondopeso, "_share_fetcher", return_value=share_bars)
        self.patch(ondopeso.diskcache, "load", return_value=None)
        store = self.patch(ondopeso.diskcache, "store")
        return ratio, fetch, store, share_bars

    def test_short_ranges_scale_older_ohlc_by_the_official_current_ratio(self):
        ratio, fetch, store, share_bars = self.share_proxy_setup()
        native_start, native_close = self.onto_rows[0]

        for span, first in (("6mo", "2026-06-24"), ("1y", "2025-12-24"),
                            ("2y", "2024-12-24"), ("5y", "2021-12-27")):
            with self.subTest(span=span):
                card, bars = ondopeso.bars("WEN", span, "1d", NOW)
                # Older bars than the drawn ones are for the label's look-back.
                bars = [bar for bar in bars if bar["t"] >= day(first)]
                self.assertEqual(bars[0], {"t": day(first), "o": 10, "h": 15, "l": 7.5,
                                           "c": 12.5, "v": 0, "proxy": True})
                native = [bar for bar in bars if bar["t"] >= native_start]
                self.assertEqual(native[0], {"t": native_start, "c": native_close, "v": 0})
                ext = card["extended"]
                self.assertEqual(ext["sharesPerToken"], 1.25)
                self.assertEqual(ext["ratioSource"], "https://app.ondo.finance/assets/wenon")
                self.assertEqual(ext["from"], first)
                self.assertEqual(ext["to"], "2026-09-09")
                self.assertEqual(ext["bars"], len(bars) - len(native))
                self.assertNotIn("ondoProxyUnavailable", card)
                self.assertTrue(card["liveLastBar"])

        self.assertEqual(ratio.call_args_list, [mock.call("wenon", NOW)] * 4)
        self.assertEqual(fetch.call_args_list, [
            mock.call("WEN", "6mo"), mock.call("WEN", "1y"),
            mock.call("WEN", "2y"), mock.call("WEN", "5y"),
        ])
        self.assertEqual(store.call_args_list, [
            mock.call("ondo:share-ohlc:WEN:6mo", share_bars),
            mock.call("ondo:share-ohlc:WEN:1y", share_bars),
            mock.call("ondo:share-ohlc:WEN:2y", share_bars),
            mock.call("ondo:share-ohlc:WEN:5y", share_bars),
        ])

    def test_a_three_month_chart_keeps_ondo_bars_only(self):
        card, bars = ondopeso.bars("WEN", "3mo", "1d", NOW)
        self.assertNotIn("extended", card)
        self.assertEqual(time.strftime("%Y-%m-%d", time.gmtime(bars[0]["t"])),
                         "2026-09-09")

    def test_missing_official_ratio_keeps_native_six_month_prices(self):
        self.patch(ondopeso.ondo_quote, "_read", return_value=None)
        fetch = self.patch(ondopeso, "_share_history")
        card, bars = ondopeso.bars("WEN", "6mo", "1d", NOW)
        self.assertNotIn("extended", card)
        self.assertIn("ratio is unavailable", card["ondoProxyUnavailable"])
        self.assertEqual(bars[0]["t"], day("2026-09-09"))
        fetch.assert_not_called()

    def test_missing_share_history_keeps_native_one_year_prices(self):
        self.patch(ondopeso.ondo_quote, "_read",
                   return_value={"sharesPerToken": 1.25})
        self.patch(ondopeso, "_share_history", return_value=None)
        card, bars = ondopeso.bars("WEN", "1y", "1d", NOW)
        self.assertNotIn("extended", card)
        self.assertIn("do not cover the full 1y range", card["ondoProxyUnavailable"])
        self.assertEqual(bars[0]["t"], day("2026-09-09"))

    def test_join_scale_is_not_used_on_proxy_spans(self):
        self.patch(ondopeso.ondo_quote, "_read", return_value=None)
        self.us_record["c"] = [c * 5 for c in self.us_record["c"]]
        card, bars = ondopeso.bars("WEN", "6mo", "1d", NOW)
        self.assertNotIn("extended", card)
        self.assertEqual(bars[0]["t"], day("2026-09-09"))

    def test_underlying_join_still_scales_at_the_first_ondo_day(self):
        rows, extended = ondopeso._underlying_extension(
            "WEN", self.onto_rows, day("2026-06-24"))
        self.assertEqual(time.strftime("%Y-%m-%d", time.gmtime(rows[0][0])),
                         "2026-06-24")
        self.assertEqual(extended["to"], "2026-09-09")
        first_ondo = next(i for i, row in enumerate(rows) if row[0] >= day("2026-09-09"))
        stamp = rows[first_ondo - 1][0]
        self.assertAlmostEqual(rows[first_ondo - 1][1],
                               self.shares[stamp] * self.factor, places=6)

    def test_missing_or_invalid_official_ratio_keeps_native_prices(self):
        ratio = self.patch(ondopeso.ondo_quote, "_read")
        fetch = self.patch(ondopeso, "_share_history")
        for stats in (None, {"sharesPerToken": 0}, {"sharesPerToken": float("inf")}):
            with self.subTest(stats=stats):
                ratio.return_value = stats
                card, bars = ondopeso.bars("WEN", "5y", "1d", NOW)
                self.assertNotIn("extended", card)
                self.assertIn("ratio is unavailable", card["ondoProxyUnavailable"])
                self.assertEqual(bars[0]["t"], self.onto_rows[0][0])
        fetch.assert_not_called()

    def test_long_range_chart_writes_the_official_ratio_and_proxy_flag(self):
        self.patch(ondopeso.ondo_quote, "_read",
                   return_value={"sharesPerToken": 1.25})
        self.patch(ondopeso, "_share_history", return_value=[
            {"t": day("2021-12-27"), "o": 8, "h": 12, "l": 6, "c": 10},
        ])
        card, bars = ondopeso.bars("WEN", "5y", "1d", NOW)
        self.assertEqual(card["extended"]["sharesPerToken"], 1.25)
        self.assertEqual(card["extended"]["ratioSource"], "https://app.ondo.finance/assets/wenon")
        self.assertTrue(bars[0]["proxy"])
        self.assertEqual(bars[0]["o"], 10)

    def test_partial_share_history_is_drawn_and_labelled_short(self):
        self.patch(ondopeso.ondo_quote, "_read",
                   return_value={"sharesPerToken": 1.25})
        self.patch(ondopeso, "_share_history", return_value=[
            {"t": day("2021-12-27"), "c": None},
            {"t": day("2025-01-02"), "c": 10},
        ])
        card, bars = ondopeso.bars("WEN", "5y", "1d", NOW)
        self.assertEqual(bars[0]["t"], day("2025-01-02"))
        self.assertEqual(bars[0]["c"], 12.5)
        self.assertEqual(card["extended"]["bars"], 1)
        self.assertIn("do not cover the full 5y range", card["ondoProxyUnavailable"])


class PesoCoverageTests(unittest.TestCase):
    def test_wenphp_six_months_is_really_six_months_in_pesos(self):
        onto_rows = [[stamp, 7.545313 + (stamp - day("2026-09-09")) / DAY * 0.01]
                     for stamp in range(day("2026-09-09"), day("2026-12-25"), DAY)]
        stamps = business_days("2025-12-24", "2026-12-24")
        shares = {stamp: (7.545313 + (stamp - day("2026-09-09")) / DAY * 0.01) / 1.00070464
                  for stamp in stamps}
        us = {"s": stamps, "c": [shares[s] for s in stamps],
              "v": [1_000_000.0] * len(stamps), "meta": {},
              "tz": "America/New_York"}
        rates = {stamp: 58.0 for stamp in
                 range(day("2025-12-24"), day("2026-12-25"), DAY)}
        share_bars = [{"t": stamp + 12 * 3600, "o": 8, "h": 12, "l": 6, "c": 10}
                      for stamp in stamps]
        with mock.patch.object(ondopeso, "ticker_of", return_value="WEN"), \
             mock.patch.object(ondopeso, "_history", return_value=onto_rows), \
             mock.patch.object(ondopeso, "saved_listing",
                               return_value={"WEN": ["assets/wenon", "Wendy's",
                                                     "Tokenized stock"]}), \
             mock.patch.object(ondopeso.ondo_quote, "_read",
                               return_value={"sharesPerToken": 1.25}), \
             mock.patch.object(ondopeso, "_share_history", return_value=share_bars), \
             mock.patch.object(us_bars, "get", return_value=us), \
             mock.patch.object(wise, "usd_bars",
                               side_effect=lambda code, now=None: [
                                   {"t": t, "c": c} for t, c in sorted(rates.items())]), \
             mock.patch.object(phpcoins, "bsp_rates", return_value={}), \
             mock.patch.object(coinsph, "daily", return_value=({}, 5.0, False)):
            payload = phpcoins.chart("WENPHP", "6mo", "1d", now=NOW)
        pts = payload["points"]
        self.assertEqual(time.strftime("%Y-%m-%d", time.gmtime(pts[0]["t"])),
                         "2026-06-24")
        self.assertEqual(time.strftime("%Y-%m-%d", time.gmtime(pts[-1]["t"])),
                         "2026-12-24")
        self.assertGreater(len(pts), 120)
        self.assertEqual(payload["extended"]["sharesPerToken"], 1.25)
        self.assertEqual(payload["extended"]["bars"],
                         len([p for p in pts if p.get("proxy")]))
        self.assertTrue(pts[0]["proxy"])
        self.assertAlmostEqual(pts[0]["c"], 12.5 * 58.0, places=6)
        self.assertTrue(all(p["c"] > 0 for p in pts))
        self.assertEqual(payload["fx"]["rate"], 58.0)
        self.assertIsNotNone(payload["trend"])


class CoverageFieldTests(unittest.TestCase):
    def test_full_six_months_is_not_short(self):
        pts = [{"t": t, "c": 100.0}
               for t in business_days("2026-06-24", "2026-12-24")]
        cov = chart_route.coverage(pts, "6mo", "1d", NOW)
        self.assertFalse(cov["short"])
        self.assertEqual(cov["requestedFrom"], "2026-06-24")
        self.assertEqual(cov["from"], "2026-06-24")

    def test_september_start_is_flagged_short(self):
        pts = [{"t": t, "c": 100.0}
               for t in business_days("2026-09-09", "2026-12-24")]
        cov = chart_route.coverage(pts, "6mo", "1d", NOW)
        self.assertTrue(cov["short"])
        self.assertEqual(cov["requestedFrom"], "2026-06-24")
        self.assertEqual(cov["from"], "2026-09-09")
        self.assertEqual(cov["requested"], "6mo")

    def test_a_few_holiday_days_at_the_edge_are_not_short(self):
        pts = [{"t": t, "c": 100.0}
               for t in business_days("2026-06-26", "2026-12-24")]
        cov = chart_route.coverage(pts, "6mo", "1d", NOW)
        self.assertFalse(cov["short"])

    def test_a_weekly_chart_gets_weekly_slack(self):
        pts = [{"t": t, "c": 100.0}
               for t in range(day("2026-06-30"), day("2026-12-25"), 7 * DAY)]
        cov = chart_route.coverage(pts, "6mo", "1wk", NOW)
        self.assertFalse(cov["short"])

    def test_chart_data_ships_coverage(self):
        pts = [{"t": t, "c": 100.0 + i * 0.01}
               for i, t in enumerate(business_days("2026-09-09", "2026-12-24"))]
        payload = {"symbol": "WENPHP", "name": "Wendy's PHP", "source": "Ondo",
                   "type": "Tokenized stock", "currency": "PHP",
                   "points": pts, "volumes": [0.0] * len(pts)}
        with mock.patch.object(server, "cached", return_value=payload):
            out = server.chart_data("WENPHP", "6mo", "1d")
        self.assertTrue(out["coverage"]["short"])
        self.assertEqual(out["coverage"]["from"], "2026-09-09")
        self.assertEqual(out["range"], "6mo")


if __name__ == "__main__":
    unittest.main()
