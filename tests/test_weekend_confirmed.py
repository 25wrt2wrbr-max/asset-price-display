"""An old Coins.ph copy never stands in as today's weekend price."""
import time
import unittest
from unittest import mock

import server  # noqa: F401
import coinsph
import fx_charts


class WeekendConfirmed(unittest.TestCase):
    def run_fill(self, age):
        today = coinsph.manila_day(time.time())
        card = {"points": [{"t": today - 86400, "c": 60.0}]}
        filled = card["points"] + [{"t": today, "c": 61.0}]
        with mock.patch.object(coinsph, "fill",
                               return_value=(filled, [today], age)):
            return fx_charts.weekend_proxy(card)

    def test_no_reading_on_a_weekend_is_stamped(self):
        card = {"points": [{"t": 1, "c": 60.0}]}
        down = coinsph.CoinsError("down")
        for weekend in (True, False):
            with mock.patch.object(coinsph, "fill", side_effect=down), \
                    mock.patch.object(coinsph, "is_weekend",
                                      return_value=weekend):
                out = fx_charts.weekend_proxy(card)
            self.assertEqual(bool(out.get("cached")), weekend)

    def test_fresh_reading_is_drawn(self):
        self.assertNotIn("cached", self.run_fill(0))

    def test_old_reading_is_stamped(self):
        out = self.run_fill(3600)
        self.assertTrue(out["cached"])
        self.assertIn("fetchedAt", out)
