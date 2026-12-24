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

    def test_level_follows_the_flip_down_after_a_dump(self):
        c = [100.0, 102.3771, 101.4595, 102.7088, 103.3723, 103.8563, 106.325, 105.096, 105.5696, 106.1197, 104.8641, 105.5992, 105.5331, 103.4782, 101.9442, 101.9617, 101.9134, 104.4831, 102.4373, 102.5012, 104.2529, 104.173, 104.8366, 104.3998, 104.1205, 105.1394, 107.2715, 108.7123, 107.713, 108.4466, 106.9268, 104.2569, 104.4715, 105.1655, 103.97, 103.7894, 104.9838, 107.2504, 106.8279, 106.8746, 107.8738, 107.797, 108.2165, 109.762, 111.0804, 114.0561, 114.851, 117.1422, 120.4921, 120.7161, 121.0737, 121.3643, 121.4936, 123.6772, 124.44, 123.0715, 123.3773, 124.0829, 123.5697, 121.6019, 123.0002, 125.1245, 124.722, 121.3383, 122.0421, 124.9313, 125.4533, 126.3541, 125.8578, 127.7156]
        a = self.arm(c)[0]
        old = a["target"]
        dumped = c + [c[-1] * 0.95]
        lvl = flip.stop_level(dumped, "bullish")
        self.assertLess(lvl, old)
        self.assertEqual([], notify.check_close_alarms("AAA", payload(dumped)))
        self.assertAlmostEqual(notify.load_alarms()[0]["target"], lvl, places=9)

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
