import math
import unittest

from pse_strategy import (breakout_transition, entry_allowed, entry_gap_ok,
                          new_bullish_transition, path_efficiency, percentile,
                          pullback_reclaim_entry, realized_vol, simulate_trade,
                          simulate_trailing_trade)


class PseStrategyTests(unittest.TestCase):
    def test_breakout_is_a_fresh_close_high(self):
        closes = [10.0, 11.0, 12.0, 11.0, 13.0, 14.0]
        self.assertTrue(breakout_transition(closes, 4, 2, 3))
        self.assertFalse(breakout_transition(closes, 5, 2, 4))
        self.assertFalse(breakout_transition(closes, 3, 5))

    def test_new_bullish_transition_needs_a_known_prior_state(self):
        self.assertTrue(new_bullish_transition("bullish", None))
        self.assertTrue(new_bullish_transition("bullish", "neutral"))
        self.assertFalse(new_bullish_transition("bullish", "bullish"))
        self.assertFalse(new_bullish_transition("bullish", "unknown"))

    def test_pullback_reclaim_requires_prior_uptrend_and_retreat(self):
        closes = [10, 11, 12, 13, 14, 15, 16, 15.5, 14.5, 15.75]
        self.assertTrue(pullback_reclaim_entry(closes, 9, 8, 5, 2))
        self.assertFalse(pullback_reclaim_entry(
            [16, 15, 14, 13, 12, 11, 10, 9, 8, 10], 9, 8, 5, 2))
        self.assertFalse(pullback_reclaim_entry(
            [10, 11, 12, 13, 14, 15, 16, 17, 18, 19], 9, 8, 5, 2))

    def test_pullback_reclaim_needs_close_above_recent_range(self):
        closes = [10, 11, 12, 13, 14, 15, 16, 15.5, 14.5, 15.5]
        self.assertFalse(pullback_reclaim_entry(closes, 9, 8, 5, 2))

    def test_pullback_reclaim_reads_no_closes_after_signal(self):
        closes = [10, 11, 12, 13, 14, 15, 16, 15.5, 14.5, 15.75]
        signal = pullback_reclaim_entry(closes, 9, 8, 5, 2)
        extended = closes + [1, 100000]
        self.assertEqual(pullback_reclaim_entry(extended, 9, 8, 5, 2), signal)

    def test_pullback_reclaim_rejects_short_or_bad_series(self):
        self.assertFalse(pullback_reclaim_entry([10, 11, 12], 2))
        closes = [10, 11, 12, 13, 14, 15, 16, 15.5, 14.5, float("nan")]
        self.assertFalse(pullback_reclaim_entry(closes, 9, 8, 5, 2))
        self.assertFalse(pullback_reclaim_entry([10, 11, 12], 2, 2, 3, 1))

    def test_efficiency_is_scale_free(self):
        self.assertAlmostEqual(path_efficiency([10, 11, 12, 13]), 1.0)
        self.assertAlmostEqual(path_efficiency([100, 110, 100]), 0.0)

    def test_percentile_uses_nearest_rank(self):
        self.assertEqual(percentile([4, 1, 3, 2, 5], 0.60), 3)
        self.assertIsNone(percentile([], 0.60))

    def test_entry_gate_uses_only_prior_efficiency_values(self):
        history = [0.1] * 5 + [0.5] * 7
        self.assertTrue(entry_allowed("bullish", 0.8, history, "own_efficiency"))
        self.assertFalse(entry_allowed("bullish", 0.2, history, "own_efficiency"))
        self.assertFalse(entry_allowed("bearish", 0.9, [0.1] * 20, "bull"))
        self.assertFalse(entry_allowed("bullish", 0.9, [0.8] * 11,
                                       "own_efficiency"))
        threshold_history = [0.1] * 8 + [0.5] * 4
        self.assertTrue(entry_allowed("bullish", 0.2, threshold_history,
                                      "own_efficiency", 0.60))
        self.assertFalse(entry_allowed("bullish", 0.2, threshold_history,
                                       "own_efficiency", 0.90))

    def test_realized_vol_requires_enough_returns(self):
        self.assertIsNone(realized_vol([10, 11, 12], 2))
        values = [100.0]
        for i in range(24):
            values.append(values[-1] * (1.01 if i % 2 else 0.995))
        self.assertGreater(realized_vol(values, len(values) - 1), 0.0)

    def test_exact_target_fill_returns_three_net_r(self):
        entry = 100.0
        sigma = 0.01
        cost = 0.012
        risk_log = sigma * math.sqrt(20.0)
        price_risk = 1.0 - math.exp(-risk_log)
        risk_fraction = price_risk + cost
        target = entry * (1.0 + 3.0 * risk_fraction + cost)
        opens = [entry, entry, entry, target, target]
        closes = [entry, entry, target, target, target]
        result = simulate_trade(opens, closes, 1, 3, sigma, cost)
        self.assertEqual(result["reason"], "target")
        self.assertAlmostEqual(result["net_r"], 3.0, places=10)

    def test_stop_gap_keeps_loss_beyond_one_r(self):
        opens = [100.0, 100.0, 100.0, 70.0, 70.0]
        closes = [100.0, 100.0, 100.0, 75.0, 75.0]
        result = simulate_trade(opens, closes, 1, 3, 0.01, 0.012)
        self.assertEqual(result["reason"], "stop-gap")
        self.assertLess(result["net_r"], -1.0)

    def test_stop_r_scales_the_volatility_stop(self):
        opens = [100.0] * 5
        closes = [100.0, 100.0, 97.5, 100.0, 100.0]
        narrow = simulate_trade(opens, closes, 1, 3, 0.01, 0.012,
                                stop_r=0.5)
        wide = simulate_trade(opens, closes, 1, 3, 0.01, 0.012,
                              stop_r=1.0)
        self.assertEqual(narrow["reason"], "stop")
        self.assertEqual(wide["reason"], "time")
        self.assertIsNone(simulate_trade(opens, closes, 1, 3, 0.01,
                                         stop_r=0.0))

    def test_close_confirmation_fills_on_next_open(self):
        sigma = 0.01
        stop = 100.0 * math.exp(-sigma * math.sqrt(20.0))
        opens = [100.0, 100.0, 100.0, 100.0, 100.0]
        closes = [100.0, 100.0, stop - 0.01, 98.0, 98.0]
        result = simulate_trade(opens, closes, 1, 3, sigma, 0.012)
        self.assertEqual(result["reason"], "stop")
        self.assertEqual(result["exit_index"], 3)
        self.assertEqual(result["exit"], opens[3])

    def test_trailing_stop_protects_a_runup(self):
        opens = [100.0, 100.0, 100.0, 117.0, 116.0, 116.0]
        closes = [100.0, 100.0, 120.0, 110.0, 116.0, 116.0]
        result = simulate_trailing_trade(opens, closes, 1, 4, 0.01, 0.012)
        self.assertEqual(result["reason"], "trail-stop")
        self.assertEqual(result["exit_index"], 4)
        self.assertGreater(result["trailing_stop"], result["entry"])
        self.assertGreater(result["net_return"], 0.0)

    def test_round_trip_cost_reduces_net_return(self):
        opens = [100.0, 100.0, 100.0, 100.0, 100.0]
        closes = [100.0, 100.0, 101.0, 101.0, 101.0]
        with_cost = simulate_trade(opens, closes, 1, 2, 0.01, 0.012)
        no_cost = simulate_trade(opens, closes, 1, 2, 0.01, 0.0)
        self.assertLess(with_cost["net_return"], no_cost["net_return"])

    def test_gap_filter_scales_to_each_series_volatility(self):
        self.assertTrue(entry_gap_ok(100.0, 101.0, 0.01, 1.0))
        self.assertFalse(entry_gap_ok(100.0, 101.0, 0.01, 0.5))
        self.assertTrue(entry_gap_ok(100.0, 101.0, 0.01, None))

    def test_bad_mode_is_rejected(self):
        with self.assertRaises(ValueError):
            entry_allowed("bullish", 0.7, [], "class_bucket")


if __name__ == "__main__":
    unittest.main()
