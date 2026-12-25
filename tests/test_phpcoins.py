"""Coins priced in pesos (`phpcoins`). Offline: every source is a mock."""
import calendar
import json
import pathlib
import tempfile
import time
import unittest
from unittest import mock

import server  # noqa: F401 - first, as the app imports it
import coinsph
import crypto
import ondopeso
import phpcoins
import preipo
import wise

DAY = 86400


def ts(text):
    return calendar.timegm(time.strptime(text, "%Y-%m-%d %H:%M"))


def day(text):
    return ts(text + " 00:00")


# December 2026: the 7th is a Monday, the 8th a holiday in the Philippines,
# the 12th and 13th a weekend.
WEDNESDAY = ts("2026-12-09 12:00")
SATURDAY = ts("2026-12-12 12:00")


def card(bars, source="Binance", tail=None):
    """What `crypto.chart` answers; `bars` is [(date, usd close), ...]."""
    out = {"symbol": "BTC-USD", "name": "Bitcoin USD", "source": source,
           "currency": "USD", "exchange": source, "type": "CRYPTOCURRENCY",
           "points": [{"t": day(d), "c": c} for d, c in bars],
           "volumes": [10.0 + i for i in range(len(bars))]}
    if tail is not None:
        out["historyTail"] = [{"t": day(d), "c": c, "v": 1.0} for d, c in tail]
    return out


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.bsp_file = pathlib.Path(folder.name) / "bsp.json"
        self.bsp({})
        self.patch(phpcoins, "BSP_FILE", new=self.bsp_file)
        self.addCleanup(setattr, phpcoins, "_bsp", None)

        self.market = {}
        self.coins = {}
        self.coins_age = 5.0
        self.coins_stale = False
        self.now = WEDNESDAY
        self.patch(wise, "usd_bars", side_effect=lambda code, now=None: [
            {"t": t, "c": c} for t, c in sorted(self.market.items())])
        self.daily = self.patch(coinsph, "daily", side_effect=lambda: (
            self.coins, self.coins_age, self.coins_stale))
        self.usd = self.patch(crypto, "chart")
        self.kraken = self.patch(crypto, "_kraken_rows", return_value=[])

    def patch(self, target, name, **kwargs):
        patcher = mock.patch.object(target, name, **kwargs)
        out = patcher.start()
        self.addCleanup(patcher.stop)
        return out

    def bsp(self, listed):
        self.bsp_file.write_text(json.dumps({"published": listed}))
        phpcoins._bsp = None

    def table(self, *days, now=None):
        rates = phpcoins.rate_table([day(d) for d in days], now or self.now)
        return {time.strftime("%m-%d", time.gmtime(t)): v
                for t, v in rates.items()}

    def chart(self, symbol="BTC-PHP", span="3mo", interval="1d"):
        return phpcoins.chart(symbol, span, interval, now=self.now)


class BspTests(Base):
    def test_a_day_takes_the_figure_listed_the_next_banking_day(self):
        self.bsp({"2026-12-03": 58.3, "2026-12-01": 58.1, "2026-12-02": 58.2})
        self.assertEqual(self.table("2026-12-01", "2026-12-02", "2026-12-03"),
                         {"12-01": (58.2, "BSP"), "12-02": (58.3, "BSP"),
                          "12-03": (58.3, "carried")})   # not listed yet

    def test_friday_takes_mondays_listing(self):
        self.bsp({"2026-12-04": 58.4, "2026-12-07": 58.7})
        self.assertEqual(self.table("2026-12-04"), {"12-04": (58.7, "BSP")})

    def test_a_holiday_takes_wise_and_the_day_before_skips_over_it(self):
        self.bsp({"2026-12-07": 58.0, "2026-12-09": 59.0})
        self.market = {day("2026-12-07"): 60.0, day("2026-12-08"): 60.8}
        self.assertEqual(self.table("2026-12-07", "2026-12-08"),
                         {"12-07": (59.0, "BSP"), "12-08": (60.8, "Wise")})

    def test_a_missing_file_leaves_the_other_sources(self):
        self.bsp_file.unlink()
        phpcoins._bsp = None
        self.market = {day("2026-12-07"): 60.0}
        self.assertEqual(self.table("2026-12-07"), {"12-07": (60.0, "Wise")})


class TodayAndWeekendTests(Base):
    def test_today_never_takes_bsp(self):
        self.bsp({"2026-12-09": 58.0, "2026-12-10": 59.0})
        self.market = {day("2026-12-09"): 60.0}
        self.coins = {day("2026-12-09"): 61.0}
        self.assertEqual(self.table("2026-12-09"), {"12-09": (60.0, "Wise")})
        self.market = {}
        self.assertEqual(self.table("2026-12-09"), {"12-09": (61.0, "Coins.ph")})

    def test_today_without_wise_refuses_an_old_coins_copy(self):
        self.coins = {day("2026-12-09"): 61.0}
        self.coins_age = 2 * coinsph.CACHE_TTL + 1
        self.assertEqual(self.table("2026-12-09"), {})

    def test_a_weekend_takes_coins_over_bsp_and_wise(self):
        self.now = WEDNESDAY + 7 * DAY
        self.bsp({"2026-12-12": 1.0, "2026-12-13": 2.0, "2026-12-14": 3.0})
        self.market = {day("2026-12-12"): 4.0, day("2026-12-13"): 5.0}
        self.coins = {day("2026-12-12"): 61.0, day("2026-12-13"): 61.5}
        self.assertEqual(self.table("2026-12-12", "2026-12-13"),
                         {"12-12": (61.0, "Coins.ph"),
                          "12-13": (61.5, "Coins.ph")})

    def test_a_past_weekend_may_use_an_old_coins_copy(self):
        self.now = WEDNESDAY + 7 * DAY
        self.coins = {day("2026-12-12"): 61.0}
        self.coins_stale, self.coins_age = True, 3600.0
        self.assertEqual(self.table("2026-12-12"), {"12-12": (61.0, "Coins.ph")})

    def test_a_day_with_no_source_carries_five_days_and_no_further(self):
        self.now = WEDNESDAY + 30 * DAY
        self.market = {day("2026-12-07"): 60.0}
        self.assertEqual(self.table("2026-12-12", "2026-12-13"),
                         {"12-12": (60.0, "carried")})   # 13th is six days on

    def test_stale_coins_on_a_weekend_raises(self):
        self.now = SATURDAY
        self.usd.return_value = card([("2026-12-11", 100.0),
                                      ("2026-12-12", 101.0)])
        self.coins = {day("2026-12-12"): 61.0}
        # Friday has a rate; it must not stand in for Saturday.
        self.market = {day("2026-12-11"): 60.0}
        for stale, age in ((True, 5.0), (False, 2 * coinsph.CACHE_TTL + 1)):
            with self.subTest(stale=stale, age=age):
                self.coins_stale, self.coins_age = stale, age
                with self.assertRaises(phpcoins.RateError):
                    self.chart()

    def test_coins_down_on_a_weekend_raises(self):
        self.now = SATURDAY
        self.usd.return_value = card([("2026-12-11", 100.0),
                                      ("2026-12-12", 101.0)])
        self.market = {day("2026-12-11"): 60.0}
        self.daily.side_effect = coinsph.CoinsError("down")
        with self.assertRaises(phpcoins.RateError):
            self.chart()

    def test_a_fresh_weekend_is_drawn(self):
        self.now = SATURDAY
        self.usd.return_value = card([("2026-12-11", 100.0),
                                      ("2026-12-12", 101.0)])
        self.market = {day("2026-12-11"): 60.0}
        self.coins = {day("2026-12-12"): 61.0}
        out = self.chart()
        self.assertEqual([p["c"] for p in out["points"]], [6000.0, 6161.0])
        self.assertEqual(out["fx"], {"rate": 61.0, "source": "Coins.ph",
                                     "days": {"Wise": 1, "Coins.ph": 1}})


class ChartTests(Base):
    def test_the_payload_is_dollars_times_each_days_rate(self):
        self.usd.return_value = card([("2026-12-07", 100.0),
                                      ("2026-12-08", 110.0),
                                      ("2026-12-09", 120.0)])
        self.bsp({"2026-12-07": 1.0, "2026-12-09": 58.0})
        self.market = {day("2026-12-08"): 59.0, day("2026-12-09"): 60.0}
        out = self.chart(" btc-php ")
        self.usd.assert_called_once_with("BTC-USD", "3mo", "1d")
        self.assertEqual([p["c"] for p in out["points"]],
                         [5800.0, 6490.0, 7200.0])
        self.assertEqual((out["symbol"], out["name"], out["currency"]),
                         ("BTC-PHP", "Bitcoin PHP", "PHP"))
        self.assertEqual((out["marketPrice"], out["previousClose"]),
                         (7200.0, 6490.0))
        self.assertEqual(out["volumes"], [10.0, 11.0, 12.0])
        self.assertTrue(out["synthetic"])

    def test_bars_before_the_window_become_the_history_tail(self):
        self.usd.return_value = card([("2026-12-08", 2.0), ("2026-12-09", 3.0)],
                                     tail=[("2026-09-01", 1.0)])
        self.market = {day(d): 50.0 for d in
                       ("2026-09-01", "2026-12-08", "2026-12-09")}
        out = self.chart()
        self.assertEqual(out["historyTail"],
                         [{"t": day("2026-09-01"), "c": 50.0, "v": 1.0}])
        self.assertEqual(len(out["points"]), 2)

    def test_a_past_day_with_no_rate_is_left_out(self):
        self.usd.return_value = card([("2026-11-02", 1.0), ("2026-12-09", 3.0)])
        self.market = {day("2026-12-09"): 50.0}
        out = self.chart()
        self.assertEqual(out["points"], [{"t": day("2026-12-09"), "c": 150.0}])
        self.assertEqual(out["volumes"], [11.0])


class UnknownCoinTests(Base):
    def test_a_symbol_of_another_shape_is_none(self):
        for symbol in ("BTC-USD", "PHP=X", "X-PHP", "ABCDEFGHIJK-PHP", "", None):
            with self.subTest(symbol=symbol):
                self.assertIsNone(self.chart(symbol))
        self.usd.assert_not_called()

    def test_a_coin_crypto_does_not_know_is_none(self):
        self.usd.side_effect = crypto.CryptoError("not a chartable crypto pair")
        self.assertIsNone(self.chart("NOPE-PHP"))


class BackfillTests(Base):
    BARS = [("2026-12-08", 30.0), ("2026-12-09", 31.0)]

    def rows(self, *items):
        """Kraken's rows as `crypto._kraken_rows` hands them over."""
        return [[day(d) * 1000, None, None, None, c, 7.0,
                 (day(d) + DAY) * 1000] for d, c in items]

    def setUp(self):
        super().setUp()
        # Binance lists it: never decided by the live coin list.
        self.patch(crypto, "coin", return_value={"ticker": "HYPEUSDT"})
        self.market = {day(d): 50.0 for d in
                       ("2026-12-04", "2026-12-07", "2026-12-08", "2026-12-09")}
        self.usd.return_value = card(self.BARS)

    def test_a_late_binance_listing_gets_older_days_from_kraken(self):
        self.kraken.return_value = self.rows(
            ("2026-12-04", 28.0), ("2026-12-07", 29.0), ("2026-12-08", 999.0))
        out = self.chart("HYPE-PHP")
        self.kraken.assert_called_once_with("HYPE", "1d", crypto.KRAKEN_MAX_BARS)
        self.assertEqual([p["c"] for p in out["points"]],
                         [1400.0, 1450.0, 1500.0, 1550.0])
        self.assertEqual(out["volumes"], [7.0, 7.0, 10.0, 11.0])
        self.assertEqual(out["exchange"], "Binance + Kraken × USD/PHP")

    def test_nothing_older_on_kraken_keeps_binance_alone(self):
        out = self.chart("HYPE-PHP")
        self.assertEqual(len(out["points"]), 2)
        self.assertEqual(out["exchange"], "Binance × USD/PHP")

    def test_no_backfill_when_binance_already_has_history(self):
        self.usd.return_value = card(self.BARS, tail=[("2026-12-07", 29.0)])
        self.chart("HYPE-PHP")
        self.kraken.assert_not_called()

    def test_no_backfill_for_a_kraken_series_or_weekly_bars(self):
        self.usd.return_value = card(self.BARS, source="Kraken")
        self.chart("HYPE-PHP")
        self.usd.return_value = card([("2026-11-30", 30.0),
                                      ("2026-12-07", 31.0)])
        self.coins = {day("2026-12-06"): 51.0}
        self.chart("HYPE-PHP", interval="1wk")
        self.kraken.assert_not_called()


class WeeklyTests(Base):
    def test_a_past_week_takes_friday_and_the_forming_one_today(self):
        # Weekly bars open on Monday: the first week's Friday is the 4th.
        self.usd.return_value = card([("2026-11-30", 100.0),
                                      ("2026-12-07", 110.0)])
        self.coins = {day("2026-12-06"): 9.0}
        self.market = {day("2026-12-04"): 61.0, day("2026-12-07"): 2.0,
                       day("2026-12-09"): 60.0}
        out = self.chart(interval="1wk")
        self.usd.assert_called_once_with("BTC-USD", "3mo", "1wk")
        self.assertEqual(out["points"],
                         [{"t": day("2026-11-30"), "c": 6100.0},
                          {"t": day("2026-12-07"), "c": 6600.0}])
        self.assertEqual(out["fx"]["days"], {"Wise": 2})
        self.assertEqual(out["historyTail"], [])


class AntpphpPreipoTests(Base):
    """The CSV's equivalent dollar prices in ANTPHP, at each day's USD/PHP."""

    CSV = [
        {"day": "2026-11-06", "c": 94.29, "source": "Trade.xyz",
         "quality": "previously reported value not independently reverified"},
        {"day": "2026-11-18", "c": 98.33, "source": "Trade.xyz",
         "quality": "previously reported value not independently reverified"},
    ]

    def setUp(self):
        super().setUp()
        self.patch(ondopeso, "ticker_of",
                   side_effect=lambda s: "ANT" if s == "ANTPHP" else None)
        self.patch(ondopeso, "bars", return_value=(
            {"name": "Anthropic (Ondo Tokenized) USD", "source": "Ondo",
             "type": "Tokenized stock", "liveLastBar": True},
            [{"t": day("2026-11-19"), "c": 97.17, "v": 0},
             {"t": day("2026-12-09"), "c": 100.0, "v": 0}]))
        self.patch(preipo, "csv_rows", return_value=list(self.CSV))
        self.market = {day(d): 60.0 for d in
                       ("2026-11-06", "2026-11-18", "2026-11-19", "2026-12-09")}

    def test_csv_bars_are_converted_and_prepended(self):
        out = self.chart("ANTPHP")
        expected = [round(c * 60, 8) for c in (94.29, 98.33, 97.17, 100.0)]
        self.assertEqual([p["c"] for p in out["points"]], expected)
        self.assertEqual(out["preipo"]["bars"], 2)
        self.assertEqual(out["preipo"]["from"], "2026-11-06")
        self.assertEqual(out["preipo"]["to"], "2026-11-18")
        self.assertIn("USD/PHP rate", out["preipo"]["note"])
        self.assertIn("Trade.xyz", out["preipo"]["note"])
        self.assertNotIn("volumes", out)

    def test_older_dollar_bars_go_in_the_history_tail(self):
        with mock.patch.object(phpcoins.onset, "window",
                               return_value=[2, 3]):
            out = self.chart("ANTPHP", "1mo")
        expected = [round(c * 60, 8) for c in (94.29, 98.33)]
        self.assertEqual([p["c"] for p in out["points"]],
                         [round(97.17 * 60, 8), 6000.0])
        self.assertEqual([p["c"] for p in out["historyTail"]], expected)
        self.assertEqual(out["preipo"]["bars"], 0)
        self.assertEqual(out["preipo"]["tail"], 2)

    def test_weekly_charts_and_other_ondo_tokens_are_untouched(self):
        self.assertNotIn("preipo", self.chart("ANTPHP", "3mo", "1wk"))
        self.assertIsNone(self.chart("MCDPHP"))


if __name__ == "__main__":
    unittest.main()
