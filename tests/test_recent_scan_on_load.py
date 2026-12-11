import threading, time, unittest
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

    def test_sleep_ends_on_wake(self):
        threading.Timer(0.2, S._recent_wake.set).start()
        t = time.monotonic()
        sweeps._recent_sleep(30, S._refresh_epoch)
        self.assertLess(time.monotonic() - t, 5)


if __name__ == "__main__":
    unittest.main()
