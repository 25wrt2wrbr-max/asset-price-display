"""CNY/PHP from Wise: its day shift, weekends and the fallback (2026-12-05)."""
import calendar
import time
import unittest
from unittest import mock

import server
import wise


def ts(text):
    return calendar.timegm(time.strptime(text, "%Y-%m-%d %H:%M"))


def row(text, value):
    return {"time": ts(text) * 1000, "value": value}


def days(bars):
    return [(time.strftime("%m-%d", time.gmtime(p["t"])), p["c"]) for p in bars]


WEEK = [row("2026-12-03 00:00", 1.0), row("2026-12-04 00:00", 2.0),
        row("2026-12-05 00:00", 3.0), row("2026-12-06 00:00", 4.0),
        row("2026-12-07 00:00", 5.0)]


class DailyBarsTests(unittest.TestCase):
    def test_midnight_rate_closes_the_day_before_and_weekends_drop(self):
        rows = WEEK + [row("2026-12-08 00:00", 6.0), row("2026-12-08 09:00", 7.0)]
        self.assertEqual(days(wise.daily_bars(rows)), [
            ("12-02", 1.0), ("12-03", 2.0), ("12-04", 3.0),
            ("12-07", 6.0), ("12-08", 7.0)])

    def test_saturday_live_rate_is_fridays_close(self):
        rows = WEEK[:2] + [row("2026-12-05 02:00", 9.0)]
        self.assertEqual(days(wise.daily_bars(rows))[-1], ("12-04", 9.0))

    def test_sunday_night_live_rate_is_monday(self):
        rows = WEEK[:3] + [row("2026-12-06 23:00", 9.0)]
        self.assertEqual(days(wise.daily_bars(rows))[-2:],
                         [("12-04", 3.0), ("12-07", 9.0)])


class ChartTests(unittest.TestCase):
    NOW = ts("2026-12-05 02:00")
    ROWS = WEEK[:2] + [row("2026-12-05 02:00", 9.0)]

    def test_payload(self):
        with mock.patch.object(wise, "_read", return_value=self.ROWS):
            data = wise.chart("CNYPHP=X", "3mo", "1d", now=self.NOW)
        self.assertEqual((data["source"], data["marketPrice"],
                          data["liveLastBar"]), ("Wise", 9.0, False))

    def test_an_old_or_empty_answer_is_no_chart(self):
        for rows, now in (([], self.NOW), (self.ROWS, self.NOW + 86400)):
            with mock.patch.object(wise, "_read", return_value=rows):
                self.assertIsNone(wise.chart("CNYPHP=X", "3mo", "1d", now=now))

    def test_route_takes_wise_without_asking_yahoo(self):
        with mock.patch.object(wise, "_read", return_value=self.ROWS):
            data = wise.chart("CNYPHP=X", "3mo", "1d", now=self.NOW)
        with mock.patch.object(wise, "chart", return_value=data), \
                mock.patch.object(server, "cross_weekend_proxy",
                                  side_effect=lambda c, code: c), \
                mock.patch.object(server, "cached",
                                  side_effect=lambda k, f, **kw: f()), \
                mock.patch.object(server, "yahoo_chart") as yahoo:
            out = server.chart_data("CNYPHP=X", "3mo", "1d")
        self.assertEqual(out["source"], "Wise")
        yahoo.assert_not_called()

    def test_a_weekday_rate_is_live(self):
        rows = WEEK[:2] + [row("2026-12-08 00:00", 6.0),
                           row("2026-12-08 09:00", 7.0)]
        now = ts("2026-12-08 09:00")
        with mock.patch.object(wise, "_read", return_value=rows):
            data = wise.chart("CNYPHP=X", "3mo", "1d", now=now)
        self.assertEqual(data["points"][-1], {"t": ts("2026-12-08 00:00"), "c": 7.0})
        self.assertTrue(data["liveLastBar"])
        self.assertEqual(server.last_bar_basis(data, now), "live")

    def miss(self, tv):
        with mock.patch.object(wise, "chart", return_value=None), \
                mock.patch.object(server, "tv_fx_prefetch"), \
                mock.patch.object(server, "cross_weekend_proxy",
                                  side_effect=lambda c, code: c), \
                mock.patch.object(server, "tv_fx_chart", **tv), \
                mock.patch.object(server, "cached",
                                  side_effect=lambda k, f, **kw: f()), \
                mock.patch.object(server, "yahoo_chart",
                                  side_effect=RuntimeError("asked Yahoo")):
            return server.chart_data("CNYPHP=X", "3mo", "1d")

    def test_a_wise_miss_draws_tradingview_without_yahoo(self):
        with mock.patch.object(wise, "_read", return_value=self.ROWS):
            data = dict(wise.chart("CNYPHP=X", "3mo", "1d", now=self.NOW),
                        source="TradingView (FX_IDC)")
        self.assertEqual(self.miss({"return_value": data})["source"],
                         "TradingView (FX_IDC)")

    def test_which_symbols_are_priced_in_pesos(self):
        self.assertEqual(
            [wise.base_of(s) for s in ("PHP=X", "USDPHP=X", "CNYPHP=X",
                                       "PHPJPY=X", "EURUSD=X", "PHPPHP=X")],
            ["USD", "USD", "CNY", None, None, None])

    def test_both_missing_falls_to_the_older_path(self):
        with self.assertRaisesRegex(RuntimeError, "asked Yahoo"):
            self.miss({"side_effect": LookupError("none")})


if __name__ == "__main__":
    unittest.main()
