import unittest
from unittest import mock

import wise

DAY = 86400
D11 = 1796947200  # 2026-12-11 00:00 UTC


def row(t, v):
    return {"time": t * 1000, "value": v}


class FillCloses(unittest.TestCase):
    def test_missing_close_comes_from_hourly(self):
        daily = [row(D11 - 2 * DAY, 64.17), row(D11 - DAY, 64.11),
                 row(D11 + 8 * 3600, 64.03)]
        hourly = [row(D11 - 3600, 64.14), row(D11, 64.25),
                  row(D11 + 3600, 64.19)]
        with mock.patch.object(wise, "_read", return_value=hourly):
            out = wise.fill_closes(daily, "USD", "PHP")
        bars = wise.daily_bars(out)
        days = [b["t"] // DAY for b in bars]
        self.assertIn(D11 // DAY - 1, days)            # Dec 10 is back
        self.assertEqual(bars[-2]["c"], 64.25)
        self.assertEqual(bars[-1]["c"], 64.03)

    def test_no_gap_no_read(self):
        daily = [row(D11 - DAY, 64.11), row(D11, 64.25),
                 row(D11 + 8 * 3600, 64.03)]
        with mock.patch.object(wise, "_read") as read:
            self.assertIs(wise.fill_closes(daily, "USD", "PHP"), daily)
        read.assert_not_called()


if __name__ == "__main__":
    unittest.main()
