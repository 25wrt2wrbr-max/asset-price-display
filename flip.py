"""Flip prices: where the newest price would have to be for the label to change.

The chart's badge is `trend.classify` on the drawn closes. This module asks the
same function one question more: if the newest close were x instead, what
label would the window carry? Only the newest close moves; every older bar
stays as drawn, so the answer does not drift while a live price ticks.

* A bullish window gets one level below the price (where it stops being
  bullish), a bearish one a level above, a neutral one up to two (up to
  bullish, down to bearish).
* A level is searched within `REACH` of the newest close (half to double).
  None when the label stays the same across the whole span.
* It is a reading of the classifier, not a second classifier and not a
  forecast (invariant 1).
"""

import math
from functools import lru_cache

import trend

REACH = 2.0          # search from close / REACH up to close * REACH
STEPS = 48           # bisection steps; far finer than any price tick
PACE = 0.5            # `gradual`: share of the usual daily move, each day
NEAR_T = 1.3          # `nearby`: least drift t worth a search
NEAR_STEPS = (0.005, 0.01, 0.015, 0.02, 0.03, 0.04, 0.055, 0.075, 0.1, 0.13, 0.17, 0.22)
GRID_STEPS = 96      # coarse geometric scan when the close is outside `base`


def _label(head, x, read=None):
    closes = head + [x]
    if read is not None:
        return read(closes)
    return trend.classify(closes)["label"]


def _edge(head, last, base, far, read=None):
    """The level nearest `last` where the label leaves `base`, toward `far`.

    Bisection between the newest close (label `base`) and `far`. Returns
    {"price", "to"} with the first price past the edge, or None when `far`
    still reads `base`.
    """
    to = _label(head, far, read)
    if to == base:
        return None
    near = last
    for _ in range(STEPS):
        mid = (near * far) ** 0.5          # geometric: prices are log-scaled
        got = _label(head, mid, read)
        if got == base:
            near = mid
        else:
            far, to = mid, got
        if abs(far - near) <= abs(last) * 2e-5:
            break
    return {"price": far, "to": to}


def flips(closes, read=None):
    """{"label", "down", "up"} for the drawn closes, oldest first.

    `down` / `up` are {"price", "to"} or None. None for the whole answer when
    the series is too short (under 4 closes) or not usable.
    """
    try:
        closes = [float(c) for c in closes]
    except (TypeError, ValueError):
        return None
    if len(closes) < 4 or any(not c > 0 for c in closes):
        return None
    head, last = closes[:-1], closes[-1]
    base = read(closes) if read is not None else trend.classify(closes)["label"]
    down = up = None
    if base in ("bullish", "neutral"):
        down = _edge(head, last, base, last / REACH, read)
    if base in ("bearish", "neutral"):
        up = _edge(head, last, base, last * REACH, read)
    return {"label": base, "down": down, "up": up}


def stop_level(closes, base, read=None):
    """Where the newest close leaves a label `base` for neutral (or beyond).

    The trailing neutral stop (notify.py / static/alarms.js) asks this even
    when the newest close has already left `base`: the boundary is still the
    stop level for that bar. Returns the first price past the edge within
    REACH of the newest close, or None when no edge sits there.
    """
    try:
        closes = [float(c) for c in closes]
    except (TypeError, ValueError):
        return None
    if len(closes) < 4 or any(not c > 0 for c in closes) or base not in ("bullish", "bearish"):
        return None
    head, last = closes[:-1], closes[-1]
    if _label(head, last, read) == base:
        # The newest close still carries the label: use it as the base-side
        # anchor so a non-monotonic classifier cannot hide an edge near it.
        near, far = last, (last / REACH if base == "bullish" else last * REACH)
        if _label(head, far, read) == base:
            return None
    else:
        # Already outside `base`: look for the nearest edge inside the reach
        # on a geometric grid, then bisect it. The classifier is not guaranteed
        # to be monotonic in a single changed close.
        lo, hi = last / REACH, last * REACH
        grid = [lo * (hi / lo) ** (k / GRID_STEPS)
                for k in range(GRID_STEPS + 1)]
        grid.append(last)
        grid.sort()
        points = []
        for x in grid:
            if not points or x != points[-1][0]:
                points.append((x, _label(head, x, read)))
        best = None
        for (x0, l0), (x1, l1) in zip(points, points[1:]):
            if (l0 == base) == (l1 == base):
                continue
            tie = abs((x0 + x1) / 2 - last)
            if best is None or tie < best[0]:
                near, far = (x0, x1) if l0 == base else (x1, x0)
                best = (tie, near, far)
        if best is None:
            return None
        near, far = best[1], best[2]
    for _ in range(STEPS):
        mid = (near * far) ** 0.5
        if _label(head, mid, read) == base:
            near = mid
        else:
            far = mid
        if abs(far - near) <= abs(last) * 2e-5:
            break
    return far


def nearby(closes, call):
    """The shared classifier's level close to a neutral newest price.

    `flips` tries the far end only, and there one huge jump reads neutral
    again, so a level near the price can be missed. This walks outward over
    `NEAR_STEPS` on the side the score points and refines the first hit. Only
    a window already near a label has one: under `NEAR_T`, 1 in 411 did
    (2027-01-01). Same shape as `reversal.ahead`."""
    call = call or {}
    score, drift = call.get("score") or 0, call.get("significance") or 0
    if call.get("label") != "neutral" or abs(drift) < NEAR_T or len(closes) < 4:
        return {}
    return dict(_nearby(tuple(float(c) for c in closes), 1 if score > 0 else -1))


@lru_cache(maxsize=256)
def _nearby(closes, sign):
    if any(not c > 0 for c in closes):
        return ()
    want, side = ("bullish", "up") if sign > 0 else ("bearish", "down")
    head, last = list(closes[:-1]), closes[-1]
    near = last
    for step in NEAR_STEPS:
        far = last * (1 + sign * step)
        if _label(head, far) != want:
            near = far
            continue
        while abs(far - near) > last * 5e-4:
            mid = (near * far) ** 0.5
            if _label(head, mid) == want:
                far = mid
            else:
                near = mid
        return ((want, {"price": far, "side": side, "closes": 1}),)
    return ()


def gradual(closes, call):
    """Prices for the labels no single close can reach, from a steady move.

    The price moves each day by `PACE` of the series' own mean absolute return,
    the window rolling with it, until the shared classifier turns. {"price",
    "side", "closes": 1, "days"} for each other label, or None in a flat
    series. On 88 past currency turns this price sat about 1.5% (median) from
    the real one; half the usual pace had the least bias of 0.25, 0.5 and 1
    (2027-01-01). An estimate, never a forecast."""
    label = (call or {}).get("label")
    if label not in ("bullish", "neutral", "bearish") or len(closes) < 4:
        return {}
    return {want: dict(level) if level else None
            for want, level in _gradual(tuple(float(c) for c in closes), label)}


@lru_cache(maxsize=256)
def _gradual(closes, label):
    if any(not c > 0 for c in closes):
        return ()
    n, last = len(closes), closes[-1]
    pace = PACE * sum(abs(math.log(b / a)) for a, b in zip(closes, closes[1:])) / (n - 1)
    out = []
    for want in ("bullish", "neutral", "bearish"):
        if want == label:
            continue
        up = want == "bullish" or label == "bearish"
        step = pace if up else -pace

        def turned(days):
            path = [last * math.exp(step * k) for k in range(1, days + 1)]
            window = (list(closes) + path)[-n:]
            if want != "neutral":
                # The entry bar alone: `classify` also walks the hold band,
                # eleven readings in place of one, slow on years of bars.
                score, drift, _raw, _r2 = trend._evaluate(window)
                return trend._zone(score, drift) == (2 if want == "bullish" else -2)
            got = _label(window[:-1], window[-1])
            return got != label

        lo, hi = 0, 1
        while pace and hi < n and not turned(hi):
            lo, hi = hi, min(n, hi * 2)
        if not pace or not turned(hi):
            out.append((want, None))
            continue
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if turned(mid):
                hi = mid
            else:
                lo = mid
        out.append((want, {"price": last * math.exp(step * hi), "side": "up" if up else "down",
                           "closes": 1, "days": hi}))
    return tuple(out)


def levels(flip, call, ahead=None):
    """Where each of the three labels sits: {"bullish", "neutral", "bearish"}.

    The label the chart has now is {"now": True}. Another is {"price", "side",
    "closes"}: closes at or past `price` (`side` "up": or higher) for `closes`
    days turn the label. None when no price does. The flip levels come first,
    so a pill, its line and its alarm bell show one number; `ahead` is
    `reversal.ahead`, for a label one close cannot reach."""
    label = (call or {}).get("label")
    if label not in ("bullish", "neutral", "bearish"):
        return None
    out = {"bullish": None, "neutral": None, "bearish": None}
    out[label] = {"now": True}
    edges = [(side, (flip or {}).get(side)) for side in ("down", "up")]
    for side, edge in edges:
        if edge and out.get(edge["to"]) is None:
            out[edge["to"]] = {"price": edge["price"], "side": side, "closes": 1}
    for name, level in (ahead or {}).items():
        if out[name] is None and level:
            out[name] = dict(level)
    # Neutral lies between the other two, so the far label cannot come first.
    neutral = out["neutral"]
    if neutral and "price" in neutral:
        far = out["bearish" if label == "bullish" else "bullish"]
        if far and "price" in far:
            far["price"] = (min if label == "bullish" else max)(far["price"], neutral["price"])
    return out


def levels_for_bond(found):
    """`levels` read as a bond price: a rising yield is the bearish side."""
    if not found:
        return found
    return {"bullish": found["bearish"], "neutral": found["neutral"], "bearish": found["bullish"]}


_SWAP = {"bullish": "bearish", "bearish": "bullish"}


def for_bond(flip):
    """The same levels with the targets read as a bond price (see tv.bond_price_call)."""
    if not flip:
        return flip
    out = dict(flip)
    out["label"] = _SWAP.get(flip["label"], flip["label"])
    for side in ("down", "up"):
        if flip.get(side):
            out[side] = dict(flip[side], to=_SWAP.get(flip[side]["to"], flip[side]["to"]))
    return out
