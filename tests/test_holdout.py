"""holdout.py: the long-term check's countdown and verdict."""

import datetime as dt
import json
import pathlib
import tempfile
import unittest

import holdout


class HoldoutTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = pathlib.Path(self.dir.name) / "r.json"

    def tearDown(self):
        self.dir.cleanup()

    def write(self, obj):
        self.path.write_text(json.dumps(obj))

    def test_waiting_counts_days(self):
        s = holdout.status(dt.date(2026, 12, 11), self.path)
        self.assertEqual((s["state"], s["daysLeft"], s["due"]), ("waiting", 19, "2026-12-30"))

    def test_due_on_and_after_the_day(self):
        self.assertEqual(holdout.status(dt.date(2026, 12, 30), self.path)["state"], "due")
        self.write({"holdout": "no new bars yet"})
        s = holdout.status(dt.date(2027, 1, 5), self.path)
        self.assertEqual(s["state"], "due")
        self.assertTrue(s["noNewBars"])

    def test_pass_and_fail(self):
        self.write({"assets": 70, "holdout": {"labelled": 0.071, "changes_per_100": 1.05, "windows": 900}})
        s = holdout.status(dt.date(2027, 1, 5), self.path)
        self.assertEqual(s["state"], "pass")
        self.assertEqual((s["labelled"], s["changesPer100"], s["assets"]), (0.071, 1.05, 70))
        self.write({"holdout": {"labelled": 0.12, "changes_per_100": 0.9}})
        s = holdout.status(dt.date(2027, 1, 5), self.path)
        self.assertEqual(s["state"], "fail")
        self.assertFalse(s["labelledOk"])
        self.assertTrue(s["changesOk"])
        self.write({"holdout": {"labelled": 0.06, "changes_per_100": 1.3}})
        self.assertEqual(holdout.status(dt.date(2027, 1, 5), self.path)["state"], "fail")

    def test_limits_are_even_on_both_sides(self):
        for lab, chg in ((0.04, 0.9), (0.08, 0.9), (0.06, 0.6), (0.06, 1.2)):
            self.write({"holdout": {"labelled": lab, "changes_per_100": chg}})
            self.assertEqual(holdout.status(dt.date(2027, 1, 5), self.path)["state"], "pass", (lab, chg))

    def test_bad_file_reads_as_no_result(self):
        self.path.write_text("{not json")
        self.assertEqual(holdout.status(dt.date(2026, 12, 1), self.path)["state"], "waiting")

    def test_real_files_are_where_the_doc_says(self):
        self.assertTrue((holdout.ROOT / "docs" / "long-term-test.md").exists())
        self.assertIn(holdout.SINCE, (holdout.ROOT / "docs" / "long-term-test.md").read_text())


if __name__ == "__main__":
    unittest.main()
