"""Three-month Ondo backtest report."""

import json
import unittest
from unittest import mock

import adaptive_payoff as payoff
import ondo_three_month_backtest as report

START = 1_700_000_000
DAY = 86400


class OndoThreeMonthBacktestTests(unittest.TestCase):
    def test_report_targets_its_own_file(self):
        self.assertEqual(report.REPORT.name, "ondo-three-month-backtest.json")
        self.assertEqual(report.SPEC, payoff.LABEL_RULES[("ondo", "3mo")])

    def test_summarize_keeps_marks_and_computes_robustness(self):
        rows = [(0.20, "target", START), (-0.08, "label", START),
                (0.30, "mark", START)]
        out = report.summarize(rows)
        self.assertEqual(out["trades"], 3)
        self.assertEqual(out["closed"], 2)
        self.assertAlmostEqual(out["mean_net_pct"], 14.0, places=4)
        self.assertEqual(out["exit_reasons"], {"label": 1, "mark": 1, "target": 1})

    def test_summarize_handles_empty(self):
        self.assertEqual(report.summarize([]), {"trades": 0})

    def test_build_report_uses_frozen_rule(self):
        closes = [100.0 * (1.005 ** i) for i in range(160)]
        stamps = [START + i * DAY for i in range(160)]
        fake = [{"net_r": 0.12, "reason": "target", "signal_index": 64}]
        jobs = [("TEST", "ondo", closes, closes, stamps, payoff.COST["ondo"], False)]
        with mock.patch.object(payoff, "_pse_label_trades",
                               return_value=fake) as call:
            out = report.build_report(jobs=jobs)
        call.assert_called_once_with(
            closes, closes, stamps, payoff.PLANS["3mo"],
            payoff.COST["ondo"], spec=payoff.ONDO_3MO)
        self.assertEqual(out["all_trades"]["trades"], 1)
        self.assertAlmostEqual(out["all_trades"]["mean_net_pct"], 12.0, places=4)
        self.assertNotIn('"-"', json.dumps(out))


if __name__ == "__main__":
    unittest.main()
