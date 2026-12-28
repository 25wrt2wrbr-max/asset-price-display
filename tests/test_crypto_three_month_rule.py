"""Improved three-month crypto label-following rule."""

import unittest
from unittest import mock

import adaptive_payoff as payoff

START = 1_400_000_000
DAY = 86400


def series(closes):
    stamps = [START + i * DAY for i in range(len(closes))]
    return closes, closes, stamps


def noisy_rise(n=220):
    closes = [100.0]
    for i in range(1, n):
        closes.append(closes[-1] * (1.003 if i % 2 else 1.001))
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


class CryptoThreeMonthRuleTests(unittest.TestCase):
    def test_rule_constants(self):
        spec = payoff.LABEL_RULES[("crypto", "3mo")]
        self.assertEqual(spec["on"], 2)
        self.assertEqual(spec["off"], 4)
        self.assertEqual(spec["min_sig"], 1.96)
        self.assertEqual(spec["near_high"], -0.05)
        self.assertIsNone(spec.get("stop_sigma"))
        self.assertIsNone(spec.get("hold"))

    def test_significance_gate_blocks_weak_entries(self):
        closes = noisy_rise()
        with mock.patch.object(payoff.trend, "classify",
                               side_effect=judge(sig=1.2)):
            self.assertEqual(
                payoff._pse_label_trades(*series(closes), payoff.PLANS["3mo"],
                                         payoff.COST["crypto"],
                                         spec=payoff.CRYPTO_3MO), [])
        with mock.patch.object(payoff.trend, "classify",
                               side_effect=judge(sig=2.5)):
            out = payoff._pse_label_trades(
                *series(closes), payoff.PLANS["3mo"], payoff.COST["crypto"],
                spec=payoff.CRYPTO_3MO)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["signal_index"], 64)

    def test_near_high_gate_blocks_deep_pullback(self):
        closes = [200.0] * 30 + [100.0] * 190
        with mock.patch.object(payoff.trend, "classify",
                               side_effect=judge(sig=2.5)):
            self.assertEqual(
                payoff._pse_label_trades(*series(closes), payoff.PLANS["3mo"],
                                         payoff.COST["crypto"],
                                         spec=payoff.CRYPTO_3MO), [])

    def test_exit_waits_for_four_non_bullish_labels(self):
        closes = noisy_rise()
        with mock.patch.object(payoff.trend, "classify",
                               side_effect=judge(set(range(2, 6)))):
            out = payoff._pse_label_trades(
                *series(closes), payoff.PLANS["3mo"], payoff.COST["crypto"],
                spec=payoff.CRYPTO_3MO)
        self.assertGreaterEqual(len(out), 1)
        self.assertEqual(out[0]["reason"], "label")
        self.assertEqual(out[0]["exit_index"], 69)

    def test_open_trade_is_kept_as_a_mark(self):
        closes = noisy_rise()
        with mock.patch.object(payoff.trend, "classify",
                               side_effect=judge(sig=2.5)):
            out = payoff._pse_label_trades(
                *series(closes), payoff.PLANS["3mo"], payoff.COST["crypto"],
                spec=payoff.CRYPTO_3MO)
        self.assertEqual(out[0]["reason"], "mark")


if __name__ == "__main__":
    unittest.main()
