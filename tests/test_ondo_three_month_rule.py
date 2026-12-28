"""Improved three-month Ondo rule: 15% 30-day gate, 6-bar exit, 35% target."""

import unittest
from unittest import mock

import adaptive_payoff as payoff

START = 1_700_000_000
DAY = 86400


def series(closes):
    stamps = [START + i * DAY for i in range(len(closes))]
    return closes, closes, stamps


def judge(neutral_calls=(), sig=2.5):
    calls = [0]

    def classify(_window):
        idx = calls[0]
        calls[0] += 1
        if idx in neutral_calls:
            return {"label": "neutral", "significance": 0.0}
        return {"label": "bullish", "significance": sig}

    return classify


class OndoThreeMonthRuleTests(unittest.TestCase):
    def test_rule_constants(self):
        spec = payoff.LABEL_RULES[("ondo", "3mo")]
        self.assertEqual(spec["on"], 1)
        self.assertEqual(spec["off"], 6)
        self.assertEqual(spec["min_sig"], 1.96)
        self.assertEqual(spec["min_ret_days"], (30, 0.15))
        self.assertIsNone(spec.get("target_pct"))
        self.assertIsNone(spec.get("stop_pct"))

    def test_entry_requires_15_percent_in_30_days(self):
        flat = [100.0] * 160
        with mock.patch.object(payoff.trend, "classify",
                               side_effect=judge({1})):
            self.assertEqual(
                payoff._pse_label_trades(*series(flat), payoff.PLANS["3mo"],
                                         payoff.COST["ondo"],
                                         spec=payoff.ONDO_3MO), [])
        rising = [100.0 * (1.005 ** i) for i in range(160)]
        with mock.patch.object(payoff.trend, "classify",
                               side_effect=judge({1})):
            out = payoff._pse_label_trades(
                *series(rising), payoff.PLANS["3mo"], payoff.COST["ondo"],
                spec=payoff.ONDO_3MO)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["signal_index"], 64)

    def test_significance_gate_blocks_weak_entries(self):
        rising = [100.0 * (1.005 ** i) for i in range(160)]
        with mock.patch.object(payoff.trend, "classify",
                               side_effect=judge({1}, sig=1.2)):
            self.assertEqual(
                payoff._pse_label_trades(*series(rising), payoff.PLANS["3mo"],
                                         payoff.COST["ondo"],
                                         spec=payoff.ONDO_3MO), [])

    def test_exit_waits_for_six_neutral_labels(self):
        rising = [100.0 * (1.005 ** i) for i in range(160)]
        with mock.patch.object(payoff.trend, "classify",
                               side_effect=judge({1} | set(range(2, 8)))):
            out = payoff._pse_label_trades(
                *series(rising), payoff.PLANS["3mo"], payoff.COST["ondo"],
                spec=payoff.ONDO_3MO)
        self.assertGreaterEqual(len(out), 1)
        self.assertEqual(out[0]["reason"], "label")
        self.assertEqual(out[0]["exit_index"], 71)

    def test_open_trade_is_kept_as_a_mark(self):
        rising = [100.0 * (1.005 ** i) for i in range(160)]
        with mock.patch.object(payoff.trend, "classify",
                               side_effect=judge({1})):
            out = payoff._pse_label_trades(
                *series(rising), payoff.PLANS["3mo"], payoff.COST["ondo"],
                spec=payoff.ONDO_3MO)
        self.assertEqual(out[0]["reason"], "mark")
        self.assertAlmostEqual(
            out[0]["net_r"],
            rising[-1] / rising[65] - 1.0 - payoff.COST["ondo"] / 2,
            places=12)


if __name__ == "__main__":
    unittest.main()
