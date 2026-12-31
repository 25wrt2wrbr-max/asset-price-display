"""The bullish lists for 1mo, 6mo, 1y, 2y and 5y (`ranges.py`)."""
import json
import time
import unittest
from unittest import mock

import server as S
import deepbars
import diskcache
import onset
import ondopeso
import ranges
import recent
import reversal
import us_bars

DAY = 86400


def days(count, end=None):
    end = int(end or time.time()) // DAY * DAY
    return [end - (count - 1 - i) * DAY for i in range(count)]


class Windows(unittest.TestCase):
    def test_short_history_is_left_out_of_long_lists_only(self):
        stamps = days(200)
        self.assertFalse(onset.too_short(stamps, "3mo"))
        self.assertFalse(onset.too_short(stamps, "6mo"))
        self.assertTrue(onset.too_short(stamps, "1y"))
        self.assertTrue(onset.too_short(days(20), "1mo"))

    def test_us_rows_use_the_window_of_the_range(self):
        stamps = days(900)
        closes = [100 * 1.001 ** i for i in range(900)]
        shelf = {"slugs": ["zzzon", "yyyon"]}
        bars = {"ZZZ": (stamps, closes, [1e6] * 900, {}),
                "YYY": (stamps[-100:], closes[-100:], [1e6] * 100, {})}
        judged = []
        real = onset.onset

        def spy(*args, **kwargs):
            judged.append(kwargs["months"])
            return real(*args, **kwargs)

        with mock.patch.object(onset, "onset", spy):
            rows, stats = recent.us_rows(lambda symbols: bars, shelf, span="1y")
        self.assertEqual(set(judged), {12})
        self.assertEqual(stats["short"], ["YYY"])
        self.assertEqual(sum(stats["verdicts"].values()), 1)
        self.assertFalse([row for row in rows if row.get("lean")])


class Walk(unittest.TestCase):
    def test_the_shortcut_gives_the_same_date_as_the_full_walk(self):
        stamps = days(900)
        price, closes = 100.0, []
        for i in range(900):
            price *= 1 + (0.004 if (i // 150) % 2 else -0.002) + 0.006 * ((i * 7) % 5 - 2) / 2
            closes.append(price)
        with mock.patch.object(reversal, "market_of", return_value="crypto"):
            seen = 0
            for end in range(500, 900, 23):
                for span, months in (("3mo", 3), ("6mo", 6)):
                    judge = reversal.judge_for(stamps[:end], "X-USD", span)
                    plain = reversal.judge_for(stamps[:end], "X-USD", span)
                    for want in ("bullish", "bearish"):
                        fast = onset.onset(stamps[:end], closes[:end], None, want=want,
                                           months=months, judge=judge)
                        slow = onset.onset(stamps[:end], closes[:end], None, want=want,
                                           months=months, judge=lambda *a: plain(*a))
                        self.assertEqual(fast, slow)
                        seen += fast is not None
            self.assertGreater(seen, 5)


class Deep(unittest.TestCase):
    def body(self, symbol, stamps, closes):
        return json.dumps({"chart": {"result": [{
            "meta": {"symbol": symbol, "currency": "USD", "instrumentType": "EQUITY",
                     "exchangeTimezoneName": "UTC"},
            "timestamp": stamps,
            "indicators": {"quote": [{"open": closes, "high": closes, "low": closes,
                                      "close": closes}]}}]}})

    def test_read_once_a_day_and_joined_to_the_fresh_year(self):
        stamps = days(900)
        closes = [float(100 + i) for i in range(900)]
        calls = []

        def batch(urls):
            calls.append(urls)
            return {url: (200, self.body("QQTEST", stamps[:-1], closes[:-1])) for url in urls}

        url = lambda symbol, span, interval: f"{symbol}/{span}"
        self.assertEqual(deepbars.refresh(["QQTEST"], batch, url), 1)
        self.assertEqual(deepbars.refresh(["QQTEST"], batch, url), 0)
        self.assertEqual(len(calls), 1)
        year = (stamps[-250:], closes[-250:], [5.0] * 250)
        got = deepbars.joined("QQTEST", year)
        self.assertEqual(got[0], stamps)
        self.assertEqual(got[1], closes)
        # A split: every old close differs, so nothing is joined.
        self.assertIsNone(deepbars.joined("QQTEST", (year[0], [c / 2 for c in year[1]], year[2])))
        self.assertEqual(len(deepbars.ohlc("QQTEST")), 899)


class Ratio(unittest.TestCase):
    def test_a_scan_reuses_the_saved_ratio_and_a_chart_does_not(self):
        now = time.time()
        today = int(now) // DAY * DAY
        rows = [[today - DAY, 202.0]]
        shares = [{"t": today - DAY, "c": 100.0}]
        with mock.patch.object(ondopeso, "_ratios", {"zzon": [2.0, now]}), \
                mock.patch.object(ondopeso, "_share_history", return_value=shares), \
                mock.patch.object(ondopeso, "_current_share_ratio", return_value=2.01) as live:
            with ondopeso.scan_ttl():
                self.assertEqual(ondopeso._share_ratio("ZZ", "zzon", rows, "1y", now), 2.0)
                live.assert_not_called()
                # A 2-for-1 split: the saved figure no longer fits the prices.
                self.assertEqual(ondopeso._share_ratio(
                    "ZZ", "zzon", [[today - DAY, 404.0]], "1y", now), 2.01)
            live.reset_mock()
            self.assertEqual(ondopeso._share_ratio("ZZ", "zzon", rows, "1y", now), 2.01)
            live.assert_called_once()


class Main(unittest.TestCase):
    def test_the_three_month_scan_reads_the_three_month_peso_chart(self):
        with mock.patch.object(recent.ondolist, "saved", return_value={"slugs": ["zzzon"]}), \
                mock.patch("ondopeso.saved_listing", return_value={}), \
                mock.patch("phpcoins.chart", return_value=None) as chart:
            recent.ondo_yield_rows({"slugs": ["zzzon"]})
        self.assertEqual({call.args[1] for call in chart.call_args_list}, {"3mo"})


class State(unittest.TestCase):
    def test_thin_keeps_the_ends_and_the_extremes(self):
        closes = [float((i * 37) % 1000) for i in range(1300)]
        small = ranges.thin(closes)
        self.assertLessEqual(len(small), ranges.SPARK_POINTS + 2)
        self.assertEqual((small[0], small[-1]), (closes[0], closes[-1]))
        self.assertEqual((max(small), min(small)), (max(closes), min(closes)))
        self.assertEqual(ranges.thin([1.0, 2.0]), [1.0, 2.0])

    def test_one_failed_range_does_not_stop_the_others(self):
        def build(span, bars, shelf):
            if span == "1y":
                raise RuntimeError("no")
            return {"span": span, "rows": [], "checkedAt": 1}

        with mock.patch.object(ranges, "_state", {}), mock.patch.object(ranges, "_errors", {}), \
                mock.patch.object(ranges.Bars, "read_ph"), \
                mock.patch.object(ranges.Bars, "read_bonds"), \
                mock.patch.object(ranges.Bars, "read_long"), \
                mock.patch.object(ranges, "build", build), \
                mock.patch.object(diskcache, "store"), \
                mock.patch.object(ondopeso, "save_ratios"):
            ranges.run_pass({}, None)
            self.assertEqual(ranges.state("5y")["checkedAt"], 1)
            self.assertFalse(ranges.state("5y")["pending"])
            self.assertEqual(ranges.state("1y")["staleError"], "no")


if __name__ == "__main__":
    unittest.main()
