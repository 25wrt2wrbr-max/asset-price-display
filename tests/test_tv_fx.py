"""A currency Yahoo keeps one bar for is charted from TradingView's FX feed."""

import time
import unittest
from unittest import mock

import server  # first: it loads fx_charts as part of itself
import fx_charts
import pse


class TvFxPair(unittest.TestCase):
    def test_spellings(self):
        self.assertEqual(fx_charts.tv_fx_pair("GEL=X"), "USDGEL")
        self.assertEqual(fx_charts.tv_fx_pair("gel=x"), "USDGEL")
        self.assertEqual(fx_charts.tv_fx_pair("EUR=X"), "EURUSD")
        self.assertEqual(fx_charts.tv_fx_pair("EURGEL=X"), "EURGEL")
        self.assertIsNone(fx_charts.tv_fx_pair("GEL"))
        self.assertIsNone(fx_charts.tv_fx_pair("BTC-USD"))


class TvFxChart(unittest.TestCase):
    def rows(self, n):
        now = int(time.time())
        return [[now - (n - i) * 86400, 0, 0, 0, 2.5 + i * 0.001, 0]
                for i in range(n)]

    def setUp(self):
        fx_charts._tv_fx_cache.clear()

    def test_second_read_skips_the_browser(self):
        with mock.patch.object(pse, "history_many",
                               return_value={"FX_IDC:USDGEL": self.rows(200)}) as hm, \
                mock.patch.object(fx_charts, "TV_FX_AT_ONCE", 1):
            fx_charts.tv_fx_chart("GEL=X", "3mo", "1d", {})
            fx_charts.tv_fx_chart("GEL=X", "3mo", "1d", {})
        self.assertEqual(hm.call_count, 1)

    def test_builds_series_and_keeps_snapshot(self):
        snap = {"symbol": "GEL=X", "name": "USD/GEL", "currency": "GEL",
                "marketPrice": 2.58, "points": [{"t": 1, "c": 2.58}],
                "barVolumes": [0]}
        with mock.patch.object(pse, "history_many",
                               return_value={"FX_IDC:USDGEL": self.rows(200)}) as hm:
            out = fx_charts.tv_fx_chart("GEL=X", "3mo", "1d", snap)
        self.assertEqual(hm.call_args[0][0], ["FX_IDC:USDGEL"])
        self.assertGreater(len(out["points"]), 50)
        self.assertLessEqual(len(out["points"]), 92)
        self.assertTrue(out["historyTail"])
        self.assertEqual(out["name"], "USD/GEL")
        self.assertEqual(out["marketPrice"], 2.58)
        self.assertEqual(out["source"], "TradingView (FX_IDC)")
        self.assertNotIn("barVolumes", out)
        self.assertIsNotNone(out["trend"])

    def test_no_series_is_lookup_error(self):
        with mock.patch.object(pse, "history_many", return_value={}):
            with self.assertRaises(LookupError):
                fx_charts.tv_fx_chart("GEL=X", "3mo", "1d", {})


class StampsLineUpWithYahoo(unittest.TestCase):
    def test_22utc_open_becomes_that_days_midnight(self):
        fx_charts._tv_fx_cache.clear()
        monday = 1795996800 - 86400 * 1          # some 00:00 UTC
        rows = [[monday - 7200 + i * 86400, 0, 0, 0, 2.5 + i * 0.01, 0]
                for i in range(-80, 1)]
        rows = [r for r in rows if r[0] < time.time()]
        with mock.patch.object(pse, "history_many",
                               return_value={"FX_IDC:USDGEL": rows}):
            out = fx_charts.tv_fx_chart("GEL=X", "3mo", "1d", {})
        self.assertTrue(all(p["t"] % 86400 == 0 for p in out["points"]))


class CrossMatchesByDay(unittest.TestCase):
    def test_23utc_and_00utc_legs_overlap_fully(self):
        base = (int(time.time()) // 86400 - 60) * 86400
        gel = [{"t": base + i * 86400, "c": 2.6} for i in range(50)]         # 00:00
        php = [{"t": base + i * 86400 - 3600, "c": 63.0} for i in range(50)]  # 23:00
        legs = {"GEL=X": {"points": gel, "source": "TradingView (FX_IDC)"},
                "PHP=X": {"points": php, "source": "Yahoo"}}
        with mock.patch.object(server, "chart_data",
                               side_effect=lambda s, *_: legs[s]):
            out = fx_charts.fx_cross_chart("GELPHP=X", "3mo", "1d")
        self.assertEqual(len(out["points"]), 50)
        self.assertAlmostEqual(out["points"][0]["c"], 63.0 / 2.6, places=4)
        self.assertEqual(out["source"], "Yahoo + TradingView (USD legs)")


class ChartRouteUsesIt(unittest.TestCase):
    def test_one_bar_yahoo_answer_is_replaced(self):
        one = {"symbol": "GEL=X", "name": "USD/GEL", "currency": "GEL",
               "type": "CURRENCY", "marketPrice": 2.58,
               "points": [{"t": int(time.time()), "c": 2.58}], "source": "Yahoo"}
        rows = TvFxChart().rows(200)
        server._cache.clear()
        fx_charts._tv_fx_cache.clear()
        with mock.patch.object(server, "yahoo_chart", return_value=dict(one)), \
                mock.patch.object(pse, "history_many",
                                  return_value={"FX_IDC:USDGEL": rows}), \
                mock.patch.object(server, "_store_chart"):
            out = server.chart_data("GEL=X", "3mo", "1d")
        server._cache.clear()
        self.assertGreater(len(out["points"]), 50)
        self.assertEqual(out["source"], "TradingView (FX_IDC)")


if __name__ == "__main__":
    unittest.main()
