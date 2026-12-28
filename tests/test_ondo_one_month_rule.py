"""Improved one-month Ondo rule: 35% 30-day gate and six-bar label exit."""

import unittest
from unittest import mock

import adaptive_payoff as payoff

START = 1_700_000_000
DAY = 86400


def series(closes):
    stamps = [START + i * DAY for i in range(len(closes))]
    return closes, closes, stamps


def judge(neutral_calls=()):
    calls = [0]

    def classify(_window):
        idx = calls[0]
        calls[0] += 1
        if idx in neutral_calls:
            return {"label": "neutral", "significance": 0.0}
        return {"label": "bullish", "significance": 2.0}

    return classify


class OndoOneMonthRuleTests(unittest.TestCase):
    def test_rule_constants(self):
        spec = payoff.LABEL_RULES[("ondo", "1mo")]
        self.assertEqual(spec["on"], 3)
        self.assertEqual(spec["off"], 6)
        self.assertEqual(spec["min_ret_days"], (30, 0.35))
        self.assertIsNone(spec.get("stop_pct"))

    def test_entry_requires_35_percent_in_30_days(self):
        flat = [100.0] * 70
        with mock.patch.object(payoff.trend, "classify", side_effect=judge({6})):
            self.assertEqual(
                payoff._pse_label_trades(*series(flat), payoff.PLANS["1mo"],
                                         payoff.COST["ondo"], spec=payoff.ONDO_1MO),
                [])
        rising = [100.0 * (1.012 ** i) for i in range(70)]
        with mock.patch.object(payoff.trend, "classify", side_effect=judge({6})):
            out = payoff._pse_label_trades(
                *series(rising), payoff.PLANS["1mo"], payoff.COST["ondo"],
                spec=payoff.ONDO_1MO)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["signal_index"], 30)

    def test_exit_waits_for_six_neutral_labels(self):
        closes = [100.0 * (1.012 ** i) for i in range(70)]
        with mock.patch.object(payoff.trend, "classify",
                               side_effect=judge({6} | set(range(10, 16)))):
            out = payoff._pse_label_trades(
                *series(closes), payoff.PLANS["1mo"], payoff.COST["ondo"],
                spec=payoff.ONDO_1MO)
        self.assertGreaterEqual(len(out), 1)
        self.assertEqual(out[0]["reason"], "label")
        self.assertEqual(out[0]["exit_index"], 37)

    def test_deep_drop_does_not_trigger_a_price_stop(self):
        closes = [100.0 * (1.012 ** i) for i in range(70)]
        closes[32] = closes[31] * 0.90
        with mock.patch.object(payoff.trend, "classify", side_effect=judge({6})):
            out = payoff._pse_label_trades(
                *series(closes), payoff.PLANS["1mo"], payoff.COST["ondo"],
                spec=payoff.ONDO_1MO)
        self.assertEqual(len(out), 1)
        self.assertNotEqual(out[0]["reason"], "stop")

    def test_open_trade_is_kept_as_a_mark(self):
        closes = [100.0 * (1.012 ** i) for i in range(70)]
        with mock.patch.object(payoff.trend, "classify", side_effect=judge({6})):
            out = payoff._pse_label_trades(
                *series(closes), payoff.PLANS["1mo"], payoff.COST["ondo"],
                spec=payoff.ONDO_1MO)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["reason"], "mark")
        self.assertAlmostEqual(
            out[0]["net_r"],
            closes[-1] / closes[31] - 1.0 - payoff.COST["ondo"] / 2,
            places=12)


if __name__ == "__main__":
    unittest.main()
