import unittest
from unittest import mock

import recent
import server


class BondNameTests(unittest.TestCase):
    def test_the_extra_tenors_are_the_same_kind_of_yield(self):
        import tv
        for tenor in ("PH03Y", "PH04Y", "PH07Y", "PH20Y"):
            self.assertEqual(tv.canonical(tenor), "TVC:" + tenor)
            self.assertTrue(tv.is_bond_symbol("TVC:" + tenor))
        self.assertIsNone(tv.canonical("PH5Y"))
        self.assertEqual(len(tv.BONDS), 7)


class BondRowTests(unittest.TestCase):
    """A bond row is a falling yield, and only a falling yield."""

    def _rows(self, label, score=0.5):
        bars = [{"t": 1, "c": 5.0}, {"t": 2, "c": 5.1}]
        with mock.patch.object(recent, "BONDS", (("TVC:PH02Y", "2-year"),)), \
             mock.patch.object(recent, "_cached_bonds", return_value=(bars, 0)), \
             mock.patch.object(recent.onset_module, "current", return_value={
                 "label": label, "score": score, "bars": 2}), \
             mock.patch.object(recent.onset_module, "onset", return_value={
                 "since": 1, "run": 2, "censored": False,
                 "anchored": True, "manner": "turn", "turnMove": 0.0875,
                 "score": score, "significance": -2.5, "window": 2}) as walk:
            rows, stats = recent.bond_rows()
        return rows, stats, walk

    def test_a_falling_yield_is_a_bullish_row(self):
        rows, stats, walk = self._rows("bearish", score=-0.47)
        row = rows[0]
        self.assertEqual(row["direction"], "bullish")
        self.assertEqual(row["note"], "yield falling")
        # The score is the bond-price reading: the yield's own is negated.
        self.assertEqual(row["score"], 0.47)
        self.assertEqual(row["significance"], 2.5)
        self.assertEqual((row["since"], row["run"]), (1, 2))
        # The manner rides along untouched: it describes the yield's own move,
        # signed in the direction the walk was asked for.
        self.assertEqual((row["manner"], row["turnMove"]), ("turn", 0.0875))
        self.assertEqual(walk.call_args.kwargs["want"], "bearish")
        self.assertEqual(stats["missing"], [])
        self.assertEqual((stats["universe"], stats["count"]), (1, 1))

    def test_a_rising_yield_is_not_a_row(self):
        rows, stats, walk = self._rows("bullish", score=0.51)
        self.assertEqual(rows, [])
        self.assertEqual((stats["universe"], stats["count"]), (1, 0))
        # No date to walk to: a row that is not here needs no run.
        walk.assert_not_called()

    def test_a_flat_yield_is_not_a_row(self):
        rows, stats, walk = self._rows("neutral", score=0.1)
        self.assertEqual(rows, [])
        self.assertEqual((stats["universe"], stats["count"]), (1, 0))
        walk.assert_not_called()

    def test_the_note_counts_scanned_and_kept(self):
        payload = {"rows": [{"ticker": "PH02Y"}],
                   "stats": {"Philippine bond": {"universe": 3, "count": 1,
                                                 "missing": []}},
                   "fx": {"phpPerUsd": 63.6}}
        self.assertIn("Philippine bond: 3 scanned, 1 bullish",
                      recent.summarize(payload))
        empty = dict(payload, rows=[],
                     stats={"Philippine bond": {"universe": 3, "count": 0,
                                                "missing": []}})
        self.assertIn("Philippine bond: 3 scanned", recent.summarize(empty))


class SeededBondTests(unittest.TestCase):
    """A stored copy must not put a bearish tenor back on the table."""

    def _seed(self, key, payload):
        state = {"payload": None, "started": 0.0}

        def load(name):
            return (100, payload) if name == key else None

        with mock.patch.object(server, "_recent_state", state), \
             mock.patch.object(server.diskcache, "load", side_effect=load):
            server.seed_recent()
        return state

    def test_pre_adaptive_classifier_cache_is_not_seeded(self):
        old = {"rows": [{"market": "US", "direction": "bullish"}]}
        for key in (server.LEGACY_RECENT_KEY, server.OLDER_RECENT_KEY):
            with self.subTest(key=key):
                state = self._seed(key, old)
                self.assertIsNone(state["payload"])

    def test_current_classifier_cache_is_seeded(self):
        current = {"rows": [{"market": "US", "ticker": "MSFT",
                             "direction": "bullish"}], "stats": {}}
        state = self._seed(server.RECENT_KEY, current)
        self.assertEqual(state["payload"]["rows"][0]["ticker"], "MSFT")
        self.assertTrue(state["payload"]["cached"])


if __name__ == "__main__":
    unittest.main()
