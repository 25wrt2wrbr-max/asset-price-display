"""flip.py: the level where the newest price would change the badge."""

import time
import unittest
from unittest import mock

import flip
import pse_live
import server
import trend


def walk(n, step):
    c = [100.0]
    for i in range(n - 1):
        c.append(c[-1] * (1 + step + (0.01 if i % 2 else -0.01)))
    return c


class FlipTest(unittest.TestCase):
    def check_edge(self, closes, side):
        f = flip.flips(closes)
        e = f[side]
        self.assertIsNotNone(e)
        head = closes[:-1]
        inside = e["price"] * (1.0001 if side == "down" else 0.9999)
        self.assertEqual(trend.classify(head + [inside])["label"], f["label"])
        self.assertEqual(trend.classify(head + [e["price"]])["label"], e["to"])
        self.assertNotEqual(e["to"], f["label"])
        return f

    def test_bullish_has_a_level_below_only(self):
        c = walk(63, 0.004)
        f = self.check_edge(c, "down")
        self.assertEqual(f["label"], "bullish")
        self.assertIsNone(f["up"])
        self.assertLess(f["down"]["price"], c[-1])

    def test_bearish_has_a_level_above_only(self):
        c = walk(63, -0.004)
        f = self.check_edge(c, "up")
        self.assertEqual(f["label"], "bearish")
        self.assertIsNone(f["down"])
        self.assertGreater(f["up"]["price"], c[-1])

    def test_neutral_can_have_both(self):
        c = walk(63, 0.0)
        f = flip.flips(c)
        self.assertEqual(f["label"], "neutral")
        for side in ("down", "up"):
            if f[side]:
                self.check_edge(c, side)

    def test_only_the_newest_close_moves(self):
        c = walk(63, 0.004)
        a = flip.flips(c)
        b = flip.flips(c[:-1] + [c[-1] * 1.003])   # a live tick
        if a["label"] == b["label"]:
            self.assertAlmostEqual(a["down"]["price"], b["down"]["price"], delta=c[-1] * 1e-4)

    def test_short_or_bad_series(self):
        self.assertIsNone(flip.flips([1, 2, 3]))
        self.assertIsNone(flip.flips([1, 2, 0, 4]))
        self.assertIsNone(flip.flips(["x", 1, 2, 3]))

    def test_a_level_close_to_a_leaning_price_is_found(self):
        hits = 0
        for i in range(60):
            c = walk(63, 0.0002 * i)
            call = trend.classify(c)
            for want, level in flip.nearby(c, call).items():
                hits += 1
                self.assertEqual(call["label"], "neutral")
                self.assertEqual(trend.classify(c[:-1] + [level["price"]])["label"], want)
        self.assertGreater(hits, 0)
        self.assertEqual(flip.nearby(walk(63, 0.004), {"label": "bullish"}), {})

    def test_a_steady_move_gives_every_other_label_a_price(self):
        for step in (0.0, 0.004, -0.004):
            c = walk(63, step)
            call = trend.classify(c)
            got = flip.gradual(c, call)
            self.assertEqual(set(got), {"bullish", "neutral", "bearish"} - {call["label"]})
            for want, level in got.items():
                self.assertGreater(level["days"], 0)
                self.assertEqual(level["price"] > c[-1], level["side"] == "up")
                path = [c[-1] * (level["price"] / c[-1]) ** (k / level["days"])
                        for k in range(1, level["days"] + 1)]
                self.assertEqual(trend.classify((c + path)[-63:])["label"], want)
        self.assertEqual(set(flip.gradual([5.0] * 63, {"label": "neutral"}).values()), {None})

    def test_levels_name_all_three_labels(self):
        got = flip.levels({"down": {"price": 90.0, "to": "neutral"}, "up": None},
                          {"label": "bullish"}, {"bearish": {"price": 95.0, "side": "down", "closes": 1}})
        self.assertEqual(got["bullish"], {"now": True})
        self.assertEqual(got["neutral"]["price"], 90.0)
        self.assertEqual(got["bearish"]["price"], 90.0)      # never before neutral
        self.assertIsNone(flip.levels(got, {"label": "bullish"})["bearish"])
        self.assertIsNone(flip.levels(None, None))
        self.assertEqual(flip.levels_for_bond(got)["bearish"], {"now": True})

    def test_bond_reading_swaps_targets(self):
        f = {"label": "bearish", "down": None, "up": {"price": 6.1, "to": "neutral"}}
        self.assertEqual(flip.for_bond(f)["label"], "bullish")
        g = {"label": "neutral", "down": {"price": 5.0, "to": "bearish"},
             "up": {"price": 7.0, "to": "bullish"}}
        b = flip.for_bond(g)
        self.assertEqual((b["down"]["to"], b["up"]["to"]), ("bullish", "bearish"))
        self.assertEqual(g["down"]["to"], "bearish")   # input untouched
        self.assertIsNone(flip.for_bond(None))


class ChartRouteFlipTest(unittest.TestCase):
    """The route ships the level, and withdraws it when a live PSE price moves
    the bars after the badge was scored."""

    def payload(self):
        now = int(time.time())
        closes = walk(61, 0.004)
        points = [{"t": now - (61 - i) * 86400, "c": c} for i, c in enumerate(closes)]
        return {"symbol": "PSE:TEL", "currency": "PHP", "source": "TradingView",
                "points": points, "volumes": [1000.0] * len(points),
                "longTermContext": {"status": "insufficient"}}

    def route(self, live):
        with mock.patch.object(server, "cached", return_value=self.payload()), \
                mock.patch.object(pse_live, "apply", side_effect=live):
            return server.chart_data("PSE:TEL", "3mo", "1d")

    def test_level_shipped_when_bars_are_untouched(self):
        out = self.route(lambda o, s: o)
        self.assertEqual(out["trend"]["label"], "bullish")
        self.assertIsNotNone(out["flip"]["down"])

    def test_level_withdrawn_when_live_price_replaces_the_newest_close(self):
        def replace(o, s):
            pts = o["points"]
            return dict(o, points=pts[:-1] + [dict(pts[-1], c=pts[-1]["c"] * 0.97)])
        self.assertIsNone(self.route(replace)["flip"])

    def test_level_withdrawn_when_live_price_adds_a_bar(self):
        def add(o, s):
            pts = o["points"]
            return dict(o, points=pts + [{"t": pts[-1]["t"] + 86400, "c": pts[-1]["c"]}])
        self.assertIsNone(self.route(add)["flip"])


if __name__ == "__main__":
    unittest.main()
