"""Three-month PSE label-following backtest report."""

import json
import unittest
from unittest import mock

import adaptive_payoff as payoff
import pse_three_month_label_backtest as report

START = 1_400_000_000
DAY = 86400


class PseThreeMonthLabelBacktestTests(unittest.TestCase):
    def test_report_targets_its_own_file(self):
        self.assertEqual(report.REPORT.name, "pse-three-month-label-backtest.json")
        self.assertEqual(report.SPEC, payoff.PSE_LABEL[63])

    def test_summarize_keeps_all_trades(self):
        rows = [(0.12, "label", START), (-0.05, "label", START),
                (0.07, "mark", START)]
        out = report.summarize(rows)
        self.assertEqual(out["trades"], 3)
        self.assertAlmostEqual(out["mean_net_pct"], 4.6667, places=3)
        self.assertEqual(out["by_year"]["2014"]["trades"], 3)

    def test_summarize_handles_empty(self):
        self.assertEqual(report.summarize([]), {"trades": 0})

    def test_build_report_uses_frozen_rule(self):
        closes = [100.0 + 0.1 * i for i in range(340)]
        stamps = [START + i * DAY for i in range(340)]
        fake = [{"net_r": 0.06, "reason": "label", "signal_index": 252}]
        jobs = [("PSE:TEST", "pse", closes, closes, stamps, 0.012, False)]
        with mock.patch.object(payoff, "_pse_label_trades",
                               return_value=fake) as call:
            out = report.build_report(jobs=jobs)
        call.assert_called_once_with(
            closes, closes, stamps, payoff.PLANS["3mo"], 0.012, spec=report.SPEC)
        self.assertEqual(out["traded_symbols"], 1)
        self.assertAlmostEqual(out["all_trades"]["mean_net_pct"], 6.0, places=4)
        self.assertNotIn('"-"', json.dumps(out))


if __name__ == "__main__":
    unittest.main()
