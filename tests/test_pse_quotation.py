"""The PSE daily quotation report: foreign net per name, and the board total."""
import datetime as dt
import unittest
from unittest import mock

import pse_quotation


# Positions copied from the 27 Nov 2026 report (baseline, x, text).
NOV27 = [
    (692.96, 261.92, "November 27, 2026"),
    (671.91, 36, "NO. OF ADVANCES:"),
    (671.91, 260, "81"),
    (660.81, 36, "NO. OF DECLINES:"),
    (660.81, 260, "79"),
    (649.70, 36, "NO. OF UNCHANGED:"),
    (649.70, 260, "75"),
    (575.0, 36, "BDO UNIBANK"),
    (575.0, 132, "BDO"),
    (575.0, 361, "120.8"),
    (575.0, 536, "(53,843,357)"),
    (508.39, 36, "METROBANK"),
    (508.39, 132, "MBT"),
    (508.39, 537, "152,087,567"),
    (485.56, 36, "ICT"),
    (485.56, 147, "769.01"),
    (485.56, 243, "313,590"),
    (485.56, 324, "241,153,187.36"),
    (395.66, 36, "NET FOREIGN BUYING/(SELLING):"),
    (395.66, 240, "PHP (4,605,390,546.88)"),
]


class ParseTests(unittest.TestCase):
    def test_foreign_net_and_two_names(self):
        got = pse_quotation.parse_items(NOV27)
        self.assertEqual(got["date"], "2026-11-27")
        self.assertEqual(got["foreignNet"], -4605390546.88)
        self.assertEqual(got["names"]["BDO"], -53843357)
        self.assertEqual(got["names"]["MBT"], 152087567)
        self.assertNotIn("ICT", got["names"])
        self.assertEqual(got["advances"], 81)
        self.assertEqual(got["declines"], 79)
        self.assertEqual(got["unchanged"], 75)
        self.assertEqual(got["blocks"], [{
            "symbol": "ICT", "price": 769.01, "volume": 313590, "value": 241153187.36,
        }])

    def test_report_url_quotes_the_space(self):
        url = pse_quotation.report_url(dt.date(2026, 11, 27))
        self.assertIn("November%2027,%202026-EOD.pdf", url)

    def test_a_miss_keeps_the_stored_copy(self):
        stored = (0, {"ok": True, "date": "2026-11-26", "foreignNet": 1,
                      "names": {}, "source": pse_quotation.SOURCE})
        with mock.patch.object(pse_quotation.diskcache, "load", return_value=stored), \
                mock.patch.object(pse_quotation, "_latest_pdf", side_effect=OSError("down")):
            got = pse_quotation.snapshot(fresh=True)
        self.assertTrue(got["cached"])
        self.assertEqual(got["date"], "2026-11-26")


if __name__ == "__main__":
    unittest.main()
