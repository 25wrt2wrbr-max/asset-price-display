import calendar
import time
import unittest

import tests  # noqa: F401  (puts the project on sys.path)
import fx_charts as F


def T(s):
    return calendar.timegm(time.strptime(s, "%Y-%m-%d %H"))


def D(s):
    return calendar.timegm(time.strptime(s, "%Y-%m-%d"))


class FxDayOpen(unittest.TestCase):
    def test_today_on_a_weekday_is_open(self):
        self.assertTrue(F.fx_day_open(D("2026-12-01"), T("2026-12-01 16")))

    def test_yesterday_is_settled(self):
        self.assertFalse(F.fx_day_open(D("2026-11-30"), T("2026-12-01 16")))

    def test_friday_after_the_close_is_settled(self):
        self.assertFalse(F.fx_day_open(D("2026-12-04"), T("2026-12-04 22")))
        self.assertFalse(F.fx_day_open(D("2026-12-04"), T("2026-12-05 03")))

    def test_monday_bar_opens_sunday_evening(self):
        self.assertTrue(F.fx_day_open(D("2026-12-07"), T("2026-12-06 22")))
        self.assertFalse(F.fx_day_open(D("2026-12-07"), T("2026-12-06 10")))


if __name__ == "__main__":
    unittest.main()
