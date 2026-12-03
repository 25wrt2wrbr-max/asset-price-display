"""A cross's TradingView read runs beside Yahoo's, and is read once."""

import json
import threading
import unittest
from unittest import mock

import server  # noqa: F401 - first, fx_charts imports it back
import fx_charts
import moli_client
import pse

ROWS = [[1, 9.6, 9.6, 9.6, 9.6]]


class SharedReadTest(unittest.TestCase):
    def setUp(self):
        fx_charts._tv_fx_cache.clear()
        self.addCleanup(fx_charts._tv_fx_cache.clear)

    def test_the_chart_joins_the_read_already_running(self):
        gate, started, calls = threading.Event(), threading.Event(), []

        def race(*args):
            calls.append(args)
            started.set()
            gate.wait(5)
            return ROWS

        with mock.patch.object(fx_charts, "_tv_fx_race", side_effect=race):
            fx_charts.tv_fx_prefetch("CNYPHP=X", "3mo", "1d")
            self.assertTrue(started.wait(2))
            threading.Timer(0.05, gate.set).start()
            key = fx_charts._tv_fx_request("CNYPHP", "3mo", "1d")
            self.assertEqual(fx_charts._tv_fx_rows(*key), ROWS)
        self.assertEqual(len(calls), 1)

    def test_two_reads_start_together(self):
        both = threading.Barrier(2)

        def answer(symbols, **kw):
            both.wait(2)
            return {symbols[0]: ROWS}

        with mock.patch.object(pse, "history_many", side_effect=answer), \
                mock.patch.object(fx_charts, "TV_FX_HEDGE", 5):
            self.assertEqual(
                fx_charts._tv_fx_race("FX_IDC:CNYPHP", 80, "1D"), ROWS)

    def test_the_socket_run_gets_the_reserved_lane(self):
        seen = []

        def run(_page, script):
            seen.append((getattr(moli_client.reserved, "on", False),
                         str(fx_charts.TV_FX_SOCKET_MS) in script))
            return json.dumps({"kind": "ok", "bars": {"FX_IDC:CNYPHP": ROWS}})

        with mock.patch.object(pse, "_run_batch", side_effect=run), \
                mock.patch.object(fx_charts, "TV_FX_AT_ONCE", 1):
            self.assertEqual(
                fx_charts._tv_fx_race("FX_IDC:CNYPHP", 80, "1D"), ROWS)
        self.assertEqual(seen[0], (True, True))


if __name__ == "__main__":
    unittest.main()
