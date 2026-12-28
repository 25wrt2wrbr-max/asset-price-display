"""Three-month PSE backtest report."""

import json
import unittest
from unittest import mock

import adaptive_payoff as payoff
import pse_three_month_backtest as report

START = 1_700_000_000
DAY = 86400


class PseThreeMonthBacktestTests(unittest.TestCase):
    def test_report_targets_its_own_file(self):
        self.assertEqual(report.REPORT.name, "pse-three-month-backtest.json")
        self.assertEqual(report.SPEC, payoff.PSE_3MO_BRACKET)

    def test_summarize_keeps_all_trades(self):
        rows = [(0.15, "target", START), (-0.06, "stop", START),
                (0.09, "time", START)]
        out = report.summarize(rows)
        self.assertEqual(out["trades"], 3)
        self.assertAlmostEqual(out["mean_net_pct"], 6.0, places=4)
        self.assertEqual(out["by_year"]["2023"]["trades"], 3)

    def test_summarize_handles_empty(self):
        self.assertEqual(report.summarize([]), {"trades": 0})

    def test_build_report_uses_frozen_rule(self):
        opens = [100.0 + 0.1 * i for i in range(220)]
        stamps = [START + i * DAY for i in range(220)]
        fake = [{"net_r": 0.05, "reason": "target", "signal_index": 100}]
        jobs = [("PSE:TEST", "pse", opens, opens, stamps, 0.012, False)]
        with mock.patch.object(payoff, "_pse_bracket_trades",
                               return_value=fake) as call:
            out = report.build_report(jobs=jobs)
        call.assert_called_once_with(opens, opens, stamps, 0.012)
        self.assertEqual(out["traded_symbols"], 1)
        self.assertAlmostEqual(out["all_trades"]["mean_net_pct"], 5.0, places=4)
        self.assertNotIn('"-"', json.dumps(out))


if __name__ == "__main__":
    unittest.main()
