"""The recent-assets scan includes every Ondo asset on its PHP chart."""

import io
import time
import unittest
from unittest import mock

import faults
import ondolist
import ondopeso
import phpcoins
import recent
import recent_rows


def _rising_points(days=100):
    end = int(time.time()) - 60
    return [{"t": end - (days - 1 - i) * 86400, "c": 60.0 + i}
            for i in range(days)]


def _shelf(*tickers, portfolios=()):
    return ondolist._record({(t.lower() + "on") for t in tickers},
                            1_800_000_000.0, False,
                            portfolios={(p.lower() + "on") for p in portfolios})


class OndoPesoRowsTests(unittest.TestCase):
    def test_every_ondo_asset_is_scanned_and_rows_open_the_php_chart(self):
        asked = []

        def chart(symbol, span, interval):
            asked.append((symbol, span, interval))
            ticker = symbol[:-3]
            return {
                "symbol": symbol,
                "name": (ondopeso.FUNDS.get(ticker, ticker) + " PHP"),
                "type": ("Tokenized yield fund" if ticker in ondopeso.FUNDS
                         else "Tokenized stock"),
                "historyTail": [],
                "points": _rising_points(),
                "priceHint": 2,
            }

        shelf = _shelf("PG", portfolios=("MAG7X",))
        with mock.patch("recent_rows.phpcoins.chart", side_effect=chart), \
             mock.patch.object(ondolist, "saved", return_value=shelf):
            rows, stats = recent.ondo_yield_rows()

        expected = {ticker + "PHP" for ticker in ondopeso.FUNDS}
        expected |= {"PGPHP", "MAG7XPHP"}
        self.assertEqual({call[0] for call in asked}, expected)
        self.assertTrue(all(call[1:] == ("3mo", "1d") for call in asked))
        self.assertEqual({row["symbol"] for row in rows}, expected)
        self.assertEqual({row["chartSymbol"] for row in rows}, expected)
        self.assertIn("PGPHP", {row["ticker"] for row in rows})
        self.assertEqual({row["market"] for row in rows
                          if row["symbol"] in ("USDYPHP", "OUSGPHP")},
                         {"Ondo yield fund"})
        self.assertEqual({row["market"] for row in rows
                          if row["symbol"] in ("PGPHP", "MAG7XPHP")},
                         {"Ondo peso"})
        self.assertEqual(stats["universe"], len(expected))
        self.assertEqual(stats["missing"], [])
        self.assertEqual(stats["verdicts"]["bullish"], len(expected))

    def test_a_stopped_price_is_hidden_quietly(self):
        old = [[int(time.time()) - 40 * 86400, 1.0]]

        def chart(symbol, span, interval):
            if symbol == "USDYPHP":
                raise phpcoins.RateError("no current USDY price") from ondopeso.Stale(
                    "USDY", old)
            return {"name": "OUSG PHP", "historyTail": [],
                    "points": _rising_points()}

        with mock.patch("recent_rows.phpcoins.chart", side_effect=chart), \
             mock.patch.object(ondolist, "saved", return_value=None), \
             mock.patch.object(recent.faults, "note") as note:
            rows, stats = recent.ondo_yield_rows()

        self.assertEqual([row["ticker"] for row in rows], ["OUSG"])
        self.assertEqual(stats["missing"], [])
        self.assertEqual(stats["stale"][0]["ticker"], "USDY")
        self.assertEqual(stats["stale"][0]["chartSymbol"], "USDYPHP")
        self.assertGreater(stats["stale"][0]["days"], 5)
        note.assert_not_called()

    def test_one_failed_fund_does_not_hide_the_other(self):
        def chart(symbol, span, interval):
            if symbol == "USDYPHP":
                raise RuntimeError("source unavailable")
            return {"name": "OUSG PHP", "historyTail": [],
                    "points": _rising_points()}

        with mock.patch("recent_rows.phpcoins.chart", side_effect=chart), \
             mock.patch.object(ondolist, "saved", return_value=None), \
             mock.patch.object(recent.faults, "note"):
            rows, stats = recent.ondo_yield_rows()

        self.assertEqual([row["ticker"] for row in rows], ["OUSG"])
        self.assertEqual(stats["missing"], ["USDY"])
        self.assertEqual(stats["universe"], len(ondopeso.FUNDS))
        self.assertEqual(stats["verdicts"]["bullish"], 1)

    def test_a_shelf_outage_prints_one_quiet_failure_not_one_per_ticker(self):
        faults.reset()
        self.addCleanup(faults.reset)
        out = io.StringIO()

        def chart(symbol, span, interval):
            raise RuntimeError("source unavailable")

        shelf = _shelf("PG", "MSFT")
        with mock.patch("recent_rows.phpcoins.chart", side_effect=chart), \
             mock.patch.object(ondolist, "saved", return_value=shelf), \
             mock.patch.object(faults.sys, "stderr", out):
            rows, stats = recent.ondo_yield_rows()
        lines = out.getvalue().splitlines()
        self.assertEqual(rows, [])
        self.assertEqual(len(lines), 1)
        self.assertIn("quiet failure: recent Ondo peso:", lines[0])

    def test_peso_rows_match_the_shelf_by_their_asset(self):
        shelf = _shelf("DIS", "BRK.B", portfolios=("MAG7X",))

        def row(ticker):
            return {"market": "Ondo peso", "ticker": ticker, "symbol": ticker}

        listed = [row("DISPHP"), row("BRK.BPHP"), row("MAG7XPHP")]
        self.assertEqual(
            recent.actionable(listed + [row("GONEPHP")], shelf), listed)

    def test_a_restart_keeps_the_saved_peso_rows(self):
        import server
        now = int(time.time())
        shelf = _shelf("DIS")
        rows = [{"market": "Ondo peso", "ticker": t, "symbol": t,
                 "direction": "bullish", "last": now, "since": now}
                for t in ("DISPHP", "GONEPHP")]
        state = {"payload": None, "error": None, "started": 0.0,
                 "last_attempt": 0.0, "running": False}
        with mock.patch.dict(server._recent_state, state), \
             mock.patch.object(server.diskcache, "load",
                               return_value=(now, {"rows": rows, "stats": {}})), \
             mock.patch.object(ondolist, "saved", return_value=shelf):
            server.seed_recent()
            kept = server._recent_state["payload"]["rows"]
        self.assertEqual([r["symbol"] for r in kept], ["DISPHP"])


if __name__ == "__main__":
    unittest.main()
