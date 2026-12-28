"""Improved three-month PSE bracket rule."""

import unittest
from unittest import mock

import adaptive_payoff as payoff


START = 1_700_000_000
DAY = 86400


def rising(n=220, step=0.004):
    closes = [100.0 * ((1.0 + step) ** i) for i in range(n)]
    opens = closes[:]
    stamps = [START + i * DAY for i in range(n)]
    return opens, closes, stamps


class PseThreeMonthRuleTests(unittest.TestCase):
    def test_rule_constants(self):
        spec = payoff.PSE_3MO_BRACKET
        self.assertEqual(spec["window"], 63)
        self.assertEqual(spec["step"], 5)
        self.assertEqual(spec["eff_q"], 0.90)
        self.assertEqual(spec["gap_sigma"], 1.0)
        self.assertEqual((spec["hold"], spec["stop_r"], spec["target_r"]),
                         (126, 1.5, 3.2))

    def test_short_history_has_no_trades(self):
        opens, closes, stamps = rising(150)
        with mock.patch.object(payoff.trend, "classify") as call:
            self.assertEqual(
                payoff._pse_bracket_trades(closes, opens, stamps, 0.012), [])
        call.assert_not_called()

    def test_window_clean_rejects_doubled_bars(self):
        opens, closes, _stamps = rising(70)
        self.assertTrue(payoff._pse_window_clean(opens, closes, 0, 63))
        closes[30] *= 2.1
        self.assertFalse(payoff._pse_window_clean(opens, closes, 0, 63))

    def test_run_one_uses_bracket_book_for_three_month_pse(self):
        opens, closes, stamps = rising(220)
        job = ("PSE:TEST", "pse", opens, closes, stamps, 0.012, False)
        fake = [{"net_r": 0.08, "vol_type": "calm", "reason": "target",
                 "stamp": stamps[100], "jump": False,
                 "signal_index": 99, "exit_index": 110}]
        with mock.patch.object(payoff, "_pse_bracket_trades",
                               return_value=fake) as bracket, \
                mock.patch.object(payoff, "_pse_label_trades",
                                  return_value=[]) as label:
            out = payoff.run_one(job)
        self.assertTrue(all(call.args[3] is not payoff.PLANS["3mo"]
                            for call in label.call_args_list))
        bracket.assert_called_once_with(closes, opens, stamps, 0.012)
        self.assertEqual(out["spans"]["3mo"]["frozen"][0][1], 0.08)

    def test_q90_gate_blocks_low_efficiency_entries(self):
        opens, closes, stamps = rising(220, step=0.0002)
        with mock.patch.object(payoff.trend, "classify",
                               return_value={"label": "bullish"}):
            out = payoff._pse_bracket_trades(closes, opens, stamps, 0.012)
        self.assertEqual(out, [])


if __name__ == "__main__":
    unittest.main()
