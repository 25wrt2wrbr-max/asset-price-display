"""The recent-assets scan includes both Ondo yield funds on their PHP charts."""

import time
import unittest
from unittest import mock

import ondopeso
import recent
import recent_rows


def _rising_points(days=100):
    end = int(time.time()) - 60
    return [{"t": end - (days - 1 - i) * 86400, "c": 60.0 + i}
            for i in range(days)]


class OndoYieldRowsTests(unittest.TestCase):
    def test_every_yield_fund_is_scanned_and_rows_open_the_php_chart(self):
        asked = []

        def chart(symbol, span, interval):
            asked.append((symbol, span, interval))
            return {
                "symbol": symbol,
                "name": ondopeso.FUNDS[symbol[:-3]] + " PHP",
                "historyTail": [],
                "points": _rising_points(),
                "priceHint": 2,
            }

        with mock.patch("recent_rows.phpcoins.chart", side_effect=chart):
            rows, stats = recent.ondo_yield_rows()

        expected = {ticker + "PHP" for ticker in ondopeso.FUNDS}
        self.assertEqual({call[0] for call in asked}, expected)
        self.assertTrue(all(call[1:] == ("1y", "1d") for call in asked))
        self.assertEqual({row["symbol"] for row in rows}, expected)
        self.assertEqual({row["chartSymbol"] for row in rows}, expected)
        self.assertEqual({row["market"] for row in rows}, {"Ondo yield fund"})
        self.assertEqual(stats["universe"], len(expected))
        self.assertEqual(stats["missing"], [])
        self.assertEqual(stats["verdicts"]["bullish"], len(expected))

    def test_one_failed_yield_fund_does_not_hide_the_other(self):
        def chart(symbol, span, interval):
            if symbol == "USDYPHP":
                raise RuntimeError("source unavailable")
            return {"name": "OUSG PHP", "historyTail": [],
                    "points": _rising_points()}

        with mock.patch("recent_rows.phpcoins.chart", side_effect=chart), \
             mock.patch.object(recent.faults, "note"):
            rows, stats = recent.ondo_yield_rows()

        self.assertEqual([row["ticker"] for row in rows], ["OUSG"])
        self.assertEqual(stats["missing"], ["USDY"])
        self.assertEqual(stats["universe"], len(ondopeso.FUNDS))
        self.assertEqual(stats["verdicts"]["bullish"], 1)


if __name__ == "__main__":
    unittest.main()
