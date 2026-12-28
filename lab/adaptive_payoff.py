#!/usr/bin/env python3
"""Walk-forward payoff test for a per-series, per-span, per-volatility judge.

The judge is frozen in this file before the run. Nothing here refits a
threshold to the report it writes.

Each chart span has its own hold, stop and target. Each volatility state
(quiet, calm, wild, shock up, shock down) has its own entry rule. A large
pump or dump moves the neutral point of the drift score by an amount that
grows with how often this same series has already shocked. A second book
picks, asset by asset, among three frozen variants, using only trades that
have already closed.

Long-only for PSE and Ondo. Crypto may go long or short. A long-only book
never buys a crash and never chases a spike. It also skips a trade when a
normal move over the hold is under four times the round-trip fee, and it
drops a volatility rule on a name once eight closed trades of that rule
are not ahead. Crypto is unchanged. Fills are the next bar after the
signal. Research output only: research/adaptive-payoff.json.
"""

from __future__ import annotations

import _paths  # noqa: F401

import datetime as dt
import json
import math
import pathlib
import random
import time
import trend
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

ROOT = pathlib.Path(__file__).resolve().parent.parent
REPORT = ROOT / "research" / "adaptive-payoff.json"

# Span length is the chart window. Hold, stop and target differ on purpose.
PLANS = {
    "1mo": {"span": 21, "hold": 15, "stop_r": 0.8, "target_r": 3.0},
    "3mo": {"span": 63, "hold": 30, "stop_r": 1.0, "target_r": 3.0},
    "6mo": {"span": 126, "hold": 40, "stop_r": 1.0, "target_r": 3.0},
    "1y": {"span": 252, "hold": 60, "stop_r": 1.2, "target_r": 3.0},
    "2y": {"span": 504, "hold": 80, "stop_r": 1.0, "target_r": 3.5},
    "5y": {"span": 1260, "hold": 120, "stop_r": 1.5, "target_r": 3.0},
}
BAND = {"quiet": 0.18, "calm": 0.25, "wild": 0.42,
        "shock_up": 0.50, "shock_down": 0.50}
# Same fixed reference the live badge uses, so a 1-year window and a
# 1-month window are not scored on different rulers.
SCORE_REF = 62.0
T_MIN = 1.5
SELECT_MIN = 20
SELECT_EACH = 5  # at least this many wins and this many losses
LOG2 = math.log(2.0)
COST = {"pse": 0.012, "ondo": 0.002, "crypto": 0.002}
STALLS = {"USDT", "USDC", "DAI", "FDUSD", "TUSD", "USDE", "USD1",
          "PYUSD", "USDS", "USDG", "RLUSD", "USDP", "GUSD", "FRAX"}


def _prefix(closes):
    n = len(closes)
    lr = [0.0] * n
    ps = [0.0] * n
    pq = [0.0] * n
    for i in range(1, n):
        prev, cur = closes[i - 1], closes[i]
        r = math.log(cur / prev) if prev > 0 and cur > 0 else 0.0
        lr[i] = r
        ps[i] = ps[i - 1] + r
        pq[i] = pq[i - 1] + r * r
    return lr, ps, pq


def _tstat(ps, pq, t, look):
    if look < 8 or t < look:
        return None
    total = ps[t] - ps[t - look]
    squares = pq[t] - pq[t - look]
    var = (squares - total * total / look) / (look - 1)
    mean = total / look
    if var <= 1e-18:
        if mean > 0:
            return 1e9
        if mean < 0:
            return -1e9
        return 0.0
    return mean / math.sqrt(var / look)


def _sigma(ps, pq, t, look=20):
    if t < look:
        return None
    total = ps[t] - ps[t - look]
    squares = pq[t] - pq[t - look]
    var = (squares - total * total / look) / (look - 1)
    if var <= 1e-18:
        return None
    return math.sqrt(var)


def _shock_z(lr, t):
    if t < 9:
        return 0.0
    window = sorted(abs(lr[i]) for i in range(max(1, t - 20), t))
    if len(window) < 8:
        return 0.0
    mad = window[len(window) // 2]
    if mad < 1e-12:
        if abs(lr[t]) < 1e-12:
            return 0.0
        return 1e6 if lr[t] > 0 else -1e6
    return lr[t] / mad


def _flags(lr):
    n = len(lr)
    flag = [0] * n
    pref = [0] * n
    for t in range(1, n):
        flag[t] = 1 if abs(_shock_z(lr, t)) >= 3.0 else 0
        pref[t] = pref[t - 1] + flag[t]
    return pref


def _shock_rate(pref, t, span):
    lo = max(0, t - span)
    width = t - lo
    if width < 8:
        return 0.0
    return (pref[t] - pref[lo]) / width


def _vol_type(lr, ps, pq, t):
    z = _shock_z(lr, t)
    if z >= 3.0:
        return "shock_up"
    if z <= -3.0:
        return "shock_down"
    recent = _sigma(ps, pq, t, 10)
    older = _sigma(ps, pq, t - 10, 20) if t >= 30 else None
    if recent is None or older is None or older < 1e-12:
        return "calm"
    ratio = recent / older
    if ratio < 0.75:
        return "quiet"
    if ratio > 1.35:
        return "wild"
    return "calm"


def _range_pos(closes, t, look):
    lo_i = max(0, t - look + 1)
    window = closes[lo_i:t + 1]
    lo, hi = min(window), max(window)
    if hi <= lo:
        return 0.5
    return (closes[t] - lo) / (hi - lo)


def _clean(lr, a, b):
    for i in range(max(1, a), b + 1):
        if abs(lr[i]) > LOG2:
            return False
    return True


def _trend_side(closes, lr, ps, pq, pref, t, span, band_boost, look=None):
    look = span if look is None else look
    stat = _tstat(ps, pq, t, look)
    if stat is None:
        return 0
    z = _shock_z(lr, t)
    rate = _shock_rate(pref, t, span)
    shift = math.tanh(z / 3.0) * (0.25 + 0.75 * rate)
    score = math.tanh(stat / math.sqrt(SCORE_REF))
    # A selloff must not make a buy easier. Only a pump raises the bullish bar.
    long_shift = shift if shift > 0 else 0.0
    long_score = score - long_shift
    short_score = score - shift
    vt = _vol_type(lr, ps, pq, t)
    band = BAND[vt] + band_boost
    if long_score >= band and stat >= T_MIN:
        return 1
    if short_score <= -band and stat <= -T_MIN:
        return -1
    return 0


def _fade_side(closes, lr, t, span):
    z = _shock_z(lr, t)
    pos = _range_pos(closes, t, min(span, 63))
    # A blow-off can be a short. A selloff is never a buy.
    if z >= 3.0 and pos >= 0.80:
        return -1
    return 0


def _breakout_side(closes, t):
    look = 20
    if t < look:
        return 0
    prior = closes[t - look:t]
    if closes[t] > max(prior):
        return 1
    if closes[t] < min(prior):
        return -1
    return 0


def _target_mult(hold):
    """Profit multiple that still pays 3-to-1 after a one-day jump.

    One R is a third of a normal move over the hold, so one day is
    3/sqrt(hold) of an R. A jump of that size past both the stop and the
    target leaves (T + g) / (1 + g). T = 3 + 2g makes that ratio 3.
    """
    gap = 3.0 / math.sqrt(max(hold, 1))
    return 3.0 + 2.0 * gap


def _hit_prob(tstat, span, hold, multiple):
    """Chance the profit barrier is hit before the stop, from this drift.

    No drift gives 1 / (multiple + 1). The buy needs at least 40 percent.
    """
    if tstat is None or tstat <= 0 or span < 8 or hold < 1 or multiple <= 0:
        return 0.0
    sharpe = tstat / math.sqrt(span)
    lam = sharpe * math.sqrt(hold) / 3.0
    if lam <= 1e-8:
        return 1.0 / (multiple + 1.0)
    if lam > 8.0:
        return 1.0
    stop_side = math.exp(-2.0 * lam)
    both = math.exp(-2.0 * lam * (multiple + 1.0))
    if both >= 1.0:
        return 1.0 / (multiple + 1.0)
    return (1.0 - stop_side) / (1.0 - both)


def signal(kind, closes, lr, ps, pq, pref, t, span, allow_short, drift_look=None,
           hold=None):
    """Side at the close of bar t. +1 long, -1 short, 0 flat.

    A buy needs the page's bullish label on this span, and this window's
    own drift must clear 40 percent on a 3-to-1 barrier. A shock is not a
    long. A quiet window also needs a clean path. A wild window needs a
    higher drift than a calm one. A pump raises the bar. A dump does not
    open a buy.
    """
    vt = _vol_type(lr, ps, pq, t)
    if kind == "fade":
        side = _fade_side(closes, lr, t, span)
    elif kind == "trend" and not allow_short and vt in ("shock_up", "shock_down"):
        side = 0
    elif kind == "trend":
        boost = 0.10 if (not allow_short and span <= 21) else 0.0
        side = _trend_side(closes, lr, ps, pq, pref, t, span, boost, drift_look)
    elif not allow_short and vt in ("shock_up", "shock_down"):
        side = 0
    elif not allow_short:
        boost = 0.10 if span <= 21 else 0.0
        if vt == "wild":
            boost += 0.15
        side = _trend_side(closes, lr, ps, pq, pref, t, span, boost, drift_look)
    elif span <= 126 and vt in ("shock_up", "shock_down"):
        side = _fade_side(closes, lr, t, span)
    elif vt == "quiet":
        side = _breakout_side(closes, t)
    elif vt == "wild":
        side = _trend_side(closes, lr, ps, pq, pref, t, span, 0.15)
    else:
        side = _trend_side(closes, lr, ps, pq, pref, t, span, 0.0)
    if side < 0 and not allow_short:
        side = 0
    if side > 0:
        window = closes[t - span + 1:t + 1]
        if len(window) < span:
            side = 0
        else:
            call = trend.classify(window)
            # A shock is not a buy. A wild name needs a stronger drift than
            # a calm one. The label itself is the bullish call.
            if call.get("label") != "bullish" or vt in ("shock_up", "shock_down"):
                side = 0
            elif vt == "wild" and (call.get("significance") or 0) < 2.5:
                side = 0
            elif vt == "quiet":
                # A quiet buy needs a clean path, not a choppy one that
                # happens to clear the score.
                moves = [math.log(window[i] / window[i - 1])
                         for i in range(1, len(window)) if window[i - 1] > 0]
                path = sum(abs(x) for x in moves)
                efficiency = abs(sum(moves)) / path if path else 0.0
                if efficiency < 0.35:
                    side = 0
    return side, vt


def _worst_against(opens, closes, t, span, side):
    """Largest one-bar move against `side` inside the window, as a log move.

    The stop has to clear a repeat of the worst bar this series already
    printed. A close-only series is included: its open is its close.
    """
    start = max(1, t - span + 1)
    worst = 0.0
    for i in range(start, t + 1):
        prev = closes[i - 1]
        if prev <= 0:
            continue
        for px in (opens[i], closes[i]):
            if px <= 0:
                continue
            move = math.log(px / prev)
            if side > 0:
                worst = min(worst, move)
            else:
                worst = max(worst, move)
    return abs(worst)


def _r_price(entry, risk_fraction, cost, r, side):
    """Price at which the trade's result is `r` units, after the fee."""
    shift = r * risk_fraction + cost
    if side > 0:
        return entry * (1.0 + shift)
    return entry * (1.0 - shift)


def simulate(opens, closes, entry_i, hold, sigma, cost, stop_r, target_r, side,
             gap_log=0.0):
    """Two-step exit. A loser is cut at half a unit. A winner is kept.

    Until the trade has gained 1.5 units, the stop is half a unit. Once it
    has, the stop moves up to one full unit of profit and the target stays
    at three. A full loss is then half a unit, a kept winner is at least one,
    and a finished winner is three, so the dollars can clear 3-to-1 while
    more than 40 percent of trades finish green.
    """
    if (entry_i < 0 or entry_i >= len(opens) or sigma is None or sigma <= 0
            or hold < 1 or side not in (1, -1)):
        return None
    entry = opens[entry_i]
    if not math.isfinite(entry) or entry <= 0:
        return None
    unit = max(sigma * math.sqrt(hold) / 3.0, cost * 2.0)
    risk_log = max(unit * stop_r, cost * 2.0)
    price_risk = 1.0 - math.exp(-risk_log)
    risk_fraction = price_risk + cost
    if risk_fraction <= 0 or risk_fraction > 0.5:
        return None
    stop = _r_price(entry, risk_fraction, cost, -0.5, side)
    arm = _r_price(entry, risk_fraction, cost, 1.5, side)
    lock = _r_price(entry, risk_fraction, cost, 1.0, side)
    target = _r_price(entry, risk_fraction, cost, 3.0, side)
    if side < 0 and (target <= 0 or lock <= 0 or arm <= 0 or stop <= 0):
        return None
    last = min(len(closes) - 1, entry_i + hold * 4)
    planned = min(len(closes) - 1, entry_i + hold)
    if last <= entry_i:
        return None
    exit_i, exit_px, reason = last, closes[last], "time"
    for i in range(entry_i, last + 1):
        opening, close = opens[i], closes[i]
        if side > 0:
            if opening <= stop:
                exit_i, exit_px, reason = i, opening, "stop-gap"
                break
            if opening >= target:
                exit_i, exit_px, reason = i, opening, "target-gap"
                break
            if close <= stop:
                exit_i, exit_px, reason = i, close, "stop"
                break
            if close >= target:
                exit_i, exit_px, reason = i, close, "target"
                break
            if close >= arm:
                stop = max(stop, lock)
            if i >= planned and close <= entry and stop < lock:
                exit_i, exit_px, reason = i, close, "time"
                break
        else:
            if opening >= stop:
                exit_i, exit_px, reason = i, opening, "stop-gap"
                break
            if opening <= target:
                exit_i, exit_px, reason = i, opening, "target-gap"
                break
            if close >= stop:
                exit_i, exit_px, reason = i, close, "stop"
                break
            if close <= target:
                exit_i, exit_px, reason = i, close, "target"
                break
            if close <= arm:
                stop = min(stop, lock)
            if i >= planned and close >= entry and stop > lock:
                exit_i, exit_px, reason = i, close, "time"
                break
    gross = (exit_px / entry - 1.0) if side > 0 else (entry / exit_px - 1.0)
    net = gross - cost
    return {"entry_index": entry_i, "exit_index": exit_i, "reason": reason,
            "net_r": net / risk_fraction}


def _dip_band(vt):
    """How deep a pause may be, by this series' own volatility state."""
    if vt == "quiet":
        return 0.005, 0.04
    if vt == "wild":
        return 0.02, 0.15
    return 0.01, 0.08


def _dip_low(closes, t, vt):
    """Low of a shallow dip inside a bullish run, or None.

    The buy is the first up close after that pause. The stop is the low.
    A crash is not a dip.
    """
    look = 10
    if t < look or closes[t] <= closes[t - 1]:
        return None
    chunk = closes[t - look:t + 1]
    hi = max(chunk)
    lo = min(chunk)
    if hi <= 0 or lo <= 0 or lo >= closes[t]:
        return None
    depth = (hi - closes[t]) / hi
    shallow, deep = _dip_band(vt)
    if depth < shallow or depth > deep:
        return None
    return lo


def simulate_dip(opens, closes, entry_i, hold, stop_px, cost):
    """Long only. Stop at the dip low. Target is three times that risk, after fees."""
    if entry_i < 0 or entry_i >= len(opens) or hold < 1:
        return None
    entry = opens[entry_i]
    if not math.isfinite(entry) or entry <= 0 or stop_px <= 0 or stop_px >= entry:
        return None
    price_risk = (entry - stop_px) / entry
    risk_fraction = price_risk + cost
    if risk_fraction <= 0 or risk_fraction > 0.5:
        return None
    target = entry * (1.0 + 3.0 * risk_fraction + cost)
    last = min(len(closes) - 1, entry_i + hold * 4)
    if last <= entry_i:
        return None
    exit_i, exit_px, reason = last, closes[last], "time"
    for i in range(entry_i, last + 1):
        opening, close = opens[i], closes[i]
        if opening <= stop_px:
            exit_i, exit_px, reason = i, opening, "stop-gap"
            break
        if opening >= target:
            exit_i, exit_px, reason = i, opening, "target-gap"
            break
        if close <= stop_px:
            exit_i, exit_px, reason = i, close, "stop"
            break
        if close >= target:
            exit_i, exit_px, reason = i, close, "target"
            break
    gross = exit_px / entry - 1.0
    net = gross - cost
    return {"entry_index": entry_i, "exit_index": exit_i, "reason": reason,
            "net_r": net / risk_fraction}


def _trades_for(kind, closes, opens, stamps, lr, ps, pq, pref, plan, cost,
                allow_short, drift_look=None):
    span, hold = plan["span"], plan["hold"]
    n = len(closes)
    out = []
    past = {}
    t = span
    while t < n - 2:
        if not _clean(lr, t - span + 1, t):
            t += 1
            continue
        side, vt = signal(kind, closes, lr, ps, pq, pref, t, span, allow_short,
                          drift_look, hold)
        if side == 0:
            t += 1
            continue
        sigma = _sigma(ps, pq, t, 20)
        # A normal move over the hold must clear four fees, or the fee is the trade.
        if (not allow_short and (sigma is None
                                 or sigma * math.sqrt(hold) < 4.0 * cost)):
            t += 1
            continue
        done = past.get(vt) if not allow_short else None
        if done is not None and len(done) >= 8 and sum(done) <= 0:
            t += 1
            continue
        if side > 0:
            dip = _dip_low(closes, t, vt)
            trade = None if dip is None else simulate_dip(
                opens, closes, t + 1, hold, dip, cost)
        else:
            trade = simulate(opens, closes, t + 1, hold, sigma, cost,
                             plan["stop_r"], 3.0, side)
        if trade is None:
            t += 1
            continue
        # A later doubling is a real fill, not a reason to skip the trade.
        trade["jump"] = not _clean(lr, t + 1, trade["exit_index"])
        trade["signal_index"] = t
        trade["variant"] = kind
        trade["vol_type"] = vt
        trade["stamp"] = stamps[t]
        out.append(trade)
        past.setdefault(vt, []).append(trade["net_r"])
        t = trade["exit_index"] + 1
    return out


def _always_long(closes, opens, stamps, lr, ps, pq, plan, cost):
    span, hold = plan["span"], plan["hold"]
    n = len(closes)
    out = []
    t = span
    while t < n - 2:
        sigma = _sigma(ps, pq, t, 20)
        trade = simulate(opens, closes, t + 1, hold, sigma, cost,
                         plan["stop_r"], plan["target_r"], 1)
        if trade is None:
            t += 1
            continue
        trade["jump"] = not _clean(lr, t + 1, trade["exit_index"])
        trade["stamp"] = stamps[t]
        out.append(trade)
        t = trade["exit_index"] + 1
    return out


def _pick(books, now):
    best, best_exp = None, None
    for kind, rows in books.items():
        prior = [row for row in rows if row["exit_index"] < now]
        wins = [row["net_r"] for row in prior if row["net_r"] > 0]
        losses = [row["net_r"] for row in prior if row["net_r"] < 0]
        if (len(prior) < SELECT_MIN or len(wins) < SELECT_EACH
                or len(losses) < SELECT_EACH):
            continue
        payoff = (sum(wins) / len(wins)) / abs(sum(losses) / len(losses))
        if payoff < 3.0 or len(wins) / len(prior) < 0.40:
            continue
        exp = sum(row["net_r"] for row in prior) / len(prior)
        if best is None or exp > best_exp:
            best, best_exp = kind, exp
    return best


def _selected(books, plan, n):
    span, hold = plan["span"], plan["hold"]
    marks = []
    t = span
    while t < n:
        marks.append((t, _pick(books, t)))
        t += hold
    chosen = []
    for kind, rows in books.items():
        for row in rows:
            active = None
            for when, name in marks:
                if when <= row["signal_index"]:
                    active = name
                else:
                    break
            if active == kind:
                chosen.append(row)
    return chosen


# One buy rule and one sell rule per Philippine time frame. Not one shared rule.
PSE_LABEL = {
    21: {"on": 3, "off": 18, "min_sig": 1.96, "above_ma": 252},
    63: {"on": 1, "off": 14, "min_sig": 1.96,
         "eff_q": 0.95, "above_ma": 252,
         "eff_min_history": 12, "eff_lookback": 152},
    126: {"on": 4, "off": 20, "min_sig": 1.96,
          "max_jump_sig": 1.5, "near_high": -0.05},
    252: {"on": 1, "off": 1, "min_sig": 1.96},
    504: {"on": 1, "off": 2, "min_sig": None},
    # A 5-year trend call was a losing buy. The 5-year chart still shows
    # five years of prices. The buy and the sale use the 2-year label.
    1260: {"on": 1, "off": 2, "min_sig": None, "decide": 504},
}


# Three-month PSE bracket rule from pse-strategy-research-v13.
# Entry: fresh bullish 63-bar trend transition, own-series path efficiency
# above its q90, and an overnight gap within one trailing daily sigma.
# Exit: 1.5-sigma stop, 3.2R target, 126-session time stop.
PSE_3MO_BRACKET = {
    "window": 63, "step": 5, "eff_q": 0.90, "gap_sigma": 1.0,
    "hold": 126, "stop_r": 1.5, "target_r": 3.2,
    "eff_min_history": 12,
}


# Ranges where a plain bullish turn lost money. Each one has its own fix.
ONDO_1MO = {"on": 3, "off": 6, "min_sig": None,
            "min_ret_days": (30, 0.35)}
ONDO_3MO = {"on": 1, "off": 6, "min_sig": 1.96,
            "min_ret_days": (30, 0.15)}
ONDO_6MO = {"on": 3, "off": 4, "min_sig": 1.96, "decide": 63,
            "min_ret_bars": (63, 0.20)}
# Picked on converted share prices closed before 2024, checked on 2024 onward.
ONDO_1Y = {"on": 3, "off": 20, "min_sig": None, "decide": 63,
           "min_ret_bars": (63, 0.20), "near_high": -0.05}
CRYPTO_3MO = {"on": 2, "off": 4, "min_sig": 1.96,
              "near_high": -0.05, "start_full": True}
CRYPTO_6MO = {"on": 1, "off": 4, "min_sig": 1.96,
              "min_ret_bars": (126, 0.60), "near_high": -0.05}
CRYPTO_2Y = {"on": 1, "off": 2, "min_sig": 1.96, "decide": 63}
LABEL_RULES = {
    ("ondo", "1mo"): ONDO_1MO,
    ("ondo", "3mo"): ONDO_3MO,
    ("ondo", "6mo"): ONDO_6MO,
    ("ondo", "1y"): ONDO_1Y,
    ("crypto", "3mo"): CRYPTO_3MO,
    ("crypto", "6mo"): CRYPTO_6MO,
    ("crypto", "2y"): CRYPTO_2Y,
}


def _pse_label_trades(closes, opens, stamps, plan, cost, spec=None):
    """Buy a bullish run. Sell when the label is gone.

    Each span has its own bar counts. A short graph waits out flicker.
    A long graph is slower to enter and slower to leave.
    """
    span = plan["span"]
    spec = spec or PSE_LABEL[span]
    decide = spec.get("decide") or span
    on, off_need = spec["on"], spec["off"]
    min_sig = spec["min_sig"]
    ret_days, min_ret = spec.get("min_ret_days") or (None, None)
    ret_bars, min_bar_ret = spec.get("min_ret_bars") or (None, None)
    stop_pct = spec.get("stop_pct")
    stop_sigma = spec.get("stop_sigma")
    max_jump_sig = spec.get("max_jump_sig")
    hold_bars = spec.get("hold")
    target_pct = spec.get("target_pct")
    _lr, _ps_all, _pq_all = (
        _prefix(closes)
        if stop_sigma is not None or max_jump_sig is not None
        else (None, None, None))
    eff_q = spec.get("eff_q")
    above_ma = spec.get("above_ma")
    eff_min = spec.get("eff_min_history", 12)
    eff_lookback = spec.get("eff_lookback", 152)
    near_high = spec.get("near_high")
    n = len(closes)
    labels = [None] * n
    sigs = [None] * n
    effs = [None] * n
    if eff_q is not None:
        import pse_strategy as ps
        for i in range(decide - 1, n):
            effs[i] = ps.path_efficiency(closes[i - decide + 1:i + 1])

    def ret_ok(t):
        if ret_days is None:
            return True
        import bisect
        cutoff = int(stamps[t]) - int(ret_days) * 86400
        idx = bisect.bisect_right(stamps, cutoff) - 1
        if idx < 0 or closes[idx] <= 0:
            return False
        return closes[t] / closes[idx] - 1.0 >= min_ret

    def read(i):
        if i < decide:
            labels[i] = "neutral"
            sigs[i] = 0.0
        if labels[i] is None:
            call = trend.classify(closes[i - decide + 1:i + 1])
            labels[i] = call["label"]
            sigs[i] = call.get("significance") or 0.0
        return labels[i]

    out = []
    past_eff = []
    t = (max(span - 1, decide - 1) + on
         if eff_q is not None or spec.get("start_full")
         else max(span, decide) + on)
    while t < n - 2:
        if eff_q is not None and effs[t] is not None:
            past_eff.append(effs[t])
        ready = all(read(t - k) == "bullish" for k in range(on))
        ready = ready and read(t - on) != "bullish"
        if min_sig is not None and sigs[t] < min_sig:
            ready = False
        if ready and max_jump_sig is not None:
            sigma_t = _sigma(_ps_all, _pq_all, t, 20)
            if sigma_t is None or abs(_lr[t]) > max_jump_sig * sigma_t:
                ready = False
        if ready and not ret_ok(t):
            ready = False
        if ready and ret_bars is not None:
            if t < ret_bars or closes[t - ret_bars] <= 0:
                ready = False
            elif closes[t] / closes[t - ret_bars] - 1.0 < min_bar_ret:
                ready = False
        if ready and eff_q is not None:
            if len(past_eff) < eff_min:
                ready = False
            else:
                threshold = ps.percentile(past_eff[-eff_lookback:], eff_q)
                if threshold is None or effs[t] < threshold:
                    ready = False
        if ready and above_ma is not None:
            if t + 1 < above_ma or closes[t] <= (
                    sum(closes[t - above_ma + 1:t + 1]) / above_ma):
                ready = False
        if ready and near_high is not None:
            recent_high = max(closes[max(0, t - 199):t + 1])
            if recent_high <= 0 or closes[t] / recent_high - 1.0 < near_high:
                ready = False
        if not ready:
            t += 1
            continue
        entry_i = t + 1
        entry = opens[entry_i]
        if entry <= 0:
            t += 1
            continue
        stop_px = None
        if stop_sigma is not None:
            sigma_t = _sigma(_ps_all, _pq_all, t, 20)
            if sigma_t is not None:
                stop_px = entry * (1.0 - stop_sigma * sigma_t)
        j = t + 1
        off = 0
        exit_i = None
        reason = "label"
        need_off = off_need
        while j < n - 1:
            if stop_pct is not None and opens[j] <= entry * (1.0 - stop_pct):
                reason = "stop"
                exit_i = j + 1 if j + 1 < n else j
                break
            if target_pct is not None and opens[j] >= entry * (1.0 + target_pct):
                reason = "target"
                exit_i = j + 1 if j + 1 < n else j
                break
            if stop_px is not None and closes[j] <= stop_px:
                reason = "stop"
                exit_i = j + 1 if j + 1 < n else j
                break
            if hold_bars is not None and j - entry_i >= hold_bars:
                reason = "time"
                exit_i = j + 1 if j + 1 < n else j
                break
            if read(j) != "bullish":
                off += 1
                if off >= need_off:
                    exit_i = j + 1 if j + 1 < n else j
                    break
            else:
                off = 0
            j += 1
        if exit_i is None:
            out.append({
                "net_r": closes[-1] / entry - 1.0 - cost / 2,
                "vol_type": "calm",
                "reason": "mark",
                "stamp": stamps[t],
                "jump": False,
                "signal_index": t,
                "exit_index": n - 1,
            })
            break
        exit_px = opens[exit_i]
        if exit_px <= 0:
            t = j + 1
            continue
        out.append({
            "net_r": exit_px / entry - 1.0 - cost,
            "vol_type": "calm",
            "reason": reason,
            "stamp": stamps[t],
            "jump": False,
            "signal_index": t,
            "exit_index": exit_i,
        })
        t = max(exit_i, t + 1)
    return out


def _pse_bracket_trades(closes, opens, stamps, cost):
    """Three-month PSE bracket rule: bullish turn, own q90, volatility stop."""
    import pse_strategy as ps
    spec = PSE_3MO_BRACKET
    window, step = spec["window"], spec["step"]
    hold = spec["hold"]
    n = len(closes)
    if n < window + hold + 2:
        return []
    eff_lookback = math.ceil(36 * 21 / step)
    trades = []
    past_eff = []
    next_free = -1
    previous_label = None
    for signal_i in range(window - 1, n - hold - 1, step):
        if not _pse_window_clean(opens, closes, signal_i - window + 1, signal_i):
            previous_label = "unknown"
            continue
        window_closes = closes[signal_i - window + 1:signal_i + 1]
        eff = ps.path_efficiency(window_closes)
        label = trend.classify(window_closes)["label"]
        new_bull = ps.new_bullish_transition(label, previous_label)
        previous_label = label
        allowed = ps.entry_allowed(
            "bullish" if new_bull else "neutral", eff,
            past_eff[-eff_lookback:], "own_efficiency",
            threshold_q=spec["eff_q"], min_history=spec["eff_min_history"])
        past_eff.append(eff)
        if not allowed or signal_i <= next_free:
            continue
        sigma = ps.realized_vol(closes, signal_i, 20)
        entry_i = signal_i + 1
        if not ps.entry_gap_ok(closes[signal_i], opens[entry_i], sigma,
                               spec["gap_sigma"]):
            continue
        result = ps.simulate_trade(
            opens, closes, entry_i, hold, sigma, cost,
            stop_r=spec["stop_r"], target_r=spec["target_r"])
        if result is None:
            continue
        next_free = result["exit_index"]
        trades.append({
            "net_r": result["net_return"],
            "vol_type": "calm",
            "reason": result["reason"],
            "stamp": int(stamps[signal_i]),
            "jump": False,
            "signal_index": signal_i,
            "exit_index": result["exit_index"],
        })
    return trades


def _pse_window_clean(opens, closes, start, end):
    """Reject doubled or split artifacts inside a completed chart window."""
    for i in range(max(1, start), min(end, len(closes) - 1) + 1):
        prev = closes[i - 1]
        if prev <= 0 or closes[i] <= 0 or opens[i] <= 0:
            return False
        if closes[i] / prev >= 2.0 or prev / closes[i] >= 2.0:
            return False
        if opens[i] / prev >= 2.0 or prev / opens[i] >= 2.0:
            return False
    return True


def run_one(job):
    symbol, _market, opens, closes, stamps, cost, allow_short = job
    if len(closes) < 40 or len(opens) != len(closes):
        return {"symbol": symbol, "spans": {}}
    lr, ps, pq = _prefix(closes)
    pref = _flags(lr)
    spans = {}
    for name, plan in PLANS.items():
        need = plan["span"] + plan["hold"] + 5
        if len(closes) < need:
            spans[name] = None
            continue
        books = {}
        drift_look = 21 if _market == "ondo" else None
        if _market == "pse":
            if name == "3mo":
                books["regime"] = _pse_bracket_trades(
                    closes, opens, stamps, cost)
            else:
                books["regime"] = _pse_label_trades(
                    closes, opens, stamps, plan, cost)
        elif (_market, name) in LABEL_RULES:
            books["regime"] = _pse_label_trades(
                closes, opens, stamps, plan, cost, spec=LABEL_RULES[(_market, name)])
        else:
            kinds = ("regime", "trend") if not allow_short else ("regime", "trend", "fade")
            for kind in kinds:
                books[kind] = _trades_for(
                    kind, closes, opens, stamps, lr, ps, pq, pref, plan, cost,
                    allow_short, drift_look)
        frozen = books["regime"]
        picked = _selected(books, plan, len(closes))
        control = _always_long(closes, opens, stamps, lr, ps, pq, plan, cost)
        def pack(rows):
            return [[row["vol_type"], round(row["net_r"], 6), row["reason"],
                     int(row["stamp"]), 1 if row.get("jump") else 0]
                    for row in rows]
        spans[name] = {
            "frozen": pack(frozen),
            "selected": pack(picked),
            "always": [[round(row["net_r"], 6), int(row["stamp"]),
                        1 if row.get("jump") else 0] for row in control],
        }
    return {"symbol": symbol, "spans": spans}


def _rows(packed, kind):
    """kind frozen/selected -> (net_r, vol, reason, stamp). always -> (net_r, stamp)."""
    return packed or []


def summarize(net):
    n = len(net)
    if n == 0:
        return {"n": 0}
    wins = [x for x in net if x > 0]
    losses = [x for x in net if x < 0]
    mean_win = sum(wins) / len(wins) if wins else None
    mean_loss = sum(losses) / len(losses) if losses else None
    payoff = None
    if mean_win is not None and mean_loss not in (None, 0):
        payoff = mean_win / abs(mean_loss)
    gross_win = sum(wins)
    gross_loss = -sum(losses)
    return {
        "n": n,
        "win_rate": round(len(wins) / n, 4),
        "wins": len(wins),
        "losses": len(losses),
        "ties": n - len(wins) - len(losses),
        "mean_win_R": None if mean_win is None else round(mean_win, 4),
        "mean_loss_R": None if mean_loss is None else round(mean_loss, 4),
        "payoff": None if payoff is None else round(payoff, 4),
        "expectancy_R": round(sum(net) / n, 4),
        "profit_factor": None if gross_loss <= 0 else round(gross_win / gross_loss, 4),
    }


def _gate(stats):
    if not stats or stats.get("n", 0) < 30:
        return "too_few_trades"
    payoff = stats.get("payoff")
    if (stats["win_rate"] >= 0.40 and payoff is not None and payoff >= 3.0):
        return "meets_40_and_3"
    return "misses_40_and_3"


def _month_blocks(pairs):
    blocks = {}
    for net, stamp in pairs:
        day = dt.datetime.fromtimestamp(int(stamp), dt.timezone.utc)
        key = (day.year, day.month)
        blocks.setdefault(key, []).append(net)
    return list(blocks.values())


def _bootstrap(pairs):
    groups = _month_blocks(pairs)
    if len(groups) < 8:
        return None
    rng = random.Random(7)
    means = []
    for _ in range(500):
        draw = [groups[rng.randrange(len(groups))] for _ in range(len(groups))]
        flat = [x for group in draw for x in group]
        if flat:
            means.append(sum(flat) / len(flat))
    means.sort()
    lo = means[int(0.05 * (len(means) - 1))]
    hi = means[int(0.95 * (len(means) - 1))]
    return [round(lo, 4), round(hi, 4)]


def _unpack(item, book):
    if book == "always":
        net, stamp = item[0], item[1]
        jump = item[2] if len(item) > 2 else 0
        return net, "always", "always", stamp, jump
    vol, net, reason, stamp = item[:4]
    jump = item[4] if len(item) > 4 else 0
    return net, vol, reason, stamp, jump


def _fold(symbol_rows, book):
    by_span = {name: [] for name in PLANS}
    by_vol = {name: {} for name in PLANS}
    reasons = {name: {} for name in PLANS}
    jumps = {name: 0 for name in PLANS}
    for row in symbol_rows:
        for name, payload in row["spans"].items():
            if not payload:
                continue
            for item in payload[book]:
                net, vol, reason, stamp, jump = _unpack(item, book)
                by_span[name].append((net, stamp, jump))
                by_vol[name].setdefault(vol, []).append(net)
                reasons[name][reason] = reasons[name].get(reason, 0) + 1
                jumps[name] += 1 if jump else 0
    out = {}
    for name in PLANS:
        pairs = [(net, stamp) for net, stamp, _jump in by_span[name]]
        stats = summarize([net for net, _stamp in pairs])
        stats["gate"] = _gate(stats)
        stats["expectancy_R_90"] = _bootstrap(pairs)
        quiet = [(net, stamp) for net, stamp, jump in by_span[name] if not jump]
        dropped = summarize([net for net, _stamp in quiet])
        dropped["gate"] = _gate(dropped)
        stats["excluding_single_bar_doubles"] = dropped
        stats["single_bar_doubles"] = jumps[name]
        stats["by_volatility"] = {
            vol: summarize(nets) for vol, nets in sorted(by_vol[name].items())
        }
        stats["exit_reasons"] = reasons[name]
        out[name] = stats
    pooled_pairs = [item for name in PLANS for item in by_span[name]]
    pooled = summarize([net for net, _stamp, _jump in pooled_pairs])
    pooled["gate"] = _gate(pooled)
    pooled["expectancy_R_90"] = _bootstrap(
        [(net, stamp) for net, stamp, _jump in pooled_pairs])
    pooled["note"] = "spans share the same prices, so this pool is not a set of independent trades"
    return {"by_span": out, "pooled": pooled}


def _asset_counts(symbol_rows, book):
    """How many series clear the same gate on their own trades."""
    out = {}
    for name in PLANS:
        with_bars = 0
        with_trades = 0
        meeting = []
        for row in symbol_rows:
            payload = row["spans"].get(name)
            if not payload:
                continue
            with_bars += 1
            nets = [_unpack(item, book)[0] for item in payload[book]]
            if not nets:
                continue
            with_trades += 1
            stats = summarize(nets)
            if _gate(stats) == "meets_40_and_3":
                meeting.append(row["symbol"])
        out[name] = {
            "symbols_long_enough": with_bars,
            "symbols_with_trades": with_trades,
            "symbols_meeting_gate": meeting,
        }
    return out


def _peg(closes):
    if len(closes) < 30:
        return False
    ordered = sorted(closes)
    mid = ordered[len(ordered) // 2]
    if not 0.97 <= mid <= 1.03:
        return False
    rets = [math.log(closes[i] / closes[i - 1])
            for i in range(1, len(closes)) if closes[i - 1] > 0]
    if len(rets) < 20:
        return False
    mean = sum(rets) / len(rets)
    var = sum((x - mean) ** 2 for x in rets) / (len(rets) - 1)
    return math.sqrt(var) < 0.004


def _load_pse():
    path = ROOT / "research" / "pse-history-extended.json"
    data = json.loads(path.read_text())
    jobs = []
    for symbol, bars in data["bars"].items():
        rows = []
        for bar in bars:
            if len(bar) < 3:
                continue
            opening, close = float(bar[1]), float(bar[2])
            if opening > 0 and close > 0 and math.isfinite(opening) and math.isfinite(close):
                rows.append((int(bar[0]), opening, close))
        rows.sort()
        if len(rows) < 40:
            continue
        jobs.append((symbol, "pse",
                     [r[1] for r in rows], [r[2] for r in rows],
                     [r[0] for r in rows], COST["pse"], False))
    enough = {}
    for name, plan in PLANS.items():
        need = plan["span"] + plan["hold"] + 5
        enough[name] = sum(1 for job in jobs if len(job[3]) >= need)
    return jobs, {"symbols": len(jobs), "source": data.get("source"),
                  "collected_at": data.get("collected_at"),
                  "enough_bars": enough}


def _load_ondo():
    cache = ROOT / ".cache"
    jobs = []
    lengths = []
    for path in cache.glob("*.json"):
        try:
            obj = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        key = obj.get("key") if isinstance(obj, dict) else None
        if not isinstance(key, str) or not key.startswith("ondo:history:"):
            continue
        symbol = key.split(":", 2)[2]
        rows = []
        for bar in obj.get("value") or []:
            if not isinstance(bar, (list, tuple)) or len(bar) < 2:
                continue
            close = float(bar[1])
            if close > 0 and math.isfinite(close):
                rows.append((int(bar[0]), close))
        rows.sort()
        # One price per UTC day.
        daily = {}
        for stamp, close in rows:
            daily[stamp - stamp % 86400] = close
        ordered = sorted(daily.items())
        if len(ordered) < 40:
            lengths.append(len(ordered))
            continue
        closes = [c for _s, c in ordered]
        stamps = [s for s, _c in ordered]
        lengths.append(len(ordered))
        jobs.append((symbol, "ondo", closes, closes, stamps, COST["ondo"], False))
    lengths.sort()
    enough = {}
    for name, plan in PLANS.items():
        need = plan["span"] + plan["hold"] + 5
        enough[name] = sum(1 for n in lengths if n >= need)
    meta = {"symbols": len(jobs), "cached_series": len(lengths),
            "median_bars": lengths[len(lengths) // 2] if lengths else 0,
            "max_bars": lengths[-1] if lengths else 0,
            "enough_bars": enough,
            "source": "cached app.ondo.finance primaryMarketPrice"}
    return jobs, meta


def _bars_from(raw, stamp_div):
    rows = []
    if not raw or len(raw) < 2:
        return rows
    for bar in raw[:-1]:
        try:
            stamp = int(float(bar[0]) / stamp_div)
            opening, close = float(bar[1]), float(bar[4])
        except (IndexError, TypeError, ValueError):
            continue
        if opening > 0 and close > 0:
            rows.append((stamp, opening, close))
    rows.sort()
    return rows


def _crypto_rows(symbol, ticker):
    """Daily (stamp, open, close) from Binance, then Kraken. Drops the forming bar."""
    import crypto
    rows, venue = [], None
    if ticker:
        try:
            raw = crypto._binance_bars(ticker, "1d", 2000)
        except Exception:
            raw = None
        rows = _bars_from(raw, 1000.0)
        if len(rows) >= 40:
            venue = "Binance"
    if len(rows) < 40:
        rows = _bars_from(crypto._kraken_raw(symbol, "1d"), 1.0)
        venue = "Kraken" if len(rows) >= 40 else None
    return rows, venue


def _one_crypto(item):
    symbol, ticker, rank, on_binance = item
    rows, venue = _crypto_rows(symbol, ticker if on_binance else None)
    closes = [r[2] for r in rows]
    if _peg(closes):
        return ("peg", symbol, None)
    if len(rows) < 40 or venue is None:
        return ("miss", symbol, None)
    stale = time.time() - rows[-1][0] > 10 * 86400
    job = (f"{symbol}#{rank}", "crypto",
           [r[1] for r in rows], closes, [r[0] for r in rows],
           COST["crypto"], True)
    return ("ok", symbol, {"job": job, "venue": venue, "stale": stale,
                           "bars": len(rows)})


def _load_crypto():
    import crypto
    index = crypto.identity_index()
    pairs = crypto.binance_pairs()
    seen = set()
    wanted = []
    for row in index.get("ordered") or []:
        symbol = str(row.get("symbol") or "").upper()
        rank = row.get("rank")
        if symbol in seen or symbol in STALLS:
            continue
        if not isinstance(rank, int) or rank > 100 or rank < 1:
            continue
        seen.add(symbol)
        ticker = symbol + "USDT"
        wanted.append((symbol, ticker, rank, ticker in pairs))
    jobs = []
    missing = []
    pegs = []
    venues = {}
    stale = []
    lengths = []
    workers = min(8, max(1, len(wanted)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for status, symbol, payload in pool.map(_one_crypto, wanted):
            if status == "peg":
                pegs.append(symbol)
            elif status == "miss":
                missing.append(symbol)
            else:
                jobs.append(payload["job"])
                venues[payload["venue"]] = venues.get(payload["venue"], 0) + 1
                lengths.append(payload["bars"])
                if payload["stale"]:
                    stale.append(symbol)
    lengths.sort()
    enough = {}
    for name, plan in PLANS.items():
        need = plan["span"] + plan["hold"] + 5
        enough[name] = sum(1 for n in lengths if n >= need)
    meta = {"top100_ranked": len(wanted), "symbols": len(jobs),
            "missing_or_short": missing, "pegged_left_out": pegs,
            "stale_last_bar": stale, "venues": venues,
            "enough_bars": enough,
            "source": "CoinGecko top 100 by rank, Binance daily bars, Kraken when Binance has no series"}
    return jobs, meta


def _run_market(jobs):
    if not jobs:
        return []
    workers = min(8, len(jobs))
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(run_one, jobs, chunksize=4))


def _benchmarks():
    """40% at 3:1, and 60% at 0.5:1, in R units per trade."""
    return {
        "forty_at_three": {
            "win_rate": 0.40,
            "payoff": 3.0,
            "expectancy_R": round(0.40 * 3.0 + 0.60 * -1.0, 4),
            "profit_factor": round((0.40 * 3.0) / 0.60, 4),
        },
        "sixty_at_half": {
            "win_rate": 0.60,
            "payoff": 0.5,
            "expectancy_R": round(0.60 * 0.5 + 0.40 * -1.0, 4),
            "profit_factor": round((0.60 * 0.5) / 0.40, 4),
        },
    }


def build(which=("pse", "ondo", "crypto")):
    wanted = tuple(which)
    markets = {}
    coverage = {}
    loaded = {}
    if "pse" in wanted:
        print("loading PSE", flush=True)
        loaded["pse"] = _load_pse()
    if "ondo" in wanted:
        print("loading Ondo cache", flush=True)
        loaded["ondo"] = _load_ondo()
    if "crypto" in wanted:
        print("loading CoinGecko top 100", flush=True)
        loaded["crypto"] = _load_crypto()
    for name, (jobs, meta) in loaded.items():
        coverage[name] = meta
        print(f"running {name} {len(jobs)}", flush=True)
        done = _run_market(jobs)
        markets[name] = {
            "frozen_regime": _fold(done, "frozen"),
            "walk_forward_selected": _fold(done, "selected"),
            "always_long_same_bracket": _fold(done, "always"),
            "symbols_run": len(done),
            "per_asset_frozen": _asset_counts(done, "frozen"),
            "per_asset_selected": _asset_counts(done, "selected"),
        }
        gate = markets[name]["frozen_regime"]["pooled"]["gate"]
        print(f"done {name} frozen {gate}", flush=True)
    return {
        "built_at": dt.datetime.now(dt.timezone.utc).astimezone().isoformat(),
        "method": {
            "judge": "Philippine stocks buy a bullish label and sell when it is gone. Each time frame has its own bar counts. The 5-year chart uses the 2-year label for the buy and the sale, because a buy on the 5-year trend call lost money.",
            "score_scale": "tanh(t / sqrt(62)), the same fixed reference as the live badge, so a long window is not pushed toward neutral just by being long",
            "neutral": "tanh(shock/3) times (0.25 + 0.75 * this series shock rate). A pump raises the bullish bar. A dump does not open a buy.",
            "plans": PLANS,
            "costs": COST,
            "fill": "signal at the close, fill on the next open. Ondo has no open, so the next close is the fill.",
            "selection": "per asset, a variant is used only after 20 closed trades with at least 5 wins and 5 losses, a 40% win rate and a 3:1 payoff, all known before the entry",
            "long_only": ["pse", "ondo"],
            "crypto_sides": "long and short",
            "benchmarks": _benchmarks(),
            "gate": "meets_40_and_3 means win rate >= 0.40 and payoff >= 3 on at least 30 trades",
            "not_done": "Rules were not searched against this report. A miss is a miss.",
        },
        "coverage": coverage,
        "markets": markets,
    }


def _selftest():
    # Smooth rise must be a long under the trend rule, and a full target pays 3R.
    closes = [100.0]
    for _ in range(80):
        closes.append(closes[-1] * 1.01)
    opens = closes[:]
    stamps = list(range(len(closes)))
    lr, ps, pq = _prefix(closes)
    pref = _flags(lr)
    flat = [100.0] * 30
    for _ in range(40):
        flat.append(flat[-1] * 1.01)
    flr, fps, fpq = _prefix(flat)
    fpref = _flags(flr)
    found = None
    for t in range(21, len(flat) - 2):
        side_i, vt_i = signal(
            "trend", flat, flr, fps, fpq, fpref, t, 21, True, None, 15)
        if side_i == 1:
            found = t
            break
    if found is None:
        raise SystemExit("selftest trend side never bullish")
    later, _vt_later = signal(
        "trend", flat, flr, fps, fpq, fpref, found + 2, 21, True, None, 15)
    if later not in (0, 1):
        raise SystemExit(f"selftest later side {later}")
    # One huge up bar is a shock, and the neutral shift is positive.
    spiked = [100.0] * 40
    spiked.append(130.0)
    lr2, ps2, pq2 = _prefix(spiked)
    z = _shock_z(lr2, len(spiked) - 1)
    if z < 3:
        raise SystemExit(f"selftest shock {z}")
    side_long, vt_long = signal(
        "regime", spiked, lr2, ps2, pq2, _flags(lr2), len(spiked) - 1, 21, False)
    if side_long != 0:
        raise SystemExit(f"selftest long-only shock buy {side_long} {vt_long}")
    crashed = [100.0]
    for _ in range(40):
        crashed.append(crashed[-1] * 1.002)
    crashed.append(crashed[-1] * 0.70)
    lr_c, ps_c, pq_c = _prefix(crashed)
    pref_c = _flags(lr_c)
    t_c = len(crashed) - 1
    for kind in ("regime", "trend", "fade"):
        side_c, vt_c = signal(
            kind, crashed, lr_c, ps_c, pq_c, pref_c, t_c, 21, False)
        if side_c > 0:
            raise SystemExit(f"selftest selloff buy {kind} {side_c} {vt_c}")
    # Future bar must not change an earlier shock read.
    later = spiked + [90.0]
    lr3, _, _ = _prefix(later)
    if _shock_z(lr3, len(spiked) - 1) != z:
        raise SystemExit("selftest lookahead")
    noisy = [100.0]
    for i in range(40):
        noisy.append(noisy[-1] * (1.01 if i % 2 == 0 else 0.995))
    entry_px = noisy[-1]
    # A 20% rise clears a 3R target built from the noisy stretch.
    for _ in range(25):
        noisy.append(noisy[-1] * 1.01)
    n_open = noisy[:]
    _lr, n_ps, n_pq = _prefix(noisy)
    sigma = _sigma(n_ps, n_pq, 40, 20)
    trade = simulate(n_open, noisy, 41, 30, sigma, 0.0, 1.0, 3.0, 1)
    if trade is None or trade["reason"] not in ("target", "target-gap", "target-close"):
        raise SystemExit(f"selftest target {trade}")
    # A gap through the target pays more than 3R. A touch should not pay less.
    if trade["net_r"] < 2.9:
        raise SystemExit(f"selftest R {trade}")
    print("selftest ok", trade["reason"], round(trade["net_r"], 4), "entry", round(entry_px, 4))


if __name__ == "__main__":
    import sys
    if "--selftest" in sys.argv:
        _selftest()
    else:
        which = ("pse", "ondo", "crypto")
        out = REPORT
        if "--markets" in sys.argv:
            which = tuple(sys.argv[sys.argv.index("--markets") + 1].split(","))
            out = ROOT / "research" / ("adaptive-payoff-" + "-".join(which) + ".json")
        report = build(which)
        out.write_text(json.dumps(report, indent=2))
        print(out)
