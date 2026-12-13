"""`USDYPHP`: Ondo's daily USDY price in pesos. Offline: every source is a mock."""
import unittest

import live_quote
import phpcoins
import server
from tests.test_phpcoins import Base, day

DATES = ["2026-12-07", "2026-12-08", "2026-12-09"]


class UsdyPeso(Base):
    def setUp(self):
        super().setUp()
        self.rows = [[day(d), c] for d, c in zip(DATES, (1.10, 1.11, 1.12))]
        self.history = self.patch(phpcoins, "_ondo_history",
                                  side_effect=lambda: self.rows)
        self.market = {day(d): 60.0 for d in DATES}

    def test_both_spellings_give_ondo_price_times_peso_rate(self):
        for symbol in ("USDYPHP", "usdy-php"):
            out = self.chart(symbol)
            self.assertEqual(out["symbol"], "USDYPHP")
            self.assertEqual(out["source"], "Ondo")
            self.assertEqual(out["currency"], "PHP")
            self.assertAlmostEqual(out["marketPrice"], 67.2)
            self.assertFalse(out["liveLastBar"])
            self.assertNotIn("volumes", out)
        self.usd.assert_not_called()

    def test_weekly_bar_takes_the_week_s_last_price(self):
        out = self.chart("USDYPHP", interval="1wk")
        self.assertEqual([p["t"] for p in out["points"]], [day("2026-12-07")])
        self.assertAlmostEqual(out["marketPrice"], 67.2)

    def test_an_old_series_is_not_drawn(self):
        self.rows = [[day("2026-12-01"), 1.1]]
        with self.assertRaises(phpcoins.RateError):
            self.chart("USDYPHP")

    def test_search_offers_it_and_yahoo_is_not_asked(self):
        for text in ("usdy", "usdyphp", "usdy php"):
            self.assertEqual(server.peso_coin_rows(text)[0]["symbol"], "USDYPHP")
        self.assertFalse(live_quote.is_yahoo_symbol("USDYPHP"))


if __name__ == "__main__":
    unittest.main()
