"""Ondo assets priced in pesos (`USDYPHP`, `MCDPHP`). Offline: every source is a mock."""
import email.message
import time
import unittest
import urllib.error
from unittest import mock

import diskcache
import live_quote
import ondolist
import ondopeso
import phpcoins
import server
import warm
from tests.test_phpcoins import Base, day

DATES = ["2026-12-07", "2026-12-08", "2026-12-09"]


def tag(kind):
    return [{"categorySlug": "instrument-type", "tagSlug": kind}]


class OndoPeso(Base):
    def setUp(self):
        super().setUp()
        self.disk = {}
        self.patch(diskcache, "load", side_effect=lambda key: self.disk.get(key))
        self.patch(diskcache, "store", side_effect=lambda key, value:
                   self.disk.__setitem__(key, (__import__("time").time(), value)))
        shelf = ondolist._record({"mcdon", "von", "nearon", "brk.bon", "usdy", "ousg"},
                                 self.now, False, {"mag7xon"})
        self.patch(ondolist, "saved", side_effect=lambda: shelf)
        self.points = list(zip(DATES, (1.10, 1.11, 1.12)))
        self.asked = []
        self.real_get = ondopeso._get
        self.patch(ondopeso, "_get", side_effect=self.answer)
        self.patch(ondopeso, "_blocked_until", new=0.0)
        self.patch(ondopeso, "_limit_reset", new=0.0)
        self.patch(ondopeso, "_limit_remaining", new=None)
        self.market = {day(d): 60.0 for d in DATES}

    def answer(self, path):
        self.asked.append(path)
        if path == "assets":
            return {"assets": [
                {"ticker": "MCD", "symbol": "MCDon", "assetName": "McDonald's",
                 "tags": tag("stock")},
                {"ticker": "V", "symbol": "Von", "assetName": "Visa",
                 "tags": tag("stock")},
                {"ticker": None, "symbol": "USDY", "assetName": "Yield"}]}
        if path == "portfolios":
            return {"portfolios": [{"ticker": "MAG7X", "slug": "mag7xon",
                                    "name": "Ondo Magnificent 7"}]}
        return {"primaryMarketPrice": [{"timestamp": day(d) * 1000, "value": c}
                                       for d, c in self.points]}

    def test_stock_fund_and_portfolio_are_priced_in_pesos(self):
        for symbol, path in (("MCDPHP", "assets/mcdon/history?range=all"),
                             ("VPHP", "assets/von/history?range=all"),
                             ("MAG7XPHP", "portfolios/mag7xon/history?range=all"),
                             ("OUSGPHP", "assets/ousg/history"),
                             ("USDYPHP", "assets/usdy/history"),
                             ("usdy-php", "assets/usdy/history")):
            self.disk.pop("ondo:history:USDY", None)
            out = self.chart(symbol)
            self.assertIn(path, self.asked, symbol)
            self.assertEqual(out["symbol"], symbol.upper().replace("-", ""))
            self.assertEqual((out["source"], out["currency"]), ("Ondo", "PHP"))
            self.assertAlmostEqual(out["marketPrice"], 67.2)
            self.assertNotIn("volumes", out)
        self.usd.assert_not_called()
        self.assertEqual(self.chart("MCDPHP")["name"], "McDonald's (Ondo Tokenized) PHP")
        self.assertEqual(self.chart("MCDPHP")["type"], "Tokenized stock")

    def test_today_s_token_bar_is_live_and_an_older_one_is_not(self):
        self.assertTrue(self.chart("MCDPHP")["liveLastBar"])
        self.assertFalse(self.chart("USDYPHP")["liveLastBar"])

    def test_weekly_bar_takes_the_week_s_last_price(self):
        out = self.chart("MCDPHP", interval="1wk")
        self.assertEqual([p["t"] for p in out["points"]], [day("2026-12-07")])
        self.assertAlmostEqual(out["marketPrice"], 67.2)

    def test_a_weekend_or_holiday_point_folds_into_the_trading_day(self):
        # Wednesday, Thanksgiving, Friday, a Saturday stub.
        self.points = [("2026-11-25", 1.0), ("2026-11-26", 1.05),
                       ("2026-11-27", 1.1), ("2026-11-28", 1.2)]
        self.now = day("2026-11-28") + 12 * 3600
        self.market = {day(d): 60.0 for d in ("2026-11-25", "2026-11-27")}
        out = self.chart("MCDPHP")
        self.assertEqual([p["t"] for p in out["points"]],
                         [day("2026-11-25"), day("2026-11-27")])
        self.assertEqual([round(p["c"], 6) for p in out["points"]], [63.0, 72.0])
        self.assertFalse(out["liveLastBar"])

    def test_old_series_a_stock_waits_out_a_weekend_a_fund_may_not(self):
        self.now = day("2026-12-07") + 12 * 3600          # a Monday
        self.points = [("2026-12-04", 1.1)]               # Friday's price
        self.disk.clear()
        self.market = {day("2026-12-04"): 60.0}
        self.assertEqual(self.chart("MCDPHP")["symbol"], "MCDPHP")
        with self.assertRaises(phpcoins.RateError):
            self.chart("USDYPHP")
        self.now += 2 * 86400                             # Wednesday
        with self.assertRaises(phpcoins.RateError):
            self.chart("MCDPHP")

    def test_scan_lease_is_longer_and_spread_by_ticker(self):
        with ondopeso.scan_ttl():
            tickers = ("MCD", "V", "NEAR", "BRK.B", "YEAR")
            leases = {t: ondopeso._ttl_for(t, False) for t in tickers}
        self.assertTrue(all(v >= ondopeso.SCAN_TTL for v in leases.values()))
        self.assertTrue(all(v < ondopeso.SCAN_TTL + ondopeso.SCAN_SPREAD
                            for v in leases.values()))
        self.assertGreater(len(set(leases.values())), 1)
        self.assertEqual(ondopeso._ttl_for("MCD", False), ondopeso.TOKEN_TTL)

    def test_a_blocked_refresh_keeps_the_stored_series(self):
        rows = [[day("2026-12-09"), 1.12]]
        self.disk["ondo:history:MCD"] = (time.time() - 10 * 3600, rows)
        self.patch(ondopeso, "_get", side_effect=ondopeso.RateLimited("rate limit"))
        with ondopeso.scan_ttl():
            got = ondopeso._history("MCD")
        self.assertEqual(got, rows)

    def test_a_stopped_series_names_its_rows(self):
        self.points = [("2026-10-20", 1.1)]
        self.now = day("2026-12-26") + 3600
        with self.assertRaises(ondopeso.Stale) as caught:
            ondopeso.bars("MCD", "3mo", "1d", self.now)
        self.assertEqual(caught.exception.rows[-1][0], day("2026-10-20"))
        with self.assertRaises(phpcoins.RateError) as wrapped:
            self.chart("MCDPHP")
        self.assertIsInstance(wrapped.exception.__cause__, ondopeso.Stale)

    def test_a_history_inside_its_spread_lease_is_not_refetched(self):
        now = time.time()
        with ondopeso.scan_ttl():
            ticker = next(t for t in ("MCD", "V", "NEAR", "BRK.B", "YEAR")
                          if ondopeso._ttl_for(t, False)
                          > ondopeso.SCAN_TTL + 60)
        rows = [[day("2026-12-07"), 1.1]]
        self.disk[f"ondo:history:{ticker}"] = (now - ondopeso.SCAN_TTL - 60, rows)
        self.asked.clear()
        with mock.patch.object(ondopeso.time, "time", return_value=now):
            with ondopeso.scan_ttl():
                got = ondopeso._history(ticker)
        self.assertEqual(self.asked, [])
        self.assertEqual(got, rows)

    def test_a_429_stops_calls_until_the_reset(self):
        headers = email.message.Message()
        headers["Retry-After"] = "120"
        headers["X-RateLimit-Reset"] = str(int(time.time()) + 120)
        headers["X-RateLimit-Remaining"] = "0"
        err = urllib.error.HTTPError("https://x", 429, "Too Many Requests",
                                     headers, None)
        with mock.patch.object(ondopeso.urllib.request, "urlopen",
                               side_effect=err) as open_:
            with self.assertRaises(ondopeso.RateLimited):
                self.real_get("assets")
            with self.assertRaises(ondopeso.RateLimited):
                self.real_get("assets")
        self.assertEqual(open_.call_count, 1)

    def test_a_scan_keeps_a_reserve_for_charts(self):
        self.patch(ondopeso, "_limit_reset", new=time.time() + 600)
        self.patch(ondopeso, "_limit_remaining", new=10)
        answer = mock.MagicMock()
        answer.__enter__.return_value = answer
        answer.read.return_value = b'{"ok": 1}'
        answer.headers = {}
        with mock.patch.object(ondopeso.urllib.request, "urlopen",
                               return_value=answer) as open_:
            with self.assertRaises(ondopeso.RateLimited):
                with ondopeso.scan_ttl():
                    self.real_get("assets")
            open_.assert_not_called()
            self.assertEqual(self.real_get("assets"), {"ok": 1})
            open_.assert_called_once()

    def test_warm_peso_batch_uses_the_scan_lease(self):
        seen = []

        def chart(symbol, span, interval):
            seen.append(ondopeso._ttl_for("MCD", False))
            return None

        with mock.patch.object(warm.phpcoins, "chart", side_effect=chart):
            out = warm._warm_batch_peso([("MCDPHP:1y:1d", "MCDPHP")])
        self.assertEqual(out, {"MCDPHP": warm.WARM_OUTAGE})
        self.assertEqual(len(seen), 1)
        self.assertGreater(seen[0], ondopeso.TOKEN_TTL)

    def test_listed_without_a_price_is_not_found(self):
        with self.assertRaises(LookupError):
            self.chart("BRK.BPHP")

    def test_dashed_and_unlisted_spellings_stay_out(self):
        self.assertIsNone(ondopeso.ticker_of("MCD-PHP"))
        self.assertIsNone(ondopeso.ticker_of("JPYPHP"))
        self.assertIsNone(ondopeso.ticker_of("JPYPHP=X"))

    def test_search_offers_it_and_yahoo_is_not_asked(self):
        with mock.patch.object(server.crypto, "search_coins", return_value=[]), \
                mock.patch.object(phpcoins, "coins_bases", return_value=set()):
            for text in ("v", "mcd", "mcdphp", "mcd php", "usdy", "ousg"):
                self.assertTrue(server.peso_coin_rows(text)[0]["symbol"].endswith("PHP"), text)
        with mock.patch.object(server.crypto, "search_coins",
                               return_value=[{"symbol": "NEAR-USD", "name": "NEAR"}]):
            self.assertEqual([r["symbol"] for r in server.peso_coin_rows("near")],
                             ["NEARPHP", "NEAR-PHP"])
        self.assertFalse(live_quote.is_yahoo_symbol("MCDPHP"))
        self.assertFalse(live_quote.is_yahoo_symbol("USDYPHP"))


if __name__ == "__main__":
    unittest.main()
