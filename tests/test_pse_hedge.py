"""A stuck socket must not hold a PSE chart (2026-12-03)."""

import threading
import time
import unittest
from unittest import mock

import server  # noqa: F401 - registers the browser runners
import pse
import pse_bars


class HedgeTest(unittest.TestCase):
    def read(self, answer):
        with mock.patch.object(pse, "_history", side_effect=answer) as one, \
                mock.patch.object(pse_bars, "CHART_HEDGE", 0.05):
            return pse_bars._history_hedged("PSE:DD", "1D", 400), one

    def test_a_stuck_read_is_overtaken(self):
        gate, calls = threading.Event(), []

        def answer(*_args):
            calls.append(1)
            if len(calls) == 1:
                gate.wait(5)
            return {"bars": [1]}

        start = time.monotonic()
        out, _ = self.read(answer)
        gate.set()
        self.assertEqual(out, {"bars": [1]})
        self.assertLess(time.monotonic() - start, 2)

    def test_every_read_failing_raises(self):
        with self.assertRaises(pse.PseError):
            self.read(pse.PseError("socket error"))

    def test_unknown_symbol_is_not_retried(self):
        with mock.patch.object(pse, "_history",
                               side_effect=pse.PseNotFound("no")) as one:
            with self.assertRaises(pse.PseNotFound):
                pse_bars._history_hedged("PSE:ZZZ", "1D", 400)
        self.assertEqual(one.call_count, 1)


if __name__ == "__main__":
    unittest.main()
