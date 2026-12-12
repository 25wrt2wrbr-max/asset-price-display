"""Regression tests for the 2026-12-11 fixes: FX legs, coin window, Treasury
stale rows, quiet failures and control characters in /api/chart."""
import http.client
import re
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import server
import chart_route
import faults
import http_handler
import onset as onset_module
import recent
import wise

ROOT = Path(__file__).resolve().parent.parent
DAY = 86400


class FxLegsMustBeFresh(unittest.TestCase):
    """A cross is never built from an old leg (invariant 6)."""

    def setUp(self):
        self.now = int(time.time()) // DAY * DAY
        self.fresh = [{"t": self.now - (40 - i) * DAY, "c": 56.0 + i * 0.01}
                      for i in range(41)]

    def legs(self, aed_extra, aed_points=None):
        def fake(sym, span, interval):
            if sym == "PHP=X":
                return {"symbol": sym, "points": self.fresh, "source": "Yahoo"}
            out = {"symbol": sym, "source": "Yahoo",
                   "points": aed_points or [{"t": p["t"], "c": 3.6725} for p in self.fresh]}
            out.update(aed_extra)
            return out
        return fake

    def cross(self, fake):
        with mock.patch.object(server, "chart_data", fake):
            return server.fx_cross_chart("AEDPHP=X", "3mo", "1d",
                                         {"symbol": "AEDPHP=X"})

    def test_cached_leg_is_refused(self):
        with self.assertRaises(LookupError):
            self.cross(self.legs({"cached": True, "fetchedAt": self.now - 30 * DAY}))

    def test_stale_leg_is_refused(self):
        with self.assertRaises(LookupError):
            self.cross(self.legs({"staleDays": 12}))

    def test_newest_bar_only_when_both_legs_end_on_one_day(self):
        # The dirham leg ends a day before the peso leg: the peso's newest
        # close must not be divided by the dirham's older one.
        short = [{"t": p["t"], "c": 3.6725} for p in self.fresh[:-1]]
        out = self.cross(self.legs({}, short))
        self.assertEqual(len(out["points"]), len(short))
        self.assertEqual(out["points"][-1]["t"], short[-1]["t"])

    def test_fresh_legs_still_compose(self):
        out = self.cross(self.legs({}))
        self.assertEqual(len(out["points"]), len(self.fresh))
        self.assertAlmostEqual(out["points"][-1]["c"], self.fresh[-1]["c"] / 3.6725, places=4)


class CryptoChartUsesCalendarMonths(unittest.TestCase):
    """A coin chart's since-when walk reads the window the badge reads."""

    def test_coin_payload_decorated_with_months(self):
        now = int(time.time()) // DAY * DAY
        n = 93
        pts = [{"t": now - (n - 1 - i) * DAY, "c": 100 * (1.01 ** i), "v": 1.0}
               for i in range(n)]
        coin = {"symbol": "BTC-USD", "name": "Bitcoin", "currency": "USD",
                "type": "CRYPTOCURRENCY", "source": "Binance", "points": pts,
                "volumes": [1.0] * n, "historyTail": [], "liveLastBar": True,
                "trend": None}
        seen = []
        real = onset_module.decorate

        def spy(call, stamps, closes, volumes, **kw):
            seen.append(kw)
            return real(call, stamps, closes, volumes, **kw)

        with mock.patch.object(server, "cached", lambda key, produce, **_kw: dict(coin)), \
             mock.patch.object(onset_module, "decorate", spy):
            try:
                chart_route.chart_data("BTC-USD", "3mo", "1d")
            except Exception:
                pass  # later decoration may need the network; the window call is the test
        self.assertTrue(seen, "decorate was not reached")
        self.assertEqual(seen[0].get("months"), 3)


class TreasuryStaleRows(unittest.TestCase):
    def test_stopped_contract_is_not_a_row(self):
        end = int(time.time()) // DAY * DAY - 20 * DAY
        stamps = [end - (250 - i) * DAY for i in range(251)]
        closes = [100 * (1.003 ** i) for i in range(251)]

        def fetch(symbols):
            return {s: (stamps, closes, [1.0] * len(closes), {}) for s in symbols}

        rows, stats = recent.rate_rows(fetch)
        self.assertEqual(rows, [])
        self.assertEqual(len(stats["stale"]), len(stats.get("missing", [])) + 7)

    def test_treasury_rows_refiltered_from_disk(self):
        self.assertIn("US Treasury", recent.STALE_MARKETS)


class NoBarePass(unittest.TestCase):
    def test_page_stamp_reports_a_missing_folder(self):
        with mock.patch.object(faults, "note") as note:
            http_handler.Handler._page_stamp(Path("/nonexistent-apd-root"))
        self.assertTrue(any(c.args[0] == "http_handler.page_stamp"
                            for c in note.call_args_list))

    def test_fx_cross_failure_is_noted(self):
        with mock.patch.object(server, "cached", lambda url, produce, **_kw: produce()), \
             mock.patch.object(server, "yahoo_chart", side_effect=LookupError("none")), \
             mock.patch.object(server, "fx_cross_chart", side_effect=LookupError("legs")), \
             mock.patch.object(wise, "chart", return_value=None), \
             mock.patch.object(server, "tv_fx_prefetch"), \
             mock.patch.object(server, "tv_fx_chart", side_effect=LookupError("none")), \
             mock.patch.object(faults, "note") as note:
            try:
                chart_route.chart_data("AEDPHP=X", "3mo", "1d")
            except Exception:
                pass
        self.assertTrue(any(c.args[0] == "chart_route.fx_cross"
                            for c in note.call_args_list))

    def test_no_bare_pass_after_except(self):
        allowed = {"except ValueError:", "except KeyboardInterrupt:"}
        for name in ("chart_route.py", "http_handler.py"):
            lines = (ROOT / name).read_text().splitlines()
            for i, line in enumerate(lines):
                if line.strip() != "pass":
                    continue
                j = i - 1
                while j >= 0 and lines[j].strip().startswith("#"):
                    j -= 1
                head = re.sub(r"\s*#.*$", "", lines[j].strip())
                if head.startswith("except"):
                    self.assertIn(head, allowed, f"{name}:{i + 1} swallows a failure")


class ChartRejectsControlCharacters(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), http_handler.Handler)
        cls.srv.daemon_threads = True
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def test_nul_in_symbol_is_400(self):
        for raw in ("AB%00C", "AB%1FC", "AB%7FC"):
            with mock.patch.object(server, "chart_data",
                                   side_effect=AssertionError("upstream asked")):
                c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=5)
                c.request("GET", "/api/chart?symbol=" + raw)
                r = c.getresponse()
                body = r.read().decode()
                c.close()
            self.assertEqual(r.status, 400, raw)
            self.assertIn("Invalid symbol", body)


if __name__ == "__main__":
    unittest.main()
