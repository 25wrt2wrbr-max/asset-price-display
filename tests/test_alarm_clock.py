"""alarm_clock: routing, pacing and failure handling. No network, no banners."""

from __future__ import annotations

import datetime as dt
import unittest
from unittest import mock

import server
import alarm_clock
import moli_client
import netwatch
import notify
import pse_edge

SATURDAY = dt.datetime(2026, 12, 12, 12, 0, tzinfo=pse_edge._MANILA).timestamp()
SESSION = dt.datetime(2026, 12, 11, 10, 0, tzinfo=pse_edge._MANILA).timestamp()
BATCHES = ("_warm_batch_pse", "_warm_batch_bonds", "_warm_batch_funds",
           "_warm_batch_tokens", "_warm_batch_yahoo")


def landed(pairs):
    return {symbol: server.WARM_LANDED for _key, symbol in pairs}


class AlarmClockTest(unittest.TestCase):
    def setUp(self):
        self.alarms, self.watch = [], []
        self.patch(notify, "load_alarms", side_effect=lambda: list(self.alarms))
        self.patch(server, "union_watchlist", side_effect=lambda: list(self.watch))
        self.chart = self.patch(server, "chart_data", return_value={"points": []})
        self.observe = self.patch(notify, "observe_chart")
        self.patch(notify, "send")
        self.batches = {n: self.patch(server, n, side_effect=landed) for n in BATCHES}
        self.cooling = self.patch(moli_client, "_yahoo_cooling", return_value=False)
        self.patch(netwatch, "_watch_online", new=True)
        self.patch(alarm_clock.time, "sleep")
        self.patch(alarm_clock.faults, "note")
        self.patch(notify, "judged_elsewhere", new=notify.judged_elsewhere)
        self.patch(notify, "swept_elsewhere", new=notify.swept_elsewhere)
        self.patch(alarm_clock, "_thread", new=None)
        self.patch(alarm_clock, "_yahoo_after", new=0.0)
        self.patch(alarm_clock, "_read_at", new={})
        self.patch(server, "_warm_due", new={})

    def patch(self, target, name, **kw):
        patcher = mock.patch.object(target, name, **kw)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def arm(self, *symbols):
        self.alarms = [{"symbol": s, "fired": None} for s in symbols]

    def sent(self, name):
        return [s for call in self.batches[name].call_args_list for _k, s in call.args[0]]

    def routed(self):
        return [c.args[0] for c in self.chart.call_args_list]

    def test_start_does_nothing_when_notifications_are_off(self):
        self.patch(notify, "enabled", return_value=False)
        thread = self.patch(alarm_clock.threading, "Thread")
        server.start_alarm_clock()
        thread.assert_not_called()

    def test_start_is_idempotent(self):
        self.patch(notify, "enabled", return_value=True)
        thread = self.patch(alarm_clock.threading, "Thread")
        server.start_alarm_clock()
        server.start_alarm_clock()
        self.assertEqual(thread.call_count, 1)
        self.assertIs(notify.judged_elsewhere, alarm_clock.owns)

    def test_each_symbol_takes_one_path(self):
        self.arm("AAPL", "USDPHP=X", "BTC-PHP", "SPCXPHP", "EDGE:GLO", "PSE:TEL",
                 "TVC:PH10Y")
        self.alarms.append({"symbol": "MSFT", "fired": {"at": 1}})
        self.watch = ["aapl", "PSE:SM", "ETH-USD"]
        alarm_clock.run_pass(SESSION)
        self.assertEqual(self.sent("_warm_batch_yahoo"), ["AAPL", "ETH-USD"])
        self.assertEqual(self.sent("_warm_batch_pse"), ["PSE:SM"])
        self.assertEqual(self.sent("_warm_batch_bonds"), ["TVC:PH10Y"])
        self.assertCountEqual(self.routed(),
                              ["USDPHP=X", "BTC-PHP", "SPCXPHP", "EDGE:GLO", "PSE:TEL"])
        self.assertEqual(self.observe.call_count, 5)

    def test_offline_skips_the_pass(self):
        self.arm("AAPL", "USDPHP=X")
        self.patch(netwatch, "_watch_online", new=False)
        alarm_clock.run_pass(SESSION)
        self.assertEqual(self.sent("_warm_batch_yahoo") + self.routed(), [])

    def test_cooling_skips_the_yahoo_batch(self):
        self.arm("AAPL", "PSE:SM")
        self.cooling.return_value = True
        alarm_clock.run_pass(SATURDAY)
        self.assertEqual(self.sent("_warm_batch_yahoo"), [])
        self.assertEqual(self.sent("_warm_batch_pse"), ["PSE:SM"])

    def test_shut_markets_and_funds_are_read_hourly(self):
        self.arm("AAPL", "PSE:SM", "FUND:X", "BTC-USD")
        self.patch(alarm_clock.phfunds, "is_fund_symbol",
                   side_effect=lambda s: s.startswith("FUND:"))
        for offset in (0, 60, server.ROW_CLOSED_STALE_AFTER):
            alarm_clock.run_pass(SATURDAY + offset)
        self.assertEqual(self.sent("_warm_batch_pse"), ["PSE:SM"] * 2)
        self.assertEqual(self.sent("_warm_batch_funds"), ["FUND:X"] * 2)
        self.assertEqual(self.sent("_warm_batch_yahoo").count("AAPL"), 2)
        self.assertEqual(self.sent("_warm_batch_yahoo").count("BTC-USD"), 3)

    def test_failures_do_not_block_the_others(self):
        self.arm("AAPL", "PSE:SM", "USDPHP=X", "BTC-PHP")
        self.batches["_warm_batch_pse"].side_effect = RuntimeError("boom")
        def chart(symbol, *_):
            if symbol == "USDPHP=X":
                raise RuntimeError("boom")
            return {"points": []}

        self.chart.side_effect = chart
        alarm_clock.run_pass(SATURDAY)
        self.assertEqual(self.sent("_warm_batch_yahoo"), ["AAPL"])
        self.assertEqual(self.observe.call_args.args[0], "BTC-PHP")

    def test_a_saved_copy_is_not_judged(self):
        self.arm("USDPHP=X")
        self.chart.return_value = {"points": [], "cached": True}
        alarm_clock.run_pass(SATURDAY)
        self.observe.assert_not_called()

    def test_watched_only_symbols_are_read_less_often(self):
        self.arm("AAPL")
        self.watch = ["ETH-USD"]
        for offset in (0, 60, alarm_clock.WATCH_EVERY):
            alarm_clock.run_pass(SATURDAY + offset)
        self.assertEqual(self.sent("_warm_batch_yahoo").count("ETH-USD"), 2)

    def test_delayed_pse_bars_are_not_judged(self):
        self.arm("PSE:TEL")
        self.chart.return_value = {"points": [], "delayMinutes": 15}
        alarm_clock.run_pass(SESSION)
        self.observe.assert_not_called()

    def test_a_delayed_index_is_still_judged(self):
        self.arm("PSE:PSEI")
        self.chart.return_value = {"points": [], "delayMinutes": 15, "type": "index"}
        alarm_clock.run_pass(SESSION)
        self.observe.assert_called_once()

    def test_the_sweep_leaves_armed_symbols_to_the_clock(self):
        self.arm("BTC-USD")
        self.patch(alarm_clock, "_thread", new=mock.Mock())
        self.patch(notify, "swept_elsewhere", new=alarm_clock.sweeps_skip)
        check = self.patch(notify, "check_alarms")
        notify.observe_recent({"rows": [{"chartSymbol": "BTC-USD", "price": 1.0}]})
        check.assert_not_called()

    def test_owned_symbols_are_left_to_the_clock(self):
        self.arm("USDPHP=X", "AAPL")
        self.assertFalse(alarm_clock.owns("USDPHP=X"))  # not running
        self.patch(alarm_clock, "_thread", new=mock.Mock())
        self.assertTrue(alarm_clock.owns("usdphp=x"))
        self.assertFalse(alarm_clock.owns("AAPL"))
        self.patch(notify, "judged_elsewhere", new=alarm_clock.owns)
        check = self.patch(notify, "check_alarms")
        self.patch(server.diskcache, "store")
        server._store_chart("k", {"symbol": "USDPHP=X", "points": []})
        self.observe.assert_not_called()
        notify.observe_recent({"rows": [{"chartSymbol": "USDPHP=X", "price": 58.0}]})
        check.assert_not_called()


if __name__ == "__main__":
    unittest.main()
