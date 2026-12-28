"""Three-month crypto backtest report."""

import json
import unittest
from unittest import mock

import adaptive_payoff as payoff
import crypto_three_month_backtest as report

START = 1_400_000_000
DAY = 86400


class CryptoThreeMonthBacktestTests(unittest.TestCase):
    def test_report_targets_its_own_file(self):
        self.assertEqual(report.REPORT.name, "crypto-three-month-backtest.json")
        self.assertEqual(report.SPEC, payoff.LABEL_RULES[("crypto", "3mo")])

    def test_summarize_keeps_all_trades(self):
        rows = [(0.20, "target", START), (-0.08, "stop", START),
                (0.09, "time", START)]
        out = report.summarize(rows)
        self.assertEqual(out["trades"], 3)
        self.assertAlmostEqual(out["mean_net_pct"], 7.0, places=4)
        self.assertEqual(out["by_year"]["2014"]["trades"], 3)

    def test_summarize_handles_empty(self):
        self.assertEqual(report.summarize([]), {"trades": 0})

    def test_build_report_uses_frozen_rule(self):
        opens = [100.0 + 0.1 * i for i in range(140)]
        stamps = [START + i * DAY for i in range(140)]
        fake = [{"net_r": 0.04, "reason": "stop", "signal_index": 63}]
        jobs = [("TEST", "crypto", opens, opens, stamps, 0.002, False)]
        with mock.patch.object(payoff, "_pse_label_trades",
                               return_value=fake) as call:
            out = report.build_report(jobs=jobs)
        call.assert_called_once_with(
            opens, opens, stamps, payoff.PLANS["3mo"], 0.002, spec=report.SPEC)
        self.assertEqual(out["traded_symbols"], 1)
        self.assertAlmostEqual(out["all_trades"]["mean_net_pct"], 4.0, places=4)
        self.assertNotIn('"-"', json.dumps(out))


if __name__ == "__main__":
    unittest.main()
