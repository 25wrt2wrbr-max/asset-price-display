"""Improved six-month Ondo rule: 20% 63-bar gate, significance 1.96, 4-bar exit."""

import unittest
from unittest import mock

import adaptive_payoff as payoff

START = 1_400_000_000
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


class OndoSixMonthRuleTests(unittest.TestCase):
    def test_rule_constants(self):
        spec = payoff.LABEL_RULES[("ondo", "6mo")]
        self.assertEqual(spec["on"], 3)
        self.assertEqual(spec["off"], 4)
        self.assertEqual(spec["min_sig"], 1.96)
        self.assertEqual(spec["decide"], 63)
        self.assertEqual(spec["min_ret_bars"], (63, 0.20))

    def test_entry_requires_20_percent_in_63_bars(self):
        flat = [100.0] * 200
        with mock.patch.object(payoff.trend, "classify",
                               side_effect=judge({3})):
            self.assertEqual(
                payoff._pse_label_trades(*series(flat), payoff.PLANS["6mo"],
                                         payoff.COST["ondo"],
                                         spec=payoff.ONDO_6MO), [])
        rising = [100.0 * (1.003 ** i) for i in range(200)]
        with mock.patch.object(payoff.trend, "classify",
                               side_effect=judge({3})):
            out = payoff._pse_label_trades(
                *series(rising), payoff.PLANS["6mo"], payoff.COST["ondo"],
                spec=payoff.ONDO_6MO)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["signal_index"], 129)

    def test_significance_gate_blocks_weak_entries(self):
        rising = [100.0 * (1.003 ** i) for i in range(200)]
        with mock.patch.object(payoff.trend, "classify",
                               side_effect=judge({3}, sig=1.2)):
            self.assertEqual(
                payoff._pse_label_trades(*series(rising), payoff.PLANS["6mo"],
                                         payoff.COST["ondo"],
                                         spec=payoff.ONDO_6MO), [])

    def test_exit_waits_for_four_non_bullish_labels(self):
        rising = [100.0 * (1.003 ** i) for i in range(200)]
        with mock.patch.object(payoff.trend, "classify",
                               side_effect=judge({3} | set(range(4, 8)))):
            out = payoff._pse_label_trades(
                *series(rising), payoff.PLANS["6mo"], payoff.COST["ondo"],
                spec=payoff.ONDO_6MO)
        self.assertGreaterEqual(len(out), 1)
        self.assertEqual(out[0]["reason"], "label")
        self.assertEqual(out[0]["exit_index"], 134)

    def test_open_trade_is_kept_as_a_mark(self):
        rising = [100.0 * (1.003 ** i) for i in range(200)]
        with mock.patch.object(payoff.trend, "classify",
                               side_effect=judge({3})):
            out = payoff._pse_label_trades(
                *series(rising), payoff.PLANS["6mo"], payoff.COST["ondo"],
                spec=payoff.ONDO_6MO)
        self.assertEqual(out[0]["reason"], "mark")


if __name__ == "__main__":
    unittest.main()
