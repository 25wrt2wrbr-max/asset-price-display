"""One-month Ondo backtest report."""

import json
import unittest
from unittest import mock

import adaptive_payoff as payoff
import ondo_one_month_backtest as report

START = 1_700_000_000
DAY = 86400


class OndoOneMonthBacktestTests(unittest.TestCase):
    def test_report_targets_its_own_file(self):
        self.assertEqual(report.REPORT.name, "ondo-one-month-backtest.json")
        self.assertEqual(report.SPAN, "1mo")
        self.assertEqual(report.SPEC, payoff.LABEL_RULES[("ondo", "1mo")])

    def test_summarize_keeps_marks_and_computes_robustness(self):
        rows = [(0.20, "label", START), (-0.08, "stop", START),
                (0.30, "mark", START)]
        out = report.summarize(rows)
        self.assertEqual(out["trades"], 3)
        self.assertEqual(out["closed"], 2)
        self.assertAlmostEqual(out["mean_net_pct"], 14.0, places=4)
        self.assertEqual(out["exit_reasons"], {"label": 1, "mark": 1, "stop": 1})
        self.assertEqual(out["by_year"]["2023"]["trades"], 3)

    def test_summarize_handles_empty(self):
        self.assertEqual(report.summarize([]), {"trades": 0})

    def test_build_report_uses_frozen_rule_and_keeps_all_trades(self):
        closes = [100.0 * (1.012 ** i) for i in range(70)]
        stamps = [START + i * DAY for i in range(70)]
        fake = [{"net_r": 0.15, "reason": "label", "signal_index": 30}]
        jobs = [("TEST", "ondo", closes, closes, stamps, payoff.COST["ondo"], False)]
        rates = {stamps[i] - stamps[i] % DAY: 56.0 + 0.01 * i
                 for i in range(len(stamps))}
        with mock.patch.object(payoff, "_pse_label_trades", return_value=fake) as call:
            out = report.build_report(jobs=jobs, rates=rates)
        self.assertEqual(call.call_count, 2)
        call.assert_any_call(
            closes, closes, stamps, payoff.PLANS["1mo"],
            payoff.COST["ondo"], spec=payoff.ONDO_1MO)
        self.assertEqual(out["all_trades"]["trades"], 1)
        self.assertEqual(out["ondophp_trades"]["trades"], 1)
        self.assertEqual(out["combined_trades"]["trades"], 2)
        self.assertAlmostEqual(out["all_trades"]["mean_net_pct"], 15.0, places=4)
        self.assertNotIn('"-"', json.dumps(out))

    def test_carried_rate_fills_weekends_and_holidays(self):
        day0 = START - START % DAY
        rates = {day0: 56.0}
        self.assertEqual(report.carried_rate(rates, day0), 56.0)
        self.assertEqual(report.carried_rate(rates, day0 + 2 * DAY), 56.0)
        self.assertIsNone(report.carried_rate(rates, day0 + 9 * DAY))

    def test_php_jobs_converts_dollars_at_bsp_rate(self):
        closes = [100.0 + i for i in range(60)]
        stamps = [START + i * DAY for i in range(60)]
        rates = {stamps[i] - stamps[i] % DAY: 57.0 for i in range(60)}
        jobs = [("MCD", "ondo", closes, closes, stamps, 0.002, False)]
        out = report.php_jobs(jobs, rates=rates)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0][1], "ondophp")
        self.assertAlmostEqual(out[0][3][0], 5700.0, places=6)
        self.assertEqual(out[0][4], stamps)


if __name__ == "__main__":
    unittest.main()
