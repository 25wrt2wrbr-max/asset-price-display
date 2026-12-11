import json, unittest
from unittest import mock
import server as S
import us_bars


def _body(sym):
    return json.dumps({"chart": {"result": [{"meta": {"symbol": sym}, "timestamp": [], "indicators": {"quote": [{}]}}]}})


class FailedRunIsRetriedSmall(unittest.TestCase):
    def test_big_run_fails_small_runs_answer(self):
        us_bars.reset()
        sizes = []

        def fake(urls, *a, **k):
            sizes.append(len(urls))
            if len(urls) > 20:
                raise S.UpstreamError("timed out")
            return {u: (404, "{}") for u in urls}    # a verdict, not an outage

        tickers = ["T%d" % i for i in range(60)]
        with mock.patch.object(S, "moli_batch_get", fake), \
                mock.patch.object(S, "RECENT_BATCH", 60), \
                mock.patch("nasdaq_bars.fetch", return_value={}) as nas:
            S.fetch_us_bars(tickers)
        self.assertEqual(sizes[:3], [60, 60, 60])     # the three tries
        self.assertEqual(sizes[3:], [20, 20, 20])     # then small runs
        nas.assert_not_called()                       # nothing left for Nasdaq


if __name__ == "__main__":
    unittest.main()
