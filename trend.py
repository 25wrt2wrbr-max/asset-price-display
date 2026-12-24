#!/usr/bin/env python3
"""Classify a price series as bullish, bearish or neutral.

The badge on a chart is this module's verdict over exactly the bars the chart
draws -- all of them, however many there are (a crypto chart's 92 daily bars,
a thin PSE name's 38, a fund's 65). Volume is accepted for API compatibility
but does not vote. The badge describes the drawn window's directional evidence.
The score is not a probability or a forecast.

Version 6 (2026-12-24)
----------------------
The classifier derives its decision from one signal: drift measured in the
series' own volatility units. A Bartlett HAC standard error adjusts for signed
return correlations through a sample-size-based cap, including correlations
after a weak lag. The estimate cannot give more evidence than independent
returns would give.

The score is `tanh(t / sqrt(SCORE_RETURNS))`, with a fixed 62-return reference
(the return count of the validated 63-bar three-month chart); the other
measurements are diagnostics only. Dividing by the drawn window's own return
count made the fixed score gate horizon-dependent: a five-year chart needed
|t| ≈ 9.03 to reach ±0.25, while a one-month chart needed only ≈ 1.17. Against
the fixed reference, ±0.25 and ±0.15 keep the same meaning on 1mo, 1yr, 2y and
5y charts; the HAC t-statistic and its small-sample correction still adapt to
the supplied series. The regression diagnostic is also normalized by realized
volatility, replacing the old fixed percentage-move scale. No ticker-specific
settings, external training, or asset-class assumptions are used. The score is
not a probability and the label is not a forecast.

Entry and hold bands still require both score and statistical evidence. A hold
label is recovered from the same series' recent prefixes, so the call remains
a pure function of the drawn bars. Short series use a Student-t small-sample
correction; fewer than three returns cannot carry a drift test.

The full window counts. The oldest returns phase in through `_ramp`, and
active, directional moves reduce older weights faster than back-and-forth moves.
The newest price may be live or extended-hours data. `agreement` reports
diagnostic signal direction; it does not filter the verdict.

Standard library only. Arrays are usually 60-260 points; the hold band costs
`HOLD_BARS + 1` evaluations.
"""

from __future__ import annotations

import math

# The bar count a chart falls back to when its window holds fewer than two
# bars (`onset.window`, `pse.chart`). Not a scoring threshold any more.
MIN_BARS = 50

# Below this many bars a walk's tested window is the data floor (`onset`'s
# censoring rule): too short to carry a judgement that is about the asset
# rather than about how little history there is.
MIN_RETURNS = 10

# The fewest log returns a drift t-statistic can be measured over.
MIN_RETURNS_T = 3

# Retained for API compatibility; diagnostics do not vote.
WEIGHTS = {
    "momentum": 0.40,
    "trend": 0.25,
    "efficiency": 0.20,
    "range": 0.15,
}

# Fixed reference for the score denominator: the 62 returns of the validated
# 63-bar three-month chart. The HAC t already carries the window's own
# volatility and autocorrelation; dividing it by sqrt(window returns) as well
# made the fixed ±0.25 / ±0.15 gates unreachable on 1yr, 2y and 5y charts.
# See "Version 6" above.
SCORE_RETURNS = 62

# The two bands (see "Fix 1" and "Fix 4").
ENTER_SCORE = 0.25
ENTER_T = 1.96
HOLD_SCORE = 0.15
HOLD_T = 1.00
HOLD_BARS = 10

# Kept under its old name: the score a directional call starts at.
CALL_THRESHOLD = ENTER_SCORE
STRONG_THRESHOLD = 0.45

# A label whose last two weeks ran against it is tagged, never changed (see
# `pullback`): the newest close against the one PULLBACK_BARS bars ago, and
# against the mean of the last PULLBACK_AVG closes.
PULLBACK_BARS = 10
PULLBACK_AVG = 20

# The share of the window, oldest first, that phases in (see "Fix 5").
FADE_IN = 0.25

# Normal quantiles the t correction is built on.
_Z95 = 1.6448536269514722
_Z975 = 1.959963984540054


def _clamp(x: float, lo: float = -1.0, hi: float = 1.0) -> float:
    return lo if x < lo else hi if x > hi else x


def _tcrit(df: int, z: float) -> float:
    """Student-t quantile for `df` degrees of freedom (Cornish-Fisher).

    Accurate to ~1e-3 from df=3 up, which is far finer than the bands. Used
    as the small-sample penalty: a t measured over few bars is scaled by
    z / t_df so it is read against the critical value it actually faces.
    """
    g1 = (z ** 3 + z) / 4.0
    g2 = (5 * z ** 5 + 16 * z ** 3 + 3 * z) / 96.0
    g3 = (3 * z ** 7 + 19 * z ** 5 + 17 * z ** 3 - 15 * z) / 384.0
    return z + g1 / df + g2 / df ** 2 + g3 / df ** 3


def _ramp(m: int) -> list[float]:
    """Weights for `m` returns, oldest first: a linear fade-in, then 1.0."""
    k = max(1, int(round(m * FADE_IN)))
    return [min(1.0, (i + 1) / (k + 1)) for i in range(m)]


def _drift_weights(returns):
    """Fade older returns by subsequent activity and local path efficiency."""
    m = len(returns)
    if not m:
        return []
    typical_move = sum(abs(r) for r in returns) / m
    weights = _ramp(m)
    if not typical_move:
        return weights
    span = max(2, math.isqrt(m))
    decay = math.log(2.0) / m
    activity = 0.0
    for i in range(m - 1, -1, -1):
        weights[i] *= math.exp(-decay * activity)
        # Use only moves through this bar. A single print has no rhythm.
        recent = returns[max(0, i + 1 - span):i + 1]
        path = sum(map(abs, recent))
        efficiency = abs(sum(recent)) / path if path and i else 0.5
        speed = 0.5 + efficiency
        activity += min(3.0, speed * abs(returns[i]) / typical_move)
    return weights


# ---------------------------------------------------------------- components

def _stats(closes):
    """Momentum component and drift t-statistic: (momentum, t).

    The standard error uses a Bartlett taper across the observed signed
    autocovariances. No individual lag decides whether later lags count.

    A series whose returns do not vary (sigma under 1e-9 -- dead flat, or a
    perfectly steady payer) has no standard error to divide by: momentum
    sits out as no measurement, and t is +/-inf when every return points the
    same way (a steady rise is not in doubt) or 0.0 when the series is flat.
    """
    m = len(closes) - 1
    if m < MIN_RETURNS_T:
        return None, None
    lr = [math.log(closes[i] / closes[i - 1]) for i in range(1, m + 1)]
    mu = sum(lr) / m
    residuals = [r - mu for r in lr]
    var = sum(r * r for r in residuals) / (m - 1)
    sigma = math.sqrt(var)
    if sigma <= 1e-9:
        if all(r > 1e-12 for r in lr):
            return None, math.inf
        if all(r < -1e-12 for r in lr):
            return None, -math.inf
        return None, 0.0
    w = _drift_weights(lr)
    max_lag = min(m - 1, math.isqrt(m))
    base_variance = var * sum(x * x for x in w)
    variance_sum = base_variance
    for lag in range(1, max_lag + 1):
        cov = sum(residuals[i] * residuals[i - lag]
                  for i in range(lag, m)) / (m - 1)
        bartlett = 1.0 - lag / (max_lag + 1.0)
        weight_products = sum(w[i] * w[i - lag] for i in range(lag, m))
        variance_sum += 2.0 * bartlett * cov * weight_products
    variance_sum = max(variance_sum, base_variance)
    z = sum(wi * r for wi, r in zip(w, lr)) / math.sqrt(variance_sum)
    t = z * _Z95 / _tcrit(m - 1, _Z95)
    return _clamp(t / 3.0), t


def _regr2(closes):
    """Weighted regression scaled by this series' own realized volatility."""
    n = len(closes)
    if n < 3:
        return None, None
    w = _ramp(n - 1)
    pw = [w[0] * 0.5] + w
    y = [math.log(c) for c in closes]
    tw = sum(pw)
    mx = sum(p * i for i, p in enumerate(pw)) / tw
    my = sum(p * v for p, v in zip(pw, y)) / tw
    sxx = sxy = syy = 0.0
    for i, (p, v) in enumerate(zip(pw, y)):
        dx, dy = i - mx, v - my
        sxx += p * dx * dx
        sxy += p * dx * dy
        syy += p * dy * dy
    if sxx <= 0 or syy <= 1e-18:
        return None, None
    r2 = (sxy * sxy) / (sxx * syy)
    slope = sxy / sxx
    returns = [math.log(closes[i] / closes[i - 1]) for i in range(1, n)]
    mean = sum(returns) / len(returns)
    vol = math.sqrt(sum((r - mean) ** 2 for r in returns)
                    / max(1, len(returns) - 1))
    scaled_move = (slope * (n - 1) / (vol * math.sqrt(n - 1))
                   if vol > 1e-9 else math.copysign(math.inf, slope))
    return math.tanh(scaled_move) * r2, r2


def _effr(closes):
    """Weighted efficiency ratio: weighted net log move / weighted path."""
    m = len(closes) - 1
    if m < 1:
        return None
    w = _ramp(m)
    lr = [math.log(closes[i] / closes[i - 1]) for i in range(1, m + 1)]
    path = sum(wi * abs(r) for wi, r in zip(w, lr))
    if path <= 1e-12:
        return None
    return _clamp(sum(wi * r for wi, r in zip(w, lr)) / path)


def _rng(closes):
    """Last close's position in the window's [low, high], as [-1, +1].

    None for a dead-flat window, which has no range to sit in.
    """
    lo, hi = min(closes), max(closes)
    if hi <= lo:
        return None
    return ((closes[-1] - lo) / (hi - lo) - 0.5) * 2.0


# ------------------------------------------------------------------- scoring

def _evaluate(closes):
    """One window's components, score and drift t (no label, no history)."""
    momentum, t = _stats(closes)
    trend, r2 = _regr2(closes)
    efficiency = _effr(closes)
    rng = _rng(closes)
    raw = {"momentum": momentum, "trend": trend,
           "efficiency": efficiency, "range": rng}
    # One decision signal: drift measured in this series' own volatility units,
    # on the fixed three-month reference scale so the bands mean the same on
    # every chart span. Diagnostics remain visible; fixed weights no longer vote.
    score = (math.copysign(1.0, t) if t is not None and math.isinf(t)
             else math.tanh(t / math.sqrt(SCORE_RETURNS)) if t is not None else 0.0)
    return _clamp(score), t, raw, r2


def _zone(score, t):
    """+2/-2 entry, +1/-1 hold band, 0 neither."""
    if t is None:
        return 0
    if score >= ENTER_SCORE and t >= ENTER_T:
        return 2
    if score <= -ENTER_SCORE and t <= -ENTER_T:
        return -2
    if score >= HOLD_SCORE and t >= HOLD_T:
        return 1
    if score <= -HOLD_SCORE and t <= -HOLD_T:
        return -1
    return 0


def progress(score, t) -> float:
    """How far a window has come toward entering a label, as a share of the bar.

    The smaller of score / ENTER_SCORE and |t| / ENTER_T, taken on the side the
    score points, so 1.0 means both halves of the entry bar are met. Used to
    rank leaning windows; it is not a probability.
    """
    if t is None or not score:
        return 0.0
    side = 1 if score > 0 else -1
    t_part = 1.0 if math.isinf(t) and t * side > 0 else max(0.0, t * side / ENTER_T)
    return round(min(score * side / ENTER_SCORE, t_part), 4)


def pullback(closes, sign) -> bool:
    """True when a labelled window's newest bars ran against its label.

    Both must hold, on the label's side (`sign` +1 bullish, -1 bearish): the
    newest close is past the close `PULLBACK_BARS` bars ago the wrong way, and
    on the wrong side of the mean of the last `PULLBACK_AVG` closes. A tag
    beside the label ("Bullish, pulling back" / "Bearish, bouncing"), read from
    the drawn bars only; it never earns, removes or delays a label. Measured
    2026-11-16 on the saved history (74 instruments, 179,183 windows): true on
    21% of labelled windows. False for a neutral window or one too short.
    """
    n = len(closes)
    if not sign or n < max(PULLBACK_BARS + 1, PULLBACK_AVG):
        return False
    last = closes[-1]
    total = 0.0
    for c in closes[n - PULLBACK_AVG:]:
        total += c
    return ((last - closes[n - 1 - PULLBACK_BARS]) * sign < 0
            and (last - total / PULLBACK_AVG) * sign < 0)


def classify(closes, volumes=None):
    """Score a daily close series; the whole series is the window.

    `closes` is oldest-first. `volumes` is accepted for compatibility and
    never votes. Returns {"label", "score", "confidence", "bars",
    "agreement", "significance", "held", "components"}:

    * `label`        bullish / bearish / neutral (see the bands above).
    * `score`        volatility-scaled drift strength over the window, [-1, 1].
    * `significance` the drift t-statistic after sample-size and adaptive
                     autocorrelation corrections (None under 3 returns).
    * `held`         True when the label stands on the hold band: it entered
                     within the last `HOLD_BARS` bars and has not left it.
    * `confidence`   strong / moderate / holding for a label; weak / flat
                     for neutral.
    * `lean`         for a neutral window only: "bullish" / "bearish" when the
                     latest window sits in that side's hold band (it would
                     keep a label there but has not earned one), else None.
                     A reading of the same zone, never a label.
    * `progress`     the share of the entry bar met on the score's side
                     (see `progress`); 1.0 or more for an entered window.
    * `pullback`     True when a labelled window's last two weeks ran against
                     the label (see `pullback`). A tag; never changes it.

    Raises ValueError only for unusable input -- an empty series or a
    non-positive price.
    """
    closes = [float(c) for c in closes]
    n = len(closes)
    if not n:
        raise ValueError("No closes to classify.")
    if any(not c > 0 for c in closes):
        raise ValueError("Prices must be positive.")

    score, t, raw, r2 = _evaluate(closes)
    zone_now = _zone(score, t)

    label_sign = 0
    held = False
    if abs(zone_now) == 2:
        label_sign = zone_now // 2
    elif zone_now != 0:
        # Walk back through the series as it stood 1..HOLD_BARS bars ago,
        # while every bar stays on this side, looking for one that entered.
        side = 1 if zone_now > 0 else -1
        for back in range(1, HOLD_BARS + 1):
            if n - back < 2:
                break
            s, tb, _, _ = _evaluate(closes[:n - back])
            z = _zone(s, tb)
            if z * side <= 0:
                break
            if abs(z) == 2:
                label_sign = side
                held = True
                break

    label = {1: "bullish", -1: "bearish"}.get(label_sign, "neutral")

    mag = abs(score)
    if label_sign:
        confidence = ("strong" if mag >= STRONG_THRESHOLD
                      else "moderate" if not held else "holding")
    else:
        confidence = "weak" if mag >= 0.10 else "flat"

    direction = 1 if score > 0 else -1 if score < 0 else 0
    voting = [v for v in raw.values() if v is not None and v]
    if direction and voting:
        agree = sum(1 for v in voting if (v > 0) == (direction > 0))
        agreement = f"{agree}/{len(voting)}"
    else:
        agreement = None

    components = {k: (round(float(v), 4) if v is not None else None)
                  for k, v in raw.items()}
    if r2 is not None:
        components["r2"] = round(float(r2), 4)

    if t is None:
        significance = None
    elif math.isinf(t):
        significance = 99.0 if t > 0 else -99.0
    else:
        significance = round(t, 4)

    return {
        "label": label,
        "score": round(score, 4),
        "confidence": confidence,
        "bars": n,
        "agreement": agreement,
        "significance": significance,
        "held": held,
        "lean": ({1: "bullish", -1: "bearish"}.get(zone_now)
                 if not label_sign else None),
        "progress": progress(score, t),
        "pullback": pullback(closes, label_sign),
        "components": components,
    }
