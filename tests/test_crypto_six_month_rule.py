"""Improved six-month crypto label-following rule."""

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


class CryptoSixMonthRuleTests(unittest.TestCase):
    def test_rule_constants(self):
        spec = payoff.LABEL_RULES[("crypto", "6mo")]
        self.assertEqual(spec["on"], 1)
        self.assertEqual(spec["off"], 4)
        self.assertEqual(spec["min_sig"], 1.96)
        self.assertEqual(spec["min_ret_bars"], (126, 0.60))
        self.assertEqual(spec["near_high"], -0.05)

    def test_entry_requires_60_percent_in_126_bars(self):
        flat = [100.0] * 200
        with mock.patch.object(payoff.trend, "classify", side_effect=judge({1})):
            self.assertEqual(
                payoff._pse_label_trades(*series(flat), payoff.PLANS["6mo"],
                                         payoff.COST["crypto"],
                                         spec=payoff.CRYPTO_6MO), [])
        rising = [100.0 * (1.006 ** i) for i in range(200)]
        with mock.patch.object(payoff.trend, "classify", side_effect=judge({1})):
            out = payoff._pse_label_trades(
                *series(rising), payoff.PLANS["6mo"], payoff.COST["crypto"],
                spec=payoff.CRYPTO_6MO)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["signal_index"], 127)

    def test_significance_gate_blocks_weak_entries(self):
        rising = [100.0 * (1.006 ** i) for i in range(200)]
        with mock.patch.object(payoff.trend, "classify",
                               side_effect=judge(sig=1.2)):
            self.assertEqual(
                payoff._pse_label_trades(*series(rising), payoff.PLANS["6mo"],
                                         payoff.COST["crypto"],
                                         spec=payoff.CRYPTO_6MO), [])

    def test_near_high_gate_blocks_deep_pullback(self):
        closes = [200.0] * 30 + [100.0] * 170
        with mock.patch.object(payoff.trend, "classify", side_effect=judge({1})):
            self.assertEqual(
                payoff._pse_label_trades(*series(closes), payoff.PLANS["6mo"],
                                         payoff.COST["crypto"],
                                         spec=payoff.CRYPTO_6MO), [])

    def test_exit_waits_for_four_non_bullish_labels(self):
        rising = [100.0 * (1.006 ** i) for i in range(200)]
        with mock.patch.object(payoff.trend, "classify",
                               side_effect=judge({1} | set(range(2, 6)))):
            out = payoff._pse_label_trades(
                *series(rising), payoff.PLANS["6mo"], payoff.COST["crypto"],
                spec=payoff.CRYPTO_6MO)
        self.assertGreaterEqual(len(out), 1)
        self.assertEqual(out[0]["reason"], "label")
        self.assertEqual(out[0]["exit_index"], 132)


if __name__ == "__main__":
    unittest.main()
