"""Trailing neutral stop: server twin of static/alarms.js flipTrail."""
import unittest
from unittest import mock

import flip
import notify
import trend

DAY = 86400


def walk(n, step):
    return [100.0 * (1 + step) ** i for i in range(n)]


def payload(closes, basis="close"):
    return {"symbol": "AAA", "lastBarBasis": basis,
            "points": [{"t": DAY * (i + 1), "c": c} for i, c in enumerate(closes)]}


class NeutralStopTest(unittest.TestCase):
    def setUp(self):
        self.store = {}
        for target, value in (
            ("_alarms", None),
            ("send", mock.Mock(return_value=True)),
        ):
            p = mock.patch.object(notify, target, value)
            p.start()
            self.addCleanup(p.stop)
        patches = [
            mock.patch.object(notify.diskcache, "load_plain", side_effect=lambda k: self.store.get(k)),
            mock.patch.object(notify.diskcache, "store_plain", side_effect=lambda k, v: self.store.__setitem__(k, v)),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def arm(self, closes, base="bullish", target=None, **over):
        lvl = flip.stop_level(closes, base)
        self.assertIsNotNone(lvl)
        item = {"id": "n1", "symbol": "AAA", "target": target if target is not None else lvl,
                "onClose": True, "side": "below" if base == "bullish" else "above",
                "afterT": DAY * len(closes), "flipTrail": base, "armedAt": 1000, **over}
        return notify.save_alarms([item])

    def test_stop_level_matches_flip_edge(self):
        for step in (0.004, -0.004):
            c = walk(63, step)
            f = flip.flips(c)
            side = "down" if f["label"] == "bullish" else "up"
            self.assertAlmostEqual(f[side]["price"], flip.stop_level(c, f["label"]), places=9)

    def test_fields_survive_cleaning(self):
        c = walk(63, 0.004)
        a = self.arm(c)[0]
        self.assertTrue(a["onClose"])
        self.assertEqual(a["flipTrail"], "bullish")
        self.assertEqual(a["side"], "below")
        self.assertNotIn("trail", a)

    def test_level_trails_up_and_fires_on_a_close_past_it(self):
        c = walk(63, 0.004)
        self.assertEqual(notify.check_close_alarms("AAA", payload(c)), [])
        a = self.arm(c)[0]
        old = a["target"]
        higher = c + [c[-1] * 1.03]
        self.assertEqual("bullish", trend.classify(higher)["label"])
        self.assertEqual([], notify.check_close_alarms("AAA", payload(higher)))
        now = notify.load_alarms()[0]
        self.assertGreater(now["target"], old)
        self.assertIsNone(now["fired"])
        lower = higher + [now["target"] * 0.97]
        hit = notify.check_close_alarms("AAA", payload(lower))
        self.assertEqual(1, len(hit))
        self.assertTrue(hit[0]["fired"]["close"])
        self.assertEqual("down", hit[0]["fired"]["dir"])
        self.assertIn("neutral stop", notify.send.call_args[0][1])

    def test_a_forming_bar_never_rings_it(self):
        c = walk(63, 0.004)
        self.arm(c)
        lower = c + [c[-1] * 0.8]
        self.assertEqual([], notify.check_close_alarms("AAA", payload(lower, "live")))

    def test_stale_tab_cannot_lower_the_trailed_level(self):
        c = walk(63, 0.004)
        self.arm(c)
        original = notify.load_alarms()[0]
        higher = c + [c[-1] * 1.03]
        notify.check_close_alarms("AAA", payload(higher))
        raised = notify.load_alarms()[0]["target"]
        self.assertGreater(raised, original["target"])
        stale = dict(original, armedAt=1000)
        kept = notify.save_alarms([stale])[0]
        self.assertEqual(raised, kept["target"])

    def test_bearish_side_trails_down(self):
        c = walk(63, -0.004)
        self.assertEqual("bearish", trend.classify(c)["label"])
        a = self.arm(c, base="bearish")[0]
        self.assertEqual("above", a["side"])
        old = a["target"]
        lower = c + [c[-1] * 0.97]
        self.assertEqual("bearish", trend.classify(lower)["label"])
        self.assertEqual([], notify.check_close_alarms("AAA", payload(lower)))
        now = notify.load_alarms()[0]
        self.assertLess(now["target"], old)
        higher = lower + [now["target"] * 1.03]
        self.assertEqual(1, len(notify.check_close_alarms("AAA", payload(higher))))


if __name__ == "__main__":
    unittest.main()
