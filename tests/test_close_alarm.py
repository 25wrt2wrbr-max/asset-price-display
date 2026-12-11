"""Close-only price alarms on the server: notify.check_close_alarms.

A close alarm rings once, on the first settled daily close at or past its
level after the close that was newest when it was armed. A live price never
rings it, so check_alarms (live crossings, and the recent sweep's row prices)
must leave it alone."""
import unittest
from unittest import mock

import labpath  # noqa: F401
import notify

DAY = 86400


def payload(closes, basis, **extra):
    out = {"symbol": "AAPL", "points": [{"t": DAY * (i + 1), "c": c} for i, c in enumerate(closes)],
           "lastBarBasis": basis}
    out.update(extra)
    return out


class CloseAlarmTest(unittest.TestCase):
    def setUp(self):
        self.store = {}
        patches = [
            mock.patch.object(notify.diskcache, "load_plain", side_effect=lambda k: self.store.get(k)),
            mock.patch.object(notify.diskcache, "store_plain", side_effect=lambda k, v: self.store.__setitem__(k, v)),
            mock.patch.object(notify, "send", return_value=True),
            mock.patch.object(notify, "_alarms", None),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def arm(self, **over):
        a = {"id": "c1", "symbol": "AAPL", "target": 100, "last": 95, "onClose": True,
             "side": "above", "afterT": DAY * 2}
        a.update(over)
        return notify.save_alarms([a])

    def test_fields_survive_cleaning(self):
        saved = self.arm()[0]
        self.assertTrue(saved["onClose"])
        self.assertEqual((saved["side"], saved["afterT"]), ("above", DAY * 2))
        plain = notify._clean_alarms([{"id": "p", "symbol": "X", "target": 1}])[0]
        self.assertNotIn("onClose", plain)

    def test_live_price_never_rings_it(self):
        self.arm()
        self.assertEqual(notify.check_alarms("AAPL", 90.0), [])
        self.assertEqual(notify.check_alarms("AAPL", 110.0), [])
        self.assertIsNone(notify.load_alarms()[0]["fired"])
        self.assertEqual(notify.load_alarms()[0]["last"], 110.0)

    def test_rings_on_settled_close_only(self):
        self.arm()
        self.assertEqual(notify.check_close_alarms("AAPL", payload([90, 94, 104], "live")), [])
        self.assertEqual(notify.check_close_alarms("AAPL", payload([90, 94, 104], "after")), [])
        self.assertEqual(notify.check_close_alarms("AAPL", payload([90, 94, 104], "close", cached=True)), [])
        fired = notify.check_close_alarms("AAPL", payload([90, 94, 104], "close"))
        self.assertEqual(len(fired), 1)
        self.assertEqual(fired[0]["fired"]["price"], 104.0)
        notify.send.assert_called_once()
        self.assertEqual(notify.check_close_alarms("AAPL", payload([90, 94, 104, 120], "close")), [])

    def test_missed_close_still_counts_and_below_side(self):
        self.arm(side="below", target=90, afterT=DAY)
        fired = notify.check_close_alarms("AAPL", payload([95, 89, 92, 93], "live"))
        self.assertEqual(fired[0]["fired"]["t"], DAY * 2)
        self.assertEqual(fired[0]["fired"]["dir"], "down")

    def test_old_tab_cannot_wind_the_mark_back(self):
        self.arm()
        notify.check_close_alarms("AAPL", payload([90, 94, 99, 98], "close"))
        self.assertEqual(notify.load_alarms()[0]["afterT"], DAY * 4)
        self.arm()                                   # a tab still holding afterT = day 2
        self.assertEqual(notify.load_alarms()[0]["afterT"], DAY * 4)

    def test_observe_chart_judges_close_alarms(self):
        self.arm()
        notify.observe_chart("AAPL", payload([90, 94, 101], "overnight"))
        self.assertTrue(notify.load_alarms()[0]["fired"]["close"])

    def test_label_gate_holds_a_crossing_alarm(self):
        notify.save_alarms([{"id": "g", "symbol": "AAPL", "target": 100,
                             "last": 90, "needLabel": "bullish", "rearm": True}])
        self.assertEqual(notify.check_alarms("AAPL", 101.0), [])
        self.assertEqual(notify.check_alarms("AAPL", 102.0, label="bearish"), [])
        self.assertEqual(len(notify.check_alarms("AAPL", 103.0, label="bullish")), 1)


if __name__ == "__main__":
    unittest.main()
