"""The server's half of the trailing close stop (twin of static/alarms.js)."""
import unittest
from unittest import mock

import notify


def payload(closes):
    return {"lastBarBasis": "close", "points": [{"t": i + 1, "c": c} for i, c in enumerate(closes)]}


def alarm(**over):
    return {"id": "a", "symbol": "AAA", "target": 90.0, "onClose": True, "side": "below",
            "afterT": 1, "trail": 0.1, "high": 100.0, **over}


class AlarmTests(unittest.TestCase):
    def setUp(self):
        for target, value in (("_alarms", []), ("send", mock.Mock(return_value=True))):
            p = mock.patch.object(notify, target, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(notify.diskcache, "store_plain")
        p.start()
        self.addCleanup(p.stop)

    def test_level_follows_the_high_and_fires_below_it(self):
        notify.save_alarms([alarm()])
        self.assertEqual([], notify.check_close_alarms("AAA", payload([100, 120, 110])))
        now = notify.load_alarms()[0]
        self.assertEqual(120, now["high"])
        self.assertAlmostEqual(108, now["target"])
        hit = notify.check_close_alarms("AAA", payload([100, 120, 110, 107]))
        self.assertEqual(107, hit[0]["fired"]["price"])

    def test_a_stale_tab_cannot_lower_the_level_or_clear_a_firing(self):
        notify.save_alarms([alarm()])
        notify.check_close_alarms("AAA", payload([100, 120]))
        self.assertAlmostEqual(108, notify.save_alarms([alarm()])[0]["target"])
        notify.check_close_alarms("AAA", payload([100, 120, 100]))
        kept = notify.save_alarms([alarm()])[0]
        self.assertTrue(kept["fired"])
        self.assertAlmostEqual(108, kept["target"])
        again = notify.save_alarms([alarm(target=90.0, high=100.0, afterT=3, rearm=True)])[0]
        self.assertIsNone(again["fired"])
        self.assertEqual(90, again["target"])

    def test_a_bad_gap_is_dropped(self):
        self.assertNotIn("trail", notify.save_alarms([alarm(trail=2)])[0])


    def test_history_keeps_repeated_firings_after_rearm_and_delete(self):
        records = {}
        with mock.patch.object(notify.diskcache, "store_plain", side_effect=records.__setitem__), \
             mock.patch.object(notify.diskcache, "load_plain", side_effect=records.get):
            for at in range(1, 15):
                notify.save_alarms([alarm(fired={"at": at, "price": 80})])
                notify.save_alarms([alarm(rearm=True)] if at < 14 else [])
            self.assertEqual([], notify.load_alarms())
            self.assertEqual(list(range(14, 2, -1)), [a["fired"]["at"] for a in notify.alarm_history()])

    def test_counts_new_settled_bars_and_preserves_progress(self):
        item = {"id":"count", "symbol":"AAA", "target":105, "onClose":True,
                "side":"above", "closeCount":2, "afterT":1}
        notify.save_alarms([item])
        self.assertEqual([], notify.check_close_alarms("AAA", payload([100,106,100,105])))
        notify.save_alarms([item])
        self.assertEqual(1, notify.load_alarms()[0]["streak"])
        self.assertEqual(5, notify.check_close_alarms("AAA", payload([100,106,100,105,105]))[0]["fired"]["t"])

    def test_equality_does_not_fire_trailing_stop(self):
        notify.save_alarms([alarm()])
        self.assertEqual([], notify.check_close_alarms("AAA", payload([100,90])))

    def test_retries_and_duplicate_dates(self):
        item = dict(id="pair", symbol="AAA", target=105, onClose=True, side="above",
                    closeCount=2, afterT=1, armedAt=5000, rearm=True)
        notify.save_alarms([item])
        repeated = payload([100, 106, 106])
        repeated["points"][-1]["t"] = 2
        self.assertEqual([], notify.check_close_alarms("AAA", repeated))
        notify.check_close_alarms("AAA", payload([100, 106]))
        self.assertEqual(1, notify.save_alarms([item])[0]["streak"])
        self.assertTrue(notify.check_close_alarms("AAA", payload([100, 106, 106])))
        self.assertTrue(notify.save_alarms([item])[0]["fired"])


if __name__ == "__main__":
    unittest.main()
