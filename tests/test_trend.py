import math
import random
import unittest
from unittest import mock

import server
import trend


def walk(n, drift=0.0, seed=1, sigma=0.015):
    rnd = random.Random(seed)
    closes = [100.0]
    for _ in range(n - 1):
        closes.append(closes[-1] * math.exp(rnd.gauss(drift, sigma)))
    return closes


def labelled(closes):
    return trend.classify(closes)["label"] != "neutral"


def from_log_returns(returns):
    closes = [100.0]
    for value in returns:
        closes.append(closes[-1] * math.exp(value))
    return closes


class TrendConsistencyTests(unittest.TestCase):
    def test_volume_does_not_change_any_window(self):
        for n in (20, 49, 50, 62, 63, 64, 92):
            closes = [100 + i * 0.1 + (i % 3) * 0.2 for i in range(n)]
            self.assertEqual(trend.classify(closes, [1] * n),
                             trend.classify(closes, [100000] * n))

    def test_cached_chart_is_rescored_without_mutating_cache(self):
        points = [{"c": 100 + i * .1} for i in range(62)]
        cached = {"points": points, "trend": {"label": "bullish", "score": 1},
                  "cached": True, "fetchedAt": 1}
        with mock.patch.object(server, "cached", return_value=cached):
            result = server.chart_data("PSE:SMC", "3mo", "1d")
        self.assertEqual(result["trend"], trend.classify([p["c"] for p in points]))
        self.assertEqual(cached["trend"]["score"], 1)
        self.assertTrue(result["cached"])
        self.assertEqual(result["fetchedAt"], 1)

    def test_legacy_sweeps_are_not_seeded_as_new_verdicts(self):
        self.assertNotEqual(server.BULLISH_KEY, "bullish:scan")
        self.assertNotEqual(server.RECENT_KEY, "recent:scan")
        self.assertNotEqual(server.CRYPTO_KEY, "crypto:bullish")
        # Earlier sweeps must not be served.
        for key in (server.BULLISH_KEY, server.RECENT_KEY, server.CRYPTO_KEY):
            self.assertTrue(key.endswith(":t6"), key)


class DriftWeightTests(unittest.TestCase):
    CLEAN = [0.01] * 64
    CHOP = [0.01, -0.01] * 32

    def test_clean_moves_decay_faster_and_chop_slower_than_v4(self):
        # Equal magnitudes advanced the v4 clock by one tick per return.
        n = len(self.CLEAN)
        ramp = trend._ramp(n)
        clean = trend._drift_weights(self.CLEAN)
        chop = trend._drift_weights(self.CHOP)
        for age in (16, 32, 48):
            i = n - 1 - age
            v4 = ramp[i] * 2 ** (-age / n)
            with self.subTest(age=age):
                self.assertLess(clean[i], v4 - 1e-12)
                self.assertGreater(chop[i], v4 + 1e-12)

    def test_decay_is_symmetric_under_sign_reversal(self):
        for moves in (self.CLEAN, self.CHOP):
            with self.subTest(first_pair=moves[:2]):
                self.assertEqual(trend._drift_weights(moves),
                                 trend._drift_weights([-r for r in moves]))


class EvidenceTests(unittest.TestCase):
    """Fix 1: noise is not a trend."""

    def test_same_drift_is_scaled_by_each_series_volatility(self):
        n = 80
        low_vol = [100 * math.exp(0.003 * i + 0.001 * math.sin(i * 1.7))
                   for i in range(n)]
        high_vol = [100 * math.exp(0.003 * i + 0.025 * math.sin(i * 1.7))
                    for i in range(n)]
        low = trend.classify(low_vol)
        high = trend.classify(high_vol)
        self.assertEqual(low["label"], "bullish")
        self.assertEqual(high["label"], "neutral")
        self.assertGreater(low["significance"], high["significance"])

    def test_diagnostic_features_do_not_vote_in_the_final_score(self):
        with mock.patch.object(trend, "_stats", return_value=(0.0, 2.0)), \
             mock.patch.object(trend, "_regr2", return_value=(1.0, 1.0)), \
             mock.patch.object(trend, "_effr", return_value=1.0), \
             mock.patch.object(trend, "_rng", return_value=1.0):
            score, _, _, _ = trend._evaluate([100.0] * 20)
        self.assertAlmostEqual(score, math.tanh(2.0 / math.sqrt(trend.SCORE_RETURNS)))

    def test_random_walks_are_rarely_labelled(self):
        for n in (8, 20, 63, 92):
            hits = sum(labelled(walk(n, seed=s)) for s in range(400))
            self.assertLess(hits / 400, 0.15, n)

    def test_a_real_trend_is_labelled(self):
        self.assertEqual(trend.classify(walk(63, drift=0.006))["label"], "bullish")
        self.assertEqual(trend.classify(walk(63, drift=-0.006))["label"], "bearish")

    def test_rhythm_after_a_zero_correlation_lag_reduces_evidence(self):
        rhythm = [1, 0, 1, 0, 1, 0, 1, 0, -1, 0, -1, 0, -1, 0, -1, 0] * 6
        closes = from_log_returns(0.0014 + 0.01 * value for value in rhythm)
        with mock.patch.object(trend.math, "isqrt", return_value=0):
            independent = trend.classify(closes)
        call = trend.classify(closes)
        self.assertEqual(independent["label"], "bullish")
        self.assertEqual(call["label"], "neutral")
        self.assertLess(call["significance"], independent["significance"])

    def test_activity_weighting_picks_up_stronger_reversals_earlier(self):
        rng = random.Random(42)
        noise = [0.01 * (2 * rng.random() - 1) for _ in range(176)]

        def reversal_delay(strength):
            closes = from_log_returns(
                0.008 + move if i < 96 else strength * (-0.008 + move)
                for i, move in enumerate(noise)
            )
            labels = [trend.classify(closes[i:i + 97])["label"] for i in range(81)]
            self.assertEqual(labels[0], "bullish")
            return labels.index("bearish")

        active = reversal_delay(2.0)
        quiet = reversal_delay(0.5)
        with mock.patch.object(trend, "_drift_weights",
                               side_effect=lambda returns: trend._ramp(len(returns))):
            active_fixed = reversal_delay(2.0)
            quiet_fixed = reversal_delay(0.5)
        self.assertLess(active, active_fixed)
        self.assertLess(active, quiet)
        self.assertGreater(active_fixed - active, quiet_fixed - quiet)

    def test_score_alone_is_not_enough(self):
        # A V that ends at its high has a big range/score but a drift t
        # nowhere near 1.96: it must not be called.
        down = [100 * 0.99 ** i for i in range(31)]
        up = [down[-1] * 1.0102 ** i for i in range(1, 33)]
        call = trend.classify(down + up)
        self.assertLess(abs(call["significance"]), trend.ENTER_T)
        self.assertEqual(call["label"], "neutral")


class HoldTests(unittest.TestCase):
    """Fix 4: a label holds through the band instead of flickering."""

    def test_a_label_holds_inside_the_band_and_says_so(self):
        rise = [100 * 1.004 ** i for i in range(60)]
        noise = walk(60, sigma=0.004, seed=3)
        closes = [r * n / 100 for r, n in zip(rise, noise)]
        self.assertEqual(trend.classify(closes)["label"], "bullish")
        # Fade until the window sits in the hold band but no longer enters.
        for k in range(1, 20):
            faded = closes + [closes[-1] * 0.997 ** i for i in range(1, k + 1)]
            call = trend.classify(faded)
            score, t = call["score"], call["significance"]
            in_hold = (trend.HOLD_SCORE <= score and trend.HOLD_T <= t
                       and not (score >= trend.ENTER_SCORE and t >= trend.ENTER_T))
            if in_hold:
                self.assertEqual(call["label"], "bullish")
                self.assertTrue(call["held"])
                self.assertEqual(call["confidence"], "holding")
                return
        self.fail("never reached the hold band")

    def test_the_hold_band_alone_does_not_start_a_label(self):
        with mock.patch.object(trend, "_evaluate",
                               return_value=(0.2, 1.5, {"momentum": .5, "trend": .1,
                                                        "efficiency": .1, "range": .1}, .5)):
            call = trend.classify([100.0] * 40)
        self.assertEqual(call["label"], "neutral")

    def test_one_print_cannot_flip_an_established_label(self):
        closes = walk(63, drift=0.004, seed=5, sigma=0.01)
        base = trend.classify(closes)
        self.assertEqual(base["label"], "bullish")
        lr = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]
        sigma = (sum((r - sum(lr) / len(lr)) ** 2 for r in lr) / len(lr)) ** 0.5
        for sign in (1, -1):
            nudged = closes[:-1] + [closes[-1] * math.exp(sign * sigma)]
            self.assertEqual(trend.classify(nudged)["label"], "bullish")


class WindowTests(unittest.TestCase):
    """Fixes 5 and 7: every bar counts, the oldest barely does."""

    def test_every_drawn_bar_counts(self):
        # The first month of a 92-bar chart used to be ignored.
        early = [100 * 1.01 ** i for i in range(29)]
        late = [early[-1] * (1 + 0.002 * ((-1) ** i)) for i in range(1, 64)]
        closes = early + late
        self.assertNotEqual(trend.classify(closes)["score"],
                            trend.classify(closes[-63:])["score"])
        self.assertEqual(trend.classify(closes)["bars"], 92)

    def test_the_oldest_bar_barely_moves_the_call(self):
        changed = 0
        for s in range(200):
            closes = walk(64, drift=0.002, seed=s)
            changed += (trend.classify(closes)["label"]
                        != trend.classify(closes[1:])["label"])
        self.assertLess(changed / 200, 0.03)

    def test_short_windows_get_a_call_and_need_more_evidence(self):
        for n in (1, 2, 3):
            self.assertEqual(trend.classify(walk(n))["label"], "neutral")
        steep = [100 * 1.03 ** i * (1 + 0.004 * ((-1) ** i)) for i in range(8)]
        self.assertEqual(trend.classify(steep)["label"], "bullish")
        # The same per-bar evidence is discounted more over fewer bars.
        self.assertLess(trend._tcrit(60, trend._Z95), trend._tcrit(7, trend._Z95))

    def test_stale_prints_do_not_pass_for_a_trend(self):
        # A thin name that repeats each print: positive autocorrelation.
        rnd = random.Random(9)
        closes, price = [], 100.0
        for _ in range(21):
            step = math.exp(rnd.gauss(0.002, 0.02))
            for _ in range(3):
                price *= step ** (1 / 3)
                closes.append(price)
        # Equal weights isolate the correction: t without it is the textbook
        # sum / (sigma sqrt m), read against the same small-sample penalty.
        with mock.patch.object(trend, "_drift_weights",
                               side_effect=lambda returns: [1.0] * len(returns)):
            _, t = trend._stats(closes)
        lr = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]
        m = len(lr)
        mu = sum(lr) / m
        sd = (sum((r - mu) ** 2 for r in lr) / (m - 1)) ** 0.5
        naive = (sum(lr) / (sd * m ** 0.5)
                 * trend._Z95 / trend._tcrit(m - 1, trend._Z95))
        self.assertGreater(abs(naive), 0)
        self.assertLess(abs(t), abs(naive) / 1.3)

    def test_flat_and_steady_series(self):
        flat = trend.classify([100.0] * 60)
        self.assertEqual(flat["label"], "neutral")
        self.assertIsNone(flat["components"]["momentum"])
        steady = trend.classify([100 * 1.001 ** i for i in range(60)])
        self.assertEqual(steady["label"], "bullish")
        self.assertIsNone(steady["components"]["momentum"])


class PullbackTests(unittest.TestCase):
    """The tag beside a label whose last two weeks ran against it."""

    RISE = [10.0 * 1.01 ** i for i in range(50)]
    FADE = RISE + [10.0 * 1.01 ** 49 * 0.994 ** i for i in range(1, 13)]

    def test_a_rise_that_fell_for_two_weeks_is_tagged_and_keeps_its_label(self):
        call = trend.classify(self.FADE)
        self.assertEqual(call["label"], "bullish")
        self.assertTrue(call["pullback"])

    def test_a_steady_rise_is_not_tagged(self):
        call = trend.classify(self.RISE)
        self.assertEqual(call["label"], "bullish")
        self.assertFalse(call["pullback"])

    def test_a_fall_that_bounced_is_tagged_the_same_way(self):
        fall = [10.0 * 0.99 ** i for i in range(50)]
        call = trend.classify(fall + [fall[-1] * 1.006 ** i for i in range(1, 13)])
        self.assertEqual(call["label"], "bearish")
        self.assertTrue(call["pullback"])

    def test_both_halves_are_needed(self):
        # Down over ten bars but still above the 20-bar average: not tagged.
        closes = [100.0] * 9 + [110.0] * 10 + [109.0]
        self.assertFalse(trend.pullback(closes, 1))
        self.assertTrue(trend.pullback(closes + [90.0], 1))

    def test_neutral_and_short_windows_are_never_tagged(self):
        self.assertFalse(trend.pullback(self.FADE, 0))
        self.assertFalse(trend.pullback(self.FADE[-19:], 1))
        for seed in range(40):
            call = trend.classify(walk(63, seed=seed))
            if call["label"] == "neutral":
                self.assertFalse(call["pullback"])

    def test_the_tag_never_changes_the_label(self):
        for seed in range(60):
            closes = walk(63, drift=0.004, seed=seed)
            call = trend.classify(closes)
            sign = {"bullish": 1, "bearish": -1}.get(call["label"], 0)
            self.assertEqual(call["pullback"], trend.pullback(closes, sign))

    def test_the_row_carries_the_badges_tag(self):
        import onset
        stamps = [1750000000 + 86400 * i for i in range(len(self.FADE))]
        run = onset.onset(stamps, self.FADE, [0.0] * len(self.FADE))
        self.assertIsNotNone(run)
        self.assertTrue(run["pullback"])


class HorizonTests(unittest.TestCase):
    """Version 6: the score bands mean the same on every chart span."""

    def test_score_and_bands_do_not_depend_on_window_length(self):
        with mock.patch.object(trend, "_stats", return_value=(None, 2.5)), \
             mock.patch.object(trend, "_regr2", return_value=(None, None)), \
             mock.patch.object(trend, "_effr", return_value=None), \
             mock.patch.object(trend, "_rng", return_value=None):
            for n in (20, 63, 252, 504, 1260):
                with self.subTest(bars=n):
                    closes = [100.0] * n
                    score, t, _, _ = trend._evaluate(closes)
                    self.assertAlmostEqual(
                        score, math.tanh(2.5 / math.sqrt(trend.SCORE_RETURNS)))
                    self.assertEqual(trend.classify(closes)["label"], "bullish")

    def test_a_long_window_with_modest_drift_earns_a_label(self):
        rng = random.Random(11)
        closes = [100.0]
        for _ in range(1259):
            closes.append(closes[-1] * math.exp(0.001 + rng.gauss(0, 0.01)))
        call = trend.classify(closes)
        self.assertEqual(call["label"], "bullish")
        self.assertGreaterEqual(call["score"], trend.ENTER_SCORE)
        self.assertLess(call["score"], 1.0)
        # The old window-scaled denominator gave this same t a score near 0.10.
        self.assertLess(math.tanh(call["significance"] / math.sqrt(1259)),
                        trend.ENTER_SCORE)

    def test_a_long_random_walk_stays_neutral(self):
        rng = random.Random(5)
        closes = [100.0]
        for _ in range(1259):
            closes.append(closes[-1] * math.exp(rng.gauss(0, 0.01)))
        self.assertEqual(trend.classify(closes)["label"], "neutral")


class RealTimeTests(unittest.TestCase):
    """Fix 8: the live bar is named, and a stale copy never claims live."""

    def test_a_forming_binance_bar_reads_live_unless_from_disk(self):
        data = {"points": [{"t": 1, "c": 1.0}], "liveLastBar": True}
        self.assertEqual(server.last_bar_basis(data), "live")
        self.assertEqual(server.last_bar_basis(dict(data, cached=True)), "close")


if __name__ == "__main__":
    unittest.main()
