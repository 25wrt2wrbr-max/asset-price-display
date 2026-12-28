"""Recent higher highs and higher lows in completed daily bars."""

import math
import time
from datetime import datetime
from statistics import median
from zoneinfo import ZoneInfo

import onset
import reversal
import trend

SWING_RADIUS = 2
RECENT_BARS = 15
LOOKBACK_BARS = 40
SCAN_VERSION = 3


def daily_ranges(stamps, quote, kept=None):
    """Keep recent Yahoo ranges aligned by their original session stamp."""
    stamps = list(stamps or [])
    highs = quote.get("high") or []
    lows = quote.get("low") or []
    closes = quote.get("close") or []
    keep_set = None if kept is None else set(kept)
    start = max(0, len(stamps) - LOOKBACK_BARS)
    out = []
    for i in range(start, len(stamps)):
        stamp = stamps[i]
        if keep_set is not None:
            if int(stamp) not in keep_set:
                continue
        else:
            close = closes[i] if i < len(closes) else None
            if close is None:
                continue
        high = highs[i] if i < len(highs) else None
        low = lows[i] if i < len(lows) else None
        if high is not None and low is not None:
            out.append([stamp, high, low])
    return out


def rising_swings(stamps, closes, *, cutoff=None, zone=None):
    """Find rising swings when only daily closes are available."""
    return _rising_ranges(zip(stamps, closes, closes), cutoff=cutoff, zone=zone)


def _advancing_close(closes, index, noise):
    early, previous, latest = closes[index - 2:index + 1]
    return all(close is not None and math.isfinite(close) and close > 0
               for close in (early, previous, latest)) and (
        latest > max(early, previous) and latest - early >= noise)


def _rising_ranges(ranges, *, cutoff=None, zone=None, breakout=False, closes_by_stamp=None):
    """Require advancing swing pairs and follow-through in completed closes."""
    try:
        completed = [(stamp, high, low) for stamp, high, low in ranges
                     if cutoff is None or stamp < cutoff][-LOOKBACK_BARS:]
    except (TypeError, ValueError):
        return None
    if len(completed) < 3:
        return None
    normalized = []
    for stamp, high, low in completed:
        if high is None or low is None:
            return None
        try:
            h, l = float(high), float(low)
        except (TypeError, ValueError):
            return None
        if not (math.isfinite(h) and math.isfinite(l) and 0 < l <= h):
            return None
        normalized.append((stamp, h, l))
    completed = normalized
    if closes_by_stamp is None:
        closes = [high if high == low else None for _, high, low in completed]
    else:
        session_stamps = [stamp for stamp in closes_by_stamp if stamp >= completed[0][0]
                          and (cutoff is None or stamp < cutoff)]
        if session_stamps != [stamp for stamp, _, _ in completed]:
            return None
        closes = [closes_by_stamp[stamp] for stamp in session_stamps]
    try:
        closes = [None if close is None else float(close) for close in closes]
    except (TypeError, ValueError):
        return None
    # The typical true range includes gaps and gives every market its own noise
    # scale. On close-only data it is the median absolute daily close change.
    moves = [max(high, previous) - min(low, previous)
             for (_, high, low), previous in zip(completed[1:], closes)
             if previous is not None and math.isfinite(previous) and previous > 0
             and math.isfinite(high) and math.isfinite(low) and 0 < low <= high]
    noise = median(moves) if moves else 0
    if not noise or not _advancing_close(closes, len(closes) - 1, noise):
        return None

    highs, lows = [], []
    for i in range(SWING_RADIUS, len(completed) - SWING_RADIUS):
        window = completed[i - SWING_RADIUS:i + SWING_RADIUS + 1]
        if not all(math.isfinite(low) and math.isfinite(high) and 0 < low <= high
                   for _, high, low in window):
            continue
        _, high, low = window.pop(SWING_RADIUS)
        if high > max(row[1] for row in window):
            highs.append((i, high))
        if low < min(row[2] for row in window):
            lows.append((i, low))
    if not highs or len(lows) < 2:
        return None
    first_recent = len(completed) - RECENT_BARS
    low_idx, latest_low = lows[-1]
    previous_low_idx, previous_low = lows[-2]
    if low_idx < first_recent or latest_low - previous_low < noise / 2:
        return None
    if any(low < latest_low for _, _, low in completed[low_idx + 1:]):
        return None

    high_pair = highs[-2:]
    stage = "Confirmed"
    if len(high_pair) == 2 and high_pair[-1][0] >= first_recent \
            and high_pair[-1][1] - high_pair[0][1] >= noise / 2:
        confirmation = max(high_pair[-1][0], low_idx) + SWING_RADIUS
    elif breakout:
        prior = next(((i, high) for i, high in reversed(highs) if i < low_idx), None)
        if prior is None or closes[-1] <= prior[1]:
            return None
        breaks = [(i, high) for i, (_, high, _) in enumerate(completed) if i > low_idx
                  and closes[i] is not None and closes[i] > prior[1]]
        if not breaks:
            return None
        high_pair = [prior, max(breaks, key=lambda item: item[1])]
        confirmation = max(breaks[0][0], low_idx + SWING_RADIUS)
        stage = "Breakout"
    else:
        return None
    (old_high_idx, old_high), (new_high_idx, new_high) = high_pair
    if max(old_high_idx, previous_low_idx) >= min(new_high_idx, low_idx) \
            or new_high_idx == low_idx or new_high - old_high < noise / 2:
        return None
    # The recovery should reach at least halfway from the higher low back
    # toward prior resistance. Distant intraday highs alone do not qualify.
    floor = latest_low + (old_high - latest_low) / 2
    if closes[-1] < floor:
        return None
    first_match = next(
        (i for i in range(confirmation, len(closes) - 1)
         if _advancing_close(closes, i, noise) and closes[i] >= floor
         and (stage != "Breakout" or closes[i] > old_high)),
        len(closes) - 1,
    )
    stamp = completed[first_match][0]
    return {
        "patternSince": (datetime.fromtimestamp(stamp, ZoneInfo(zone)).date().isoformat()
                         if zone else time.strftime("%Y-%m-%d", time.gmtime(stamp))),
        "swingHigh": [high for _, high in high_pair],
        "swingLow": [previous_low, latest_low],
        "patternStage": stage,
    }


def price_row(stamps, closes, volumes, market, symbol, ticker, name, currency,
              *, cutoff=None, months=None, regular_close=None, zone=None, ranges=None,
              **fields):
    """Add the chart's usual badge to a match, independently of eligibility."""
    swing_stamps, swing_closes = stamps, closes
    if regular_close:
        stamp, close = regular_close
        # Ignore synthetic prints newer than the last source bar.
        end = stamps.index(stamp) + 1 if stamp in stamps else len(stamps)
        swing_stamps, swing_closes = stamps[:end], closes[:end]
        if swing_stamps and swing_stamps[-1] == stamp:
            if close is None:
                cutoff = stamp if cutoff is None else min(cutoff, stamp)
            else:
                swing_closes = [*swing_closes[:-1], close]
    try:
        if ranges:
            pattern = _rising_ranges(
                ranges, cutoff=cutoff, zone=zone, breakout=True,
                closes_by_stamp=dict(zip(swing_stamps, swing_closes)))
        else:
            pattern = rising_swings(swing_stamps, swing_closes, cutoff=cutoff, zone=zone)
    except (TypeError, ValueError, ArithmeticError):
        pattern = None
    if pattern is None:
        return None
    indices = onset.window_now(stamps, len(stamps) - 1, months=months)
    window = [closes[i] for i in indices]
    try:
        badge = trend.classify(window, [volumes[i] for i in indices])
        badge = reversal.apply(badge, stamps, closes, symbol, "3mo")
        badge = onset.decorate(badge, stamps, closes, volumes, months=months)
    except (TypeError, ValueError, IndexError, ArithmeticError):
        badge = {}
    return {
        **pattern, "market": market, "symbol": symbol, "chartSymbol": symbol,
        "ticker": ticker, "name": name, "currency": currency, "chartable": True,
        "direction": badge.get("label"), "lean": badge.get("lean"),
        "progress": badge.get("progress"), "pullback": badge.get("pullback"),
        "patternBasis": "Daily highs and lows" if ranges else "Daily closes",
        "price": closes[-1], "last": stamps[-1],
        **fields,
    }
