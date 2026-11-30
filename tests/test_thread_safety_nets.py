"""Safety nets for background work: the memo's single-flight always closes,
and the row warmer outlives an unexpected error."""
import threading
import time
import unittest
from unittest import mock

import server  # noqa: F401  (loads first)
import memo
import warm


class FlightAlwaysClosesTest(unittest.TestCase):
    def setUp(self):
        server._cache.pop("t:flight", None)
        server._flights.pop("t:flight", None)

    def test_raising_usable_check_releases_the_key(self):
        def bad_usable(_value):
            raise RuntimeError("usable broke")

        with mock.patch.object(server.diskcache, "store"):
            with self.assertRaises(RuntimeError):
                memo.cached("t:flight", lambda: {"x": 1}, 60, usable=bad_usable)
        self.assertNotIn("t:flight", server._flights)
        # The next caller produces again instead of waiting forever.
        done = []
        t = threading.Thread(target=lambda: done.append(
            memo.cached("t:flight", lambda: {"x": 2}, 60)))
        with mock.patch.object(server.diskcache, "store"):
            t.start()
            t.join(5)
        self.assertEqual(done, [{"x": 2}])

    def test_raising_fallback_releases_the_key(self):
        def producer():
            raise server.UpstreamError("down")

        with mock.patch.object(server, "is_transient", return_value=True), \
                mock.patch.object(server, "_stamp_copy",
                                  side_effect=OSError("disk unreadable")):
            with self.assertRaises(OSError):
                memo.cached("t:flight", producer, 60)
        self.assertNotIn("t:flight", server._flights)


class RefreshWaiterTest(unittest.TestCase):
    def test_a_waiter_with_no_copy_is_not_handed_none(self):
        key = "t:refresh-waiter"
        server._cache.pop(key, None)
        server._flights.pop(key, None)
        gate = threading.Event()
        stamps = [
            {"symbol": "X", "points": [{"t": 1, "c": 1.0}]},
            None,
        ]

        def produce():
            gate.wait(2)
            raise server.UpstreamError("down")

        def stamp_copy(*_args, **_kwargs):
            return stamps.pop(0) if stamps else None

        holder = []

        def wait():
            try:
                holder.append(memo.cached(key, produce, 60))
            except server.UpstreamError as exc:
                holder.append(exc)

        with mock.patch.object(server, "_stamp_copy", side_effect=stamp_copy):
            leader = memo.cached(key, produce, 60)
            self.assertEqual(leader["symbol"], "X")
            waiter = threading.Thread(target=wait)
            waiter.start()
            for _ in range(50):
                if key in server._flights and server._flights[key].done.is_set() is False:
                    if waiter.is_alive():
                        break
                time.sleep(0.01)
            gate.set()
            waiter.join(3)
        self.assertTrue(holder)
        self.assertIsInstance(holder[0], server.UpstreamError)
        self.assertNotIn(key, server._flights)


class WarmerRestartsTest(unittest.TestCase):
    def test_error_is_noted_and_loop_continues(self):
        calls = []

        def fake_pass():
            calls.append(1)
            if len(calls) == 1:
                raise ValueError("odd upstream json")
            raise KeyboardInterrupt  # stop the test loop on the second pass

        with mock.patch.object(warm, "_warm_rows_forever", side_effect=fake_pass), \
                mock.patch.object(warm.faults, "note") as note, \
                mock.patch.object(warm.time, "sleep"):
            with self.assertRaises(KeyboardInterrupt):
                warm.warm_rows_loop()
        self.assertEqual(len(calls), 2)
        note.assert_called_once()


if __name__ == "__main__":
    unittest.main()
