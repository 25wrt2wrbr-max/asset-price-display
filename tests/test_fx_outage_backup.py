"""Yahoo not answering for a currency: a fresh TradingView chart, never an old one."""
import time
import unittest
from unittest import mock

import server
import chart_route
import wise
import fx_charts


def rows(last_day):
    return [[last_day - i * 86400 - 7200, 0, 0, 0, 60 + (40 - i) / 100]
            for i in range(40, -1, -1)]


class Backup(unittest.TestCase):
    NOW = 1796256000 + 3600          # a Thursday, 01:00 UTC
    DAY = 1796256000

    def setUp(self):
        patch = mock.patch.object(wise, "chart", return_value=None)
        patch.start()
        self.addCleanup(patch.stop)

    def run_chart(self, bars):
        down = server.UpstreamError("timeout")
        with mock.patch.object(server, "cached", lambda url, produce, **_kw: produce()), \
             mock.patch.object(server, "yahoo_chart", side_effect=down), \
             mock.patch.object(fx_charts.pse, "history_many",
                               side_effect=lambda s, **_kw: {s[0]: bars}) as hist, \
             mock.patch.object(time, "time", return_value=self.NOW):
            fx_charts._tv_fx_cache.clear()
            try:
                return chart_route.chart_data("USDPHP=X", "3mo", "1d"), hist
            finally:
                fx_charts._tv_fx_cache.clear()

    def test_current_bar_is_drawn_from_tradingview(self):
        out, _ = self.run_chart(rows(self.DAY))
        self.assertEqual(out["source"], "TradingView (FX_IDC)")
        self.assertEqual(out["lastBarBasis"], "live")
        self.assertFalse(out.get("cached"))

    def test_old_bars_keep_the_outage(self):
        with self.assertRaises(server.UpstreamError):
            self.run_chart(rows(self.DAY - 86400))

    def test_the_backup_skips_the_ten_minute_copy(self):
        with mock.patch.object(fx_charts.pse, "history_many",
                               return_value={"FX_IDC:USDPHP": rows(self.DAY)}) as hist, \
             mock.patch.object(fx_charts, "TV_FX_AT_ONCE", 1), \
             mock.patch.object(time, "time", return_value=self.NOW):
            fx_charts._tv_fx_cache.clear()
            fx_charts.fx_outage_chart("USDPHP=X", "3mo", "1d")
            fx_charts.fx_outage_chart("USDPHP=X", "3mo", "1d")
            fx_charts._tv_fx_cache.clear()
        self.assertEqual(hist.call_count, 2)


if __name__ == "__main__":
    unittest.main()
