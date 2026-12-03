"""US overnight session: a share's close between two trading days reads
"overnight", not settled (DIS / TSLA still trade as Ondo tokens then)."""
import datetime as dt
import unittest
from zoneinfo import ZoneInfo

import server

NY = ZoneInfo("America/New_York")


def ny(*a):
    return dt.datetime(*a, tzinfo=NY).timestamp()


def card(symbol="DIS"):
    return {"symbol": symbol, "points": [{"t": int(ny(2026, 11, 30, 9, 30)), "c": 100.0}],
            "session": {"pre": [1, 2], "post": [3, 4]}}


class OvernightTests(unittest.TestCase):
    def test_monday_night_is_overnight(self):
        self.assertEqual(server.last_bar_basis(card(), now=ny(2026, 11, 30, 22, 27)), "overnight")
        self.assertEqual(server.last_bar_basis(card(), now=ny(2026, 12, 1, 3, 59)), "overnight")

    def test_sunday_night_is_overnight(self):
        self.assertEqual(server.last_bar_basis(card(), now=ny(2026, 11, 29, 21, 0)), "overnight")

    def test_friday_and_saturday_nights_are_settled(self):
        self.assertEqual(server.last_bar_basis(card(), now=ny(2026, 11, 27, 21, 0)), "close")
        self.assertEqual(server.last_bar_basis(card(), now=ny(2026, 11, 28, 2, 0)), "close")
        self.assertEqual(server.last_bar_basis(card(), now=ny(2026, 11, 29, 2, 0)), "close")

    def test_holiday_eve_is_settled(self):
        # Thanksgiving 2026-11-26: Wednesday night leads to no trading day.
        self.assertEqual(server.last_bar_basis(card(), now=ny(2026, 11, 25, 21, 0)), "close")

    def test_daytime_and_non_shares_stay_close(self):
        self.assertEqual(server.last_bar_basis(card(), now=ny(2026, 11, 30, 12, 0)), "close")
        self.assertEqual(server.last_bar_basis(card("ZB=F"), now=ny(2026, 11, 30, 22, 0)), "close")
        bond = {"symbol": "TVC:PH10Y", "points": [{"t": 1, "c": 6.0}]}
        self.assertEqual(server.last_bar_basis(bond, now=ny(2026, 11, 30, 22, 0)), "close")


if __name__ == "__main__":
    unittest.main()
