"""One-year Ondo rule and its report."""

import unittest
from unittest import mock

import adaptive_payoff as payoff
import ondo_one_year_backtest as report

DAY = 86400
START = 1_400_000_000


def judge(neutral_calls):
    calls = [0]

    def classify(_window):
        index = calls[0]
        calls[0] += 1
        label = "neutral" if index in neutral_calls else "bullish"
        return {"label": label, "significance": 2.5}
    return classify


def trades(closes, neutral_calls):
    stamps = [START + i * DAY for i in range(len(closes))]
    with mock.patch.object(payoff.trend, "classify", side_effect=judge(neutral_calls)):
        return payoff._pse_label_trades(
            closes, closes, stamps, payoff.PLANS["1y"], payoff.COST["ondo"],
            spec=payoff.ONDO_1Y)


class OndoOneYearTests(unittest.TestCase):
    rising = [100.0 * 1.004 ** i for i in range(330)]

    def test_rule_constants(self):
        self.assertEqual(payoff.LABEL_RULES[("ondo", "1y")], {
            "on": 3, "off": 20, "min_sig": None, "decide": 63,
            "min_ret_bars": (63, 0.20), "near_high": -0.05})

    def test_entry_needs_a_20_percent_gain(self):
        self.assertEqual(trades([100.0] * 330, {3}), [])
        self.assertEqual(trades(self.rising, {3})[0]["signal_index"], 255)

    def test_exit_waits_for_twenty_non_bullish_labels(self):
        self.assertEqual(trades(self.rising, {3} | set(range(4, 23)))[0]["reason"], "mark")
        out = trades(self.rising, {3} | set(range(4, 24)))[0]
        self.assertEqual((out["reason"], out["exit_index"]), ("label", 276))

    def test_split_keeps_straddling_trades_out_of_both_parts(self):
        cut = report.CUT
        out = report.split([(0.1, "label", cut - 9, cut - 1),
                            (0.2, "label", cut - 9, cut + 9),
                            (0.3, "mark", cut, cut + 9)])
        self.assertEqual([part["trades"] for part in out.values()], [3, 1, 1])
        self.assertAlmostEqual(out["holdout_opened_from_2024"]["mean_net_pct"], 30.0)

    def test_convert_applies_the_peso_rate(self):
        stamp = START - START % DAY
        usd, peso = report.convert({"X": [(stamp, 10.0, 11.0)]}, {stamp: 50.0})
        self.assertEqual(usd[0][3], [11.0])
        self.assertEqual((peso[0][2], peso[0][3]), ([500.0], [550.0]))


if __name__ == "__main__":
    unittest.main()
