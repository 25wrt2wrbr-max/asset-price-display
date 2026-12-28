"""Three-month PSE label-following rule (bullish in, confirmed non-bullish out)."""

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


class PseThreeMonthLabelTests(unittest.TestCase):
    def test_rule_constants(self):
        spec = payoff.PSE_LABEL[63]
        self.assertEqual(spec["on"], 1)
        self.assertEqual(spec["off"], 14)
        self.assertEqual(spec["min_sig"], 1.96)
        self.assertEqual(spec["eff_q"], 0.95)
        self.assertEqual(spec["above_ma"], 252)

    def test_significance_gate_blocks_weak_bullish_entries(self):
        closes = [100.0 * (1.002 ** i) for i in range(340)]
        with mock.patch.object(payoff.trend, "classify",
                               side_effect=judge(sig=1.2)):
            self.assertEqual(
                payoff._pse_label_trades(*series(closes),
                                         payoff.PLANS["3mo"], payoff.COST["pse"]),
                [])
        with mock.patch.object(payoff.trend, "classify",
                               side_effect=judge({188}, sig=2.5)):
            out = payoff._pse_label_trades(*series(closes),
                                           payoff.PLANS["3mo"], payoff.COST["pse"])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["reason"], "mark")

    def test_above_252_average_gate_blocks_falling_series(self):
        closes = [100.0 * (0.999 ** i) for i in range(340)]
        with mock.patch.object(payoff.trend, "classify",
                               side_effect=judge(sig=2.5)):
            self.assertEqual(
                payoff._pse_label_trades(*series(closes),
                                         payoff.PLANS["3mo"], payoff.COST["pse"]),
                [])

    def test_exit_waits_for_fourteen_non_bullish_labels(self):
        closes = [100.0 * (1.002 ** i) for i in range(340)]
        # Call 188 reads(251) neutral, call 189 reads(252) bullish -> entry at 253.
        # Calls 190..203 are the first 14 non-bullish labels while holding.
        neutral = {188} | set(range(190, 204))
        with mock.patch.object(payoff.trend, "classify",
                               side_effect=judge(neutral)):
            out = payoff._pse_label_trades(*series(closes),
                                           payoff.PLANS["3mo"], payoff.COST["pse"])
        self.assertGreaterEqual(len(out), 1)
        self.assertEqual(out[0]["reason"], "label")
        self.assertEqual(out[0]["exit_index"], 267)


if __name__ == "__main__":
    unittest.main()
