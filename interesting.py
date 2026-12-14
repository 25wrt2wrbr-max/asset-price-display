"""Recent higher highs and higher lows in completed daily bars."""

import math
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import onset
import trend

SWING_RADIUS = 2
RECENT_BARS = 15
LOOKBACK_BARS = 40
SCAN_VERSION = 2


def daily_ranges(stamps, quote):
    """Keep recent Yahoo ranges aligned by their original session stamp."""
    return [[stamp, high, low] for stamp, high, low in
            list(zip(stamps, quote.get("high") or [], quote.get("low") or []))[-LOOKBACK_BARS:]
            if high is not None and low is not None]


def rising_swings(stamps, closes, *, cutoff=None, zone=None):
    """Compare the latest two confirmed highs and the latest two lows.

    A swing must be strictly above or below both closes on either side.
    The date is when the second of the two newer swings became confirmed.
    """
    return _rising_ranges(zip(stamps, closes, closes), cutoff=cutoff, zone=zone)


def _rising_ranges(ranges, *, cutoff=None, zone=None, breakout=False):
    completed = [(stamp, high, low) for stamp, high, low in ranges
                 if cutoff is None or stamp < cutoff][-LOOKBACK_BARS:]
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
    previous_low = lows[-2][1]
    if low_idx < first_recent or latest_low <= previous_low:
        return None
    if any(low < latest_low for _, _, low in completed[low_idx + 1:]):
        return None

    high_pair = highs[-2:]
    stage = "Confirmed"
    if len(high_pair) == 2 and high_pair[-1][0] >= first_recent \
            and high_pair[-1][1] > high_pair[0][1]:
        confirmation = max(high_pair[-1][0], low_idx) + SWING_RADIUS
    elif breakout:
        prior = next(((i, high) for i, high in reversed(highs) if i < low_idx), None)
        if prior is None:
            return None
        breaks = [(i, high) for i, (_, high, _) in enumerate(completed)
                  if i > low_idx and high > prior[1]]
        if not breaks:
            return None
        high_pair = [prior, max(breaks, key=lambda item: item[1])]
        confirmation = max(breaks[0][0], low_idx + SWING_RADIUS)
        stage = "Breakout"
    else:
        return None
    stamp = completed[confirmation][0]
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
                swing_stamps, swing_closes = swing_stamps[:-1], swing_closes[:-1]
            else:
                swing_closes = [*swing_closes[:-1], close]
    if ranges:
        pattern = _rising_ranges(ranges, cutoff=cutoff, zone=zone, breakout=True)
    else:
        pattern = rising_swings(swing_stamps, swing_closes, cutoff=cutoff, zone=zone)
    if pattern is None:
        return None
    indices = onset.window_now(stamps, len(stamps) - 1, months=months)
    window = [closes[i] for i in indices]
    try:
        badge = trend.classify(window, [volumes[i] for i in indices])
        badge = onset.decorate(badge, stamps, closes, volumes, months=months)
    except (ValueError, IndexError, ArithmeticError):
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
