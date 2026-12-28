"""Six-month Ondo backtest report."""

import json
import unittest
from unittest import mock

import adaptive_payoff as payoff
import ondo_six_month_backtest as report

START = 1_400_000_000
DAY = 86400


class OndoSixMonthBacktestTests(unittest.TestCase):
    def test_report_targets_its_own_file(self):
        self.assertEqual(report.REPORT.name, "ondo-six-month-backtest.json")
        self.assertEqual(report.SPEC, payoff.LABEL_RULES[("ondo", "6mo")])

    def test_summarize_keeps_marks_and_computes_robustness(self):
        rows = [(0.20, "label", START), (-0.08, "label", START),
                (0.30, "mark", START)]
        out = report.summarize(rows)
        self.assertEqual(out["trades"], 3)
        self.assertEqual(out["closed"], 2)
        self.assertAlmostEqual(out["mean_net_pct"], 14.0, places=4)
        self.assertEqual(out["exit_reasons"], {"label": 2, "mark": 1})

    def test_summarize_handles_empty(self):
        self.assertEqual(report.summarize([]), {"trades": 0})

    def test_build_report_uses_frozen_rule_on_both_bases(self):
        closes = [100.0 * (1.003 ** i) for i in range(200)]
        stamps = [START + i * DAY for i in range(200)]
        fake = [{"net_r": 0.10, "reason": "label", "signal_index": 129}]
        jobs = [("TEST", "ondo", closes, closes, stamps, 0.002, False)]
        rates = {stamps[i] - stamps[i] % DAY: 57.0 for i in range(200)}
        with mock.patch.object(payoff, "_pse_label_trades",
                               return_value=fake) as call:
            out = report.build_report(jobs=jobs, rates=rates)
        self.assertEqual(call.call_count, 2)
        call.assert_any_call(
            closes, closes, stamps, payoff.PLANS["6mo"], 0.002,
            spec=payoff.ONDO_6MO)
        self.assertEqual(out["all_trades"]["trades"], 1)
        self.assertEqual(out["ondophp_trades"]["trades"], 1)
        self.assertEqual(out["combined_trades"]["trades"], 2)
        self.assertNotIn('"-"', json.dumps(out))


if __name__ == "__main__":
    unittest.main()
