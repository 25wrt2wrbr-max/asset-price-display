"""A requested range must either be covered or say how far back history goes.

Measured 2026-12-24, WENPHP asked for `6mo` drew only 76 bars from 2026-09-09
to 2026-12-24 while the headline still called it a "six-month move". Ondo
publishes `primaryMarketPrice` only from WEN's token launch day (2026-09-09);
the underlying NYSE share has the earlier daily closes in `us_bars`. Short
Ondo peso charts now take those earlier closes, scaled once at the join, and
any chart whose source still falls short ships `coverage` so the page names the
real history instead of claiming the requested range.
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

    def test_six_months_gets_the_underlying_shares_before_launch(self):
        card, bars = ondopeso.bars("WEN", "6mo", "1d", NOW)
        self.assertEqual(time.strftime("%Y-%m-%d", time.gmtime(bars[0]["t"])),
                         "2026-06-24")
        self.assertEqual(time.strftime("%Y-%m-%d", time.gmtime(bars[-1]["t"])),
                         "2026-12-24")
        self.assertTrue(card["liveLastBar"])
        ext = card["extended"]
        self.assertEqual(ext["underlying"], "WEN")
        self.assertEqual(ext["to"], "2026-09-09")
        self.assertEqual(ext["bars"], len([b for b in bars if b["t"] < day("2026-09-09")]))
        # The join has no step: the last added bar leads into the first Ondo bar.
        first_ondo = next(i for i, b in enumerate(bars) if b["t"] >= day("2026-09-09"))
        stamp = bars[first_ondo - 1]["t"]
        self.assertAlmostEqual(bars[first_ondo - 1]["c"],
                               self.shares[stamp] * self.factor, places=6)
        self.assertAlmostEqual(bars[first_ondo]["c"] / self.factor,
                               self.shares[day("2026-09-09")], places=4)

    def test_a_three_month_chart_keeps_ondo_bars_only(self):
        card, bars = ondopeso.bars("WEN", "3mo", "1d", NOW)
        self.assertNotIn("extended", card)
        self.assertEqual(time.strftime("%Y-%m-%d", time.gmtime(bars[0]["t"])),
                         "2026-09-09")

    def test_no_ratio_is_guessed_without_a_shared_first_day(self):
        drop = self.us_record["s"].index(day("2026-09-09"))
        self.us_record["s"].pop(drop)
        self.us_record["c"].pop(drop)
        card, bars = ondopeso.bars("WEN", "6mo", "1d", NOW)
        self.assertNotIn("extended", card)
        self.assertEqual(bars[0]["t"], day("2026-09-09"))

    def test_a_wildly_different_share_price_is_not_spliced(self):
        self.us_record["c"] = [c * 5 for c in self.us_record["c"]]
        card, bars = ondopeso.bars("WEN", "6mo", "1d", NOW)
        self.assertNotIn("extended", card)
        self.assertEqual(bars[0]["t"], day("2026-09-09"))

    def test_no_underlying_store_leaves_the_short_history_alone(self):
        with mock.patch.object(us_bars, "get", return_value=None):
            card, bars = ondopeso.bars("WEN", "6mo", "1d", NOW)
        self.assertNotIn("extended", card)
        self.assertEqual(bars[0]["t"], day("2026-09-09"))

    def test_five_years_uses_the_longer_share_history_when_available(self):
        stamps = business_days("2021-12-24", "2026-12-24")
        five_years = (stamps, [self.factor * self.shares.get(s, 7.5)
                               for s in stamps])
        with mock.patch.object(ondopeso, "_share_history",
                               return_value=five_years) as fetch:
            card, bars = ondopeso.bars("WEN", "5y", "1d", NOW)
        fetch.assert_called_once_with("WEN", "5y")
        self.assertEqual(time.strftime("%Y-%m-%d", time.gmtime(bars[0]["t"])),
                         "2021-12-27")
        self.assertEqual(card["extended"]["from"], "2021-12-27")
        self.assertTrue(all(b["c"] > 0 for b in bars))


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
        with mock.patch.object(ondopeso, "ticker_of", return_value="WEN"), \
             mock.patch.object(ondopeso, "_history", return_value=onto_rows), \
             mock.patch.object(ondopeso, "saved_listing",
                               return_value={"WEN": ["assets/wenon", "Wendy's",
                                                     "Tokenized stock"]}), \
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
        self.assertEqual(payload["extended"]["bars"],
                         len([p for p in pts if p["t"] < day("2026-09-09")]))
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
