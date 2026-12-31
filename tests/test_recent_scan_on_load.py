import threading, time, unittest
from unittest import mock
import server as S
import sweeps


class RecentScanOnLoad(unittest.TestCase):
    def setUp(self):
        S._recent_wake.clear()
        with S._recent_lock:
            self._saved = dict(S._recent_state)

    def tearDown(self):
        with S._recent_lock:
            S._recent_state.update(self._saved)
        S._recent_wake.clear()

    def test_asks_when_idle_and_old(self):
        with S._recent_lock:
            S._recent_state.update(running=False, last_attempt=0)
        self.assertTrue(S.request_recent_scan(1000.0))
        self.assertTrue(S._recent_wake.is_set())

    def test_refuses_while_running_or_recent(self):
        with S._recent_lock:
            S._recent_state.update(running=True, last_attempt=0)
        self.assertFalse(S.request_recent_scan(1000.0))
        with S._recent_lock:
            S._recent_state.update(running=False, last_attempt=990.0)
        self.assertFalse(S.request_recent_scan(1000.0))
        self.assertFalse(S._recent_wake.is_set())

    def test_asked_scan_reads_as_pending_at_once(self):
        with S._recent_lock:
            S._recent_state.update(running=False, queued=False, last_attempt=0,
                                   payload={"rows": []}, next_at=5000.0)
        before = S.recent_state()
        self.assertFalse(before["pending"])
        self.assertEqual(before["nextScanAt"], 5000)
        S.request_recent_scan(1000.0)
        after = S.recent_state()
        self.assertTrue(after["pending"])
        self.assertIsNone(after["nextScanAt"])

    def _one_pass(self, ph_state):
        """Run the loop once; answer (pause, state after)."""
        class Stop(Exception):
            pass
        seen = []

        def stop(seconds, _epoch):
            seen.append(seconds)
            raise Stop

        with mock.patch.object(S, "bullish_state", lambda: ph_state), \
                mock.patch.object(sweeps.recent, "scan", lambda **_k: {"rows": []}), \
                mock.patch.object(sweeps.recent, "summarize", lambda _p: ""), \
                mock.patch.object(sweeps.recent, "record_health_history", lambda _h: {}), \
                mock.patch.object(sweeps.ondolist, "shelf", lambda: None), \
                mock.patch.object(sweeps.diskcache, "store", lambda *_a: None), \
                mock.patch.object(S, "note_refetch_done", lambda *_a, **_k: None), \
                mock.patch("notify.observe_recent", lambda *_a: None), \
                mock.patch.object(sweeps, "_recent_sleep", stop):
            with S._recent_lock:
                S._recent_state["queued"] = True
            began = time.time()
            with self.assertRaises(Stop):
                sweeps.recent_loop()
        state = S.recent_state()
        self.assertAlmostEqual(state["nextScanAt"], began + seen[0], delta=5)
        self.assertFalse(state["pending"])
        return seen[0], state

    def test_finished_scan_says_when_the_next_one_is(self):
        pause, state = self._one_pass({"pending": True, "rows": [{}]})
        self.assertEqual(pause, S.RECENT_TTL)
        self.assertFalse(state["phWaiting"])

    def test_saved_philippine_copy_is_not_final(self):
        with mock.patch.object(sweeps, "RECENT_PH_COPY_WAIT", 0):
            pause, state = self._one_pass({"pending": True, "cached": True, "rows": [{}]})
        self.assertEqual(pause, 60)
        self.assertTrue(state["phWaiting"])

    def test_a_sweep_about_to_land_is_waited_for(self):
        reads = []

        class Landing(dict):
            """Pending for two reads of `pending`, then finished."""
            def get(self, key, default=None):
                if key == "pending":
                    reads.append(1)
                    return len(reads) < 3
                if key == "cached":
                    return len(reads) < 3
                return dict.get(self, key, default)

        pause, state = self._one_pass(Landing(rows=[{}]))
        self.assertEqual(pause, S.RECENT_TTL)
        self.assertFalse(state["phWaiting"])

    def test_sleep_ends_on_wake(self):
        threading.Timer(0.2, S._recent_wake.set).start()
        t = time.monotonic()
        sweeps._recent_sleep(30, S._refresh_epoch)
        self.assertLess(time.monotonic() - t, 5)


if __name__ == "__main__":
    unittest.main()
