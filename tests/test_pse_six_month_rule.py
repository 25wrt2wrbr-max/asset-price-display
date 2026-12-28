"""Improved six-month PSE label-following rule."""

import unittest
from unittest import mock

import adaptive_payoff as payoff

START = 1_400_000_000
DAY = 86400


def series(closes):
    stamps = [START + i * DAY for i in range(len(closes))]
    return closes, closes, stamps


def pse_walk(n=320):
    closes = [100.0]
    for i in range(1, n):
        closes.append(closes[-1] * (1.020 if i % 2 else 0.990))
    return closes


def judge(neutral_calls=(), sig=2.5):
    calls = [0]

    def classify(_window):
        idx = calls[0]
        calls[0] += 1
        if idx in neutral_calls:
            return {"label": "neutral", "significance": 0.0}
        return {"label": "bullish", "significance": sig}

    return classify


class PseSixMonthRuleTests(unittest.TestCase):
    def test_rule_constants(self):
        spec = payoff.PSE_LABEL[126]
        self.assertEqual(spec["on"], 4)
        self.assertEqual(spec["off"], 20)
        self.assertEqual(spec["min_sig"], 1.96)
        self.assertEqual(spec["max_jump_sig"], 1.5)
        self.assertEqual(spec["near_high"], -0.05)

    def test_significance_gate_blocks_weak_entries(self):
        closes = pse_walk()
        with mock.patch.object(payoff.trend, "classify",
                               side_effect=judge(sig=1.2)):
            self.assertEqual(
                payoff._pse_label_trades(*series(closes), payoff.PLANS["6mo"],
                                         payoff.COST["pse"]), [])

    def test_shock_gate_blocks_large_daily_jump(self):
        closes = pse_walk()
        closes[130] = closes[129] * 0.90
        with mock.patch.object(payoff.trend, "classify",
                               side_effect=judge({4})):
            self.assertEqual(
                payoff._pse_label_trades(*series(closes), payoff.PLANS["6mo"],
                                         payoff.COST["pse"]), [])

    def test_near_high_gate_blocks_deep_pullback(self):
        closes = [200.0] * 40 + [100.0] * 280
        with mock.patch.object(payoff.trend, "classify",
                               side_effect=judge({4})):
            self.assertEqual(
                payoff._pse_label_trades(*series(closes), payoff.PLANS["6mo"],
                                         payoff.COST["pse"]), [])

    def test_exit_waits_for_twenty_non_bullish_labels(self):
        closes = pse_walk()
        with mock.patch.object(payoff.trend, "classify",
                               side_effect=judge({4} | set(range(5, 25)))):
            out = payoff._pse_label_trades(*series(closes), payoff.PLANS["6mo"],
                                           payoff.COST["pse"])
        self.assertGreaterEqual(len(out), 1)
        self.assertEqual(out[0]["reason"], "label")
        self.assertEqual(out[0]["signal_index"], 130)
        self.assertEqual(out[0]["exit_index"], 151)


if __name__ == "__main__":
    unittest.main()
