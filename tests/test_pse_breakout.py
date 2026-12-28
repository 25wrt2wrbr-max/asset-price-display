"""Five-year Philippine stock rule: four-close entry and bracket exit."""

import math
import unittest
from unittest import mock

import adaptive_payoff
import pse_breakout
import pse_five_year


def flat_then_rise(count=210, level=100.0, gains=(1.014, 1.006, 1.008, 1.014)):
    closes = [level] * count
    for gain in gains:
        closes.append(closes[-1] * gain)
    moves = [0.0] + [abs(math.log(c / p)) for p, c in zip(closes, closes[1:])]
    return closes, moves


class PseBreakoutRuleTests(unittest.TestCase):
    def test_entry_needs_four_consecutive_hurdle_closes(self):
        closes, moves = flat_then_rise()
        end = len(closes) - 1
        self.assertEqual(pse_breakout.ENTRY_CONFIRM, 4)
        self.assertEqual(pse_breakout.trade_signal(closes, moves, end - 1, False), "wait")
        self.assertEqual(pse_breakout.trade_signal(closes, moves, end, False), "buy")

    def test_entry_rejects_a_shock_day(self):
        closes, moves = flat_then_rise(gains=(1.014, 1.006, 1.008, 1.30))
        self.assertEqual(
            pse_breakout.trade_signal(closes, moves, len(closes) - 1, False), "wait")

    def test_stop_target_and_100_bar_low_exits(self):
        closes, moves = flat_then_rise()
        entry_open = closes[-1]
        for price, expected in [
            (entry_open * 0.899, "sell"),
            (entry_open * 1.451, "sell"),
            (entry_open * 1.10, "wait"),
        ]:
            row = closes + [price]
            row_moves = moves + [abs(math.log(price / closes[-1]))]
            self.assertEqual(
                pse_breakout.trade_signal(row, row_moves, len(row) - 1, True, entry_open),
                expected)
        low = closes + [min(closes[-pse_breakout.EXIT_BARS:]) - 0.01]
        low_moves = moves + [0.001]
        self.assertEqual(
            pse_breakout.trade_signal(low, low_moves, len(low) - 1, True, entry_open),
            "sell")

    def test_chart_signal_refuses_short_history_and_form_bar(self):
        closes, _moves = flat_then_rise()
        points = [{"t": 1_700_000_000 + i * 86400, "c": c}
                  for i, c in enumerate(closes)]
        self.assertEqual(
            pse_breakout.chart_signal(points, points[-1]["t"], {"short": False})["entry"],
            "buy")
        self.assertEqual(
            pse_breakout.chart_signal(points, points[-2]["t"], {"short": False})["entry"],
            "wait")
        self.assertEqual(
            pse_breakout.chart_signal(points, None, {"short": False})["status"],
            "unavailable")
        self.assertEqual(
            pse_breakout.chart_signal(points, points[-1]["t"], {"short": True})["status"],
            "unavailable")

    def test_replay_requires_five_year_warmup(self):
        start = 1_400_000_000
        closes = [100.0] * 1830
        for gain in (1.014, 1.006, 1.008, 1.014):
            closes.append(closes[-1] * gain)
        short = [(start + i * 86400, c, c) for i, c in enumerate(closes[1830:])]
        self.assertEqual(pse_five_year.replay(short), [])
        bars = [(start + i * 86400, c, c) for i, c in enumerate(closes)]
        bars.append((start + len(bars) * 86400, 80.0, 80.0))
        out = pse_five_year.replay(bars)
        self.assertEqual(len(out), 1)
        self.assertFalse(out[0][2])
        self.assertEqual(pse_five_year.FIVE_YEAR_BARS, 1260)

    def test_stats_charges_less_cost_on_an_open_mark(self):
        closed = pse_five_year.stats([0.10], [True])
        mark = pse_five_year.stats([0.10], [False])
        self.assertAlmostEqual(closed["net_mean_pct"], 8.8, places=4)
        self.assertAlmostEqual(mark["net_mean_pct"], 9.4, places=4)

    def test_frozen_label_rule_keeps_an_open_trade_as_a_mark(self):
        n = 520
        closes = [100.0 + 0.04 * i for i in range(n)]
        stamps = [1_400_000_000 + i * 86400 for i in range(n)]
        bull = {"label": "bullish", "significance": 3.0}
        flat = {"label": "neutral", "significance": 0.0}
        answers = iter([bull, flat] + [bull] * 30)
        with mock.patch.object(adaptive_payoff.trend, "classify",
                               side_effect=lambda _window: next(answers)):
            out = adaptive_payoff._pse_label_trades(
                closes, closes, stamps, adaptive_payoff.PLANS["2y"],
                adaptive_payoff.COST["pse"])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["reason"], "mark")
        self.assertAlmostEqual(
            out[0]["net_r"],
            closes[-1] / closes[506] - 1.0 - adaptive_payoff.COST["pse"] / 2,
            places=12)


if __name__ == "__main__":
    unittest.main()
