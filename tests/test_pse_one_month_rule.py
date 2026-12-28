"""Improved one-month PSE label-following rule."""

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


class PseOneMonthRuleTests(unittest.TestCase):
    def test_rule_constants(self):
        spec = payoff.PSE_LABEL[21]
        self.assertEqual(spec["on"], 3)
        self.assertEqual(spec["off"], 18)
        self.assertEqual(spec["min_sig"], 1.96)
        self.assertEqual(spec["above_ma"], 252)

    def test_significance_gate_blocks_weak_entries(self):
        closes = [100.0 * (1.002 ** i) for i in range(320)]
        with mock.patch.object(payoff.trend, "classify",
                               side_effect=judge(sig=1.2)):
            self.assertEqual(
                payoff._pse_label_trades(*series(closes), payoff.PLANS["1mo"],
                                         payoff.COST["pse"]), [])

    def test_above_252_average_gate_blocks_falling_series(self):
        closes = [100.0 * (0.999 ** i) for i in range(320)]
        with mock.patch.object(payoff.trend, "classify",
                               side_effect=judge(sig=2.5)):
            self.assertEqual(
                payoff._pse_label_trades(*series(closes), payoff.PLANS["1mo"],
                                         payoff.COST["pse"]), [])

    def test_exit_waits_for_eighteen_non_bullish_labels(self):
        closes = [100.0 * (1.002 ** i) for i in range(320)]
        neutral = {227} | set(range(231, 249))
        with mock.patch.object(payoff.trend, "classify",
                               side_effect=judge(neutral)):
            out = payoff._pse_label_trades(*series(closes), payoff.PLANS["1mo"],
                                           payoff.COST["pse"])
        self.assertGreaterEqual(len(out), 1)
        self.assertEqual(out[0]["reason"], "label")
        self.assertEqual(out[0]["signal_index"], 251)
        self.assertEqual(out[0]["exit_index"], 270)

    def test_open_trade_is_kept_as_a_mark(self):
        closes = [100.0 * (1.002 ** i) for i in range(320)]
        with mock.patch.object(payoff.trend, "classify",
                               side_effect=judge({227})):
            out = payoff._pse_label_trades(*series(closes), payoff.PLANS["1mo"],
                                           payoff.COST["pse"])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["reason"], "mark")


if __name__ == "__main__":
    unittest.main()
