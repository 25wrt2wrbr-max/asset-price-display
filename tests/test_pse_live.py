import datetime as dt
import unittest
from unittest import mock

import pse_edge
import pse_live

PAGE = """<tr><th>Last Traded Price</th><td style="a">
%s</td><th>Open</th><td style="a">
%s</td></tr>"""


def stamp(day, hour=10, minute=0):
    return int(dt.datetime(2026, 12, day, hour, minute,
                           tzinfo=pse_edge._MANILA).timestamp())


def chart():
    return {"source": "TradingView", "type": "stock", "volumes": [5.0],
            "points": [{"t": stamp(10, 9, 30), "c": 2.0}]}


class PseLive(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(pse_live.parse(PAGE % ("1,234.50", "1,200.00")), 1234.5)
        self.assertIsNone(pse_live.parse(PAGE % ("", "")))

    def test_adds_today_when_the_late_feed_has_no_bar(self):
        before = chart()
        with mock.patch.object(pse_live, "last_price", return_value=2.5):
            out = pse_live.apply(before, "PSE:TOP", now=stamp(11))
        self.assertEqual([p["c"] for p in out["points"]], [2.0, 2.5])
        self.assertEqual(out["volumes"], [5.0, None])
        self.assertEqual(out["previousClose"], 2.0)
        self.assertTrue(out["session"]["formingBar"])
        self.assertEqual(len(before["points"]), 1)

    def test_moves_todays_bar(self):
        with mock.patch.object(pse_live, "last_price", return_value=2.5):
            out = pse_live.apply(chart(), "PSE:TOP", now=stamp(10))
        self.assertEqual([p["c"] for p in out["points"]], [2.5])

    def test_no_trade_yet_says_late(self):
        with mock.patch.object(pse_live, "last_price", return_value=None):
            out = pse_live.apply(chart(), "PSE:TOP", now=stamp(11))
        self.assertEqual(len(out["points"]), 1)
        self.assertEqual(out["delayMinutes"], 15)

    def test_closed_market_is_left_alone(self):
        before = chart()
        for now in (stamp(11, 8), stamp(11, 16), stamp(12)):
            self.assertIs(pse_live.apply(before, "PSE:TOP", now=now), before)


if __name__ == "__main__":
    unittest.main()
