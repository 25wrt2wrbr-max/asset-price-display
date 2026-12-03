"""A hung TradingView socket must not hold a currency chart (2026-12-03)."""
import threading
import time
import unittest
from unittest import mock

import server  # noqa: F401 - first, fx_charts imports it back
import fx_charts
import pse

ROWS = [[1, 9.6, 9.6, 9.6, 9.6]]


class HedgeTest(unittest.TestCase):
    def race(self, answer, budget=5.0):
        with mock.patch.object(pse, "history_many", side_effect=answer) as hm, \
                mock.patch.object(fx_charts, "TV_FX_HEDGE", 0.05), \
                mock.patch.object(fx_charts, "TV_FX_BUDGET", budget):
            return fx_charts._tv_fx_race("FX_IDC:CNYPHP", 80, "1D"), hm

    def test_a_hung_read_is_overtaken(self):
        gate = threading.Event()
        calls = []

        def answer(symbols, **kw):
            calls.append(1)
            if len(calls) == 1:
                gate.wait(5)
                return {}
            return {symbols[0]: ROWS}

        start = time.monotonic()
        rows, _ = self.race(answer)
        gate.set()
        self.assertEqual(rows, ROWS)
        self.assertLess(time.monotonic() - start, 2)

    def test_empty_answers_stop_at_the_try_limit(self):
        rows, hm = self.race(lambda symbols, **kw: {})
        self.assertEqual(rows, [])
        self.assertEqual(hm.call_count, fx_charts.TV_FX_TRIES)

    def test_the_budget_ends_a_wait_on_hung_reads(self):
        gate = threading.Event()
        rows, _ = self.race(lambda symbols, **kw: gate.wait(5) and {}, budget=0.3)
        gate.set()
        self.assertEqual(rows, [])


if __name__ == "__main__":
    unittest.main()
