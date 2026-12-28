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

import trend

REACH = 2.0          # search from close / REACH up to close * REACH
STEPS = 48           # bisection steps; far finer than any price tick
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
