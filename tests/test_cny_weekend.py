"""CNY/PHP's synthetic weekend price: Coins.ph USDC/PHP over USD/CNY."""
import calendar
import time
import unittest
from unittest import mock

import server
import coinsph
import fx_charts
import wise


def ts(text):
    return calendar.timegm(time.strptime(text, "%Y-%m-%d %H:%M"))


def day(text):
    return ts(text + " 00:00")


SUNDAY = ts("2026-12-05 18:00")          # Sunday 02:00 in Manila
TUESDAY = ts("2026-12-08 05:00")
COINS = {day("2026-11-28"): 66.0, day("2026-11-29"): 66.6,
         day("2026-12-04"): 99.0, day("2026-12-05"): 64.0}
LEG = [{"t": day("2026-11-27"), "c": 6.6}, {"t": day("2026-12-04"), "c": 6.4}]


def card():
    return {"symbol": "CNYPHP=X", "type": "CURRENCY", "marketPrice": 9.6,
            "previousClose": 9.5, "source": "Wise",
            "points": [{"t": day("2026-11-27"), "c": 9.5},
                       {"t": day("2026-12-03"), "c": 9.55},
                       {"t": day("2026-12-04"), "c": 9.6}]}


class CrossWeekendTests(unittest.TestCase):
    def proxy(self, now=SUNDAY, coins=COINS, leg=LEG, age=5.0, base=None):
        read = (mock.patch.object(coinsph, "daily", side_effect=coins)
                if isinstance(coins, Exception) else
                mock.patch.object(coinsph, "daily",
                                  return_value=(coins, age, False)))
        with read, mock.patch.object(wise, "usd_bars", return_value=leg):
            return fx_charts.cross_weekend_proxy(base or card(), "CNY", now=now)

    def test_weekend_bars_are_coins_over_the_last_weekday_leg(self):
        out = self.proxy()
        by_day = {p["t"]: p["c"] for p in out["points"]}
        self.assertEqual(by_day[day("2026-11-28")], 10.0)     # 66.0 / 6.6
        self.assertEqual(by_day[day("2026-12-05")], 10.0)     # 64.0 / 6.4
        self.assertEqual(by_day[day("2026-12-04")], 9.6)      # weekday untouched
        self.assertEqual((out["marketPrice"], out["previousClose"]), (10.0, 9.6))
        self.assertEqual(out["weekendProxy"]["pair"], "USDC/PHP ÷ Wise USD/CNY")
        self.assertEqual(out["weekendProxy"]["usdRate"], 6.4)
        self.assertEqual(server.last_bar_basis(out, now=SUNDAY), "weekend")

    def test_no_leg_or_an_old_leg_hides_the_weekend_card(self):
        for leg in ([], LEG[:1]):
            out = self.proxy(leg=leg)
            self.assertTrue(out["cached"])
            self.assertEqual(out["points"], card()["points"])

    def test_a_coins_outage_hides_a_weekend_card_only(self):
        down = coinsph.CoinsError("down")
        self.assertTrue(self.proxy(coins=down)["cached"])
        self.assertNotIn("cached", self.proxy(coins=down, now=TUESDAY))

    def test_an_old_coins_copy_is_not_the_price_now(self):
        self.assertTrue(self.proxy(age=3600.0,
                                   now=ts("2026-12-05 02:00"))["cached"])

    def test_a_weekday_headline_stays_the_real_cross(self):
        base = card()
        base["points"] = base["points"] + [{"t": day("2026-12-07"), "c": 9.7}]
        out = self.proxy(now=TUESDAY, base=base)
        self.assertEqual(out["points"][-1]["c"], 9.7)
        self.assertEqual(out["marketPrice"], 9.6)

    def test_the_route_draws_it_and_keeps_the_stored_chart_plain(self):
        stored = card()
        with mock.patch.object(server, "cached", return_value=stored), \
                mock.patch.object(server, "cross_weekend_proxy",
                                  side_effect=lambda c, code: self.proxy()) as p:
            out = server.chart_data("CNYPHP=X", "3mo", "1d")
        p.assert_called_once()
        self.assertEqual(out["points"][-1]["c"], 10.0)
        self.assertEqual(stored, card())

    def test_other_crosses_are_left_alone(self):
        with mock.patch.object(server, "cached", return_value=card()), \
                mock.patch.object(server, "cross_weekend_proxy") as p:
            server.chart_data("EURPHP=X", "3mo", "1d")
        p.assert_not_called()


class LegTests(unittest.TestCase):
    def test_the_leg_is_read_once_and_an_old_answer_is_refused(self):
        rows = [{"time": ts("2026-12-04 00:00") * 1000, "value": 6.5},
                {"time": SUNDAY * 1000, "value": 6.4}]
        wise._legs.clear()
        self.addCleanup(wise._legs.clear)
        with mock.patch.object(wise, "_read", return_value=rows) as read:
            wise.usd_bars("CNY", now=SUNDAY)
            bars = wise.usd_bars("CNY", now=SUNDAY + 60)
            # One daily read; the fixture lacks Friday's close, so the hourly
            # list is asked for it once too (wise.fill_closes).
            daily = [c for c in read.call_args_list if "hourly" not in c.args[0]]
            self.assertEqual(len(daily), 1)
            self.assertEqual(bars[-1]["c"], 6.4)
            wise._legs.clear()
            self.assertEqual(wise.usd_bars("CNY", now=SUNDAY + 86400), [])


if __name__ == "__main__":
    unittest.main()
