"""The label whose neutral and bearish points follow the price (2026-12-28).

One label, one rule: buy when it turns bullish, sell on the first day it is
neutral or bearish.

* **Bullish.** The sell (neutral) point sits `trail` typical daily moves under
  the highest close of the run. A pump lifts it. It never comes down.
* **Not bullish.** The buy point sits `rise` typical daily moves over the lowest
  close since the run ended. A dump lowers it. It never goes up, so a bounce
  off a low can turn the label early.
* **Bearish** is a neutral series that fell half a trail further than its
  neutral point. It ends when the price is back at the buy point.

A "typical daily move" is the mean absolute log return over the chart's own
range, measured on each day from that day backwards, so every asset sets its
own distances. A bullish turn also needs the checks in `Rule`.

A day's label is replayed from `LOOKBACK` days before it, from closes up to
that day only. The chart, the tables, the alarms and `lab/reversal_backtest.py`
all call `replay`, so they cannot disagree. Standard library only.
"""

from __future__ import annotations

import math
from bisect import bisect_left
from typing import NamedTuple

DAY = 86400
WARMUP = 10           # bars before the first judged close
MIN_MOVE = 1e-4       # floor for the typical daily move
STABLE = {"USDT", "USDC", "DAI", "FDUSD", "TUSD", "USDE", "USD1", "PYUSD",
          "USDS", "USDG", "RLUSD", "USDP", "GUSD", "FRAX", "USDY"}
BEAR_FACTOR = 1.5     # bearish point: this many trails under the peak


class Rule(NamedTuple):
    rise: float            # buy point: typical moves over the low
    trail: float           # sell point: typical moves under the peak
    strength: float | None  # least range move, in typical moves x sqrt(bars)
    high: int              # close must be the highest of this many bars (0: off)
    confirm: int           # closes in a row at or over the buy point
    spike: float | None    # largest move allowed on the turning day
    weekdays: bool = False  # leave Saturday and Sunday bars (Manila) out


SPAN_DAYS = {"1mo": 30, "3mo": 90, "6mo": 180, "1y": 365, "2y": 730, "5y": 1825}
LOOKBACK = {"1mo": 365, "3mo": 365, "6mo": 730, "1y": 1825, "2y": 1825, "5y": 3650}
# TradingView gives 1,300 daily bars in one call, about 5.2 years.
PSE_LOOKBACK = dict(LOOKBACK, **{"5y": 1880})
# Wise keeps five years of daily rates.
USDPHP_LOOKBACK = dict(LOOKBACK, **{"5y": 1825})
LOOKBACKS = {"pse": PSE_LOOKBACK, "usdphp": USDPHP_LOOKBACK, "cnyphp": USDPHP_LOOKBACK,
             "sgdphp": USDPHP_LOOKBACK}

# Tuned per market and range; see docs/trend-call.md for how and how far to trust it.
RULES: dict[tuple[str, str], Rule] = {
    ("pse", "1mo"): Rule(4, 10, 2, 126, 5, 1.5),
    ("pse", "3mo"): Rule(14, 18, 3, 0, 5, 1.5),
    ("pse", "6mo"): Rule(2, 16, 0.7, 63, 5, 1.5),
    ("pse", "1y"): Rule(14, 10, 2, 126, 5, 1.5),
    ("pse", "2y"): Rule(2, 12, 1.3, 200, 5, 1.5),
    ("pse", "5y"): Rule(14, 12, 0.7, 200, 1, 1.5),
    ("ondo", "1mo"): Rule(2, 10, 0, 200, 5, 1.5),
    ("ondo", "3mo"): Rule(4, 20, 2.6, 200, 5, 3),
    ("ondo", "6mo"): Rule(14, 8, 2, 200, 3, None),
    ("ondo", "1y"): Rule(4, 8, None, 0, 5, 3),
    ("ondo", "2y"): Rule(14, 16, None, 200, 5, 1.5),
    ("ondo", "5y"): Rule(14, 16, None, 200, 5, 1.5),
    ("crypto", "1mo"): Rule(14, 4, 2, 200, 5, 3),
    ("crypto", "3mo"): Rule(14, 8, 1.3, 200, 3, None),
    ("crypto", "6mo"): Rule(8, 12, 1.3, 200, 3, None),
    ("crypto", "1y"): Rule(4, 12, 1.3, 63, 3, 3),
    ("crypto", "2y"): Rule(8, 12, 0.7, 63, 3, 1.5),
    ("crypto", "5y"): Rule(8, 12, 0, 0, 3, 1.5),
    # Dollars in pesos (2027-01-02). Weekend bars are Coins.ph prices, not the
    # bank rate, so they never move this label.
    ("usdphp", "1mo"): Rule(14, 26, 1.3, 126, 5, 1.5, True),
    ("usdphp", "3mo"): Rule(14, 26, 1.3, 200, 5, None, True),
    ("usdphp", "6mo"): Rule(14, 26, 1.3, 63, 5, None, True),
    ("usdphp", "1y"): Rule(14, 26, 0, 0, 5, 1.5, True),
    ("usdphp", "2y"): Rule(14, 26, None, 126, 5, 3, True),
    ("usdphp", "5y"): Rule(14, 20, None, 200, 5, 1.5, True),
    # Disney's own share only (2027-01-02); `DISPHP` and DISon stay "ondo".
    ("dis", "1mo"): Rule(2, 26, None, 0, 3, 1.5),
    ("dis", "3mo"): Rule(4, 10, 1.3, 63, 3, None),
    ("dis", "6mo"): Rule(14, 8, 0, 0, 5, None),
    ("dis", "1y"): Rule(10, 8, 0, 0, 3, 1.5),
    ("dis", "2y"): Rule(10, 10, None, 0, 3, 3),
    ("dis", "5y"): Rule(4, 26, None, 0, 3, 1.5),
    # The ZAPR fund only (2027-01-02); ZAPRon stays "ondo".
    ("zapr", "1mo"): Rule(10, 26, 0, 0, 5, 1.5),
    ("zapr", "3mo"): Rule(14, 26, None, 0, 5, 1.5),
    ("zapr", "6mo"): Rule(6, 26, None, 63, 5, 1.5),
    ("zapr", "1y"): Rule(10, 26, None, 63, 3, 1.5),
    ("zapr", "2y"): Rule(10, 26, None, 0, 3, 3),
    ("zapr", "5y"): Rule(6, 26, None, 0, 5, 1.5),
    # The ZAPR token in pesos, `ZAPRPHP` only (2027-01-02).
    ("zaprphp", "1mo"): Rule(2, 26, 0, 0, 3, 1.5),
    ("zaprphp", "3mo"): Rule(14, 26, None, 0, 5, 1.5),
    ("zaprphp", "6mo"): Rule(14, 26, 1.3, 63, 3, 3),
    ("zaprphp", "1y"): Rule(6, 26, None, 0, 5, 1.5),
    ("zaprphp", "2y"): Rule(14, 26, None, 0, 5, 1.5),
    ("zaprphp", "5y"): Rule(14, 26, None, 0, 5, 1.5),
    # Yuan in pesos, `CNYPHP=X` only (2027-01-02). Weekends left out, as for USD/PHP.
    ("cnyphp", "1mo"): Rule(4, 20, 0, 200, 3, 1.5, True),
    ("cnyphp", "3mo"): Rule(10, 16, 2, 200, 5, 1.5, True),
    ("cnyphp", "6mo"): Rule(2, 26, None, 0, 1, None, True),
    ("cnyphp", "1y"): Rule(2, 26, None, 0, 1, 1.5, True),
    ("cnyphp", "2y"): Rule(2, 26, None, 0, 1, None, True),
    ("cnyphp", "5y"): Rule(4, 12, 0, 200, 3, None, True),
    # Singapore dollar in pesos, `SGDPHP=X` only (2027-01-02).
    ("sgdphp", "1mo"): Rule(14, 20, 2, 63, 1, None, True),
    ("sgdphp", "3mo"): Rule(14, 26, 0, 0, 1, None, True),
    ("sgdphp", "6mo"): Rule(6, 20, 0, 0, 1, 1.5, True),
    ("sgdphp", "1y"): Rule(4, 20, None, 0, 3, 1.5, True),
    ("sgdphp", "2y"): Rule(8, 16, None, 0, 1, 1.5, True),
    ("sgdphp", "5y"): Rule(4, 16, None, 0, 3, 1.5, True),
    # Wendy's token in pesos, `WENPHP` only (2027-01-02).
    ("wenphp", "1mo"): Rule(10, 12, None, 0, 3, 1.5),
    ("wenphp", "3mo"): Rule(8, 16, None, 0, 3, 1.5),
    ("wenphp", "6mo"): Rule(8, 16, None, 0, 3, 1.5),
    ("wenphp", "1y"): Rule(10, 20, None, 0, 3, 1.5),
    ("wenphp", "2y"): Rule(14, 16, None, 0, 3, 1.5),
    ("wenphp", "5y"): Rule(6, 12, 1.3, 0, 3, 3),
    # Procter & Gamble token in pesos, `PGPHP` only (2027-01-02).
    ("pgphp", "1mo"): Rule(2, 26, None, 0, 3, 3),
    ("pgphp", "3mo"): Rule(4, 26, None, 0, 5, 1.5),
    ("pgphp", "6mo"): Rule(8, 26, 2, 0, 5, 1.5),
    ("pgphp", "1y"): Rule(4, 20, None, 0, 1, None),
    ("pgphp", "2y"): Rule(2, 20, None, 0, 3, 1.5),
    ("pgphp", "5y"): Rule(10, 16, None, 0, 1, None),
    # Wendy's own share, `WEN` only (2027-01-02).
    ("wen", "1mo"): Rule(14, 20, 0.7, 0, 1, None),
    ("wen", "3mo"): Rule(14, 16, 2, 126, 5, 1.5),
    ("wen", "6mo"): Rule(8, 16, None, 0, 3, 1.5),
    ("wen", "1y"): Rule(6, 12, 0, 0, 3, None),
    ("wen", "2y"): Rule(14, 16, None, 0, 1, 1.5),
    ("wen", "5y"): Rule(6, 12, 1.3, 0, 3, 3),
    # Procter & Gamble's own share, `PG` only (2027-01-02).
    ("pg", "1mo"): Rule(2, 26, None, 0, 1, None),
    ("pg", "3mo"): Rule(2, 26, None, 0, 1, 1.5),
    ("pg", "6mo"): Rule(2, 26, None, 0, 1, 1.5),
    ("pg", "1y"): Rule(4, 20, None, 0, 1, None),
    ("pg", "2y"): Rule(4, 26, None, 0, 3, 1.5),
    ("pg", "5y"): Rule(4, 26, None, 0, 3, 3),
}


# Tickers with rules of their own, shared with no other asset.
OWN = {"DIS": "dis", "ZAPR": "zapr", "ZAPRPHP": "zaprphp", "CNYPHP=X": "cnyphp",
       "SGDPHP=X": "sgdphp", "WENPHP": "wenphp",
       "PGPHP": "pgphp", "WEN": "wen", "PG": "pg"}


def market_of(symbol: str) -> str | None:
    """"pse", "ondo", "crypto", "usdphp" or a name in `OWN`; None keeps the shared classifier."""
    import coinsph
    import ondo
    import ondolist
    import ondopeso
    import pse
    import pse_edge
    text = (symbol or "").strip().upper()
    if not text or text.startswith("FUND:"):
        return None        # `FUND:ALFM-USD` is a fund priced in dollars, not a coin
    if text in OWN:
        return OWN[text]
    if coinsph.is_usd_php(text):
        return "usdphp"
    if pse.is_pse_symbol(text) or pse_edge.is_edge_symbol(text):
        return "pse"
    if ondo.is_ondo_symbol(text) or ondopeso.ticker_of(text) is not None:
        return "ondo"
    if text.endswith(("-USD", "-PHP")):
        return None if text[:-4] in STABLE else "crypto"
    # The share behind an Ondo token: the prices its rules were tested on.
    if text.replace("-", ".") in ondolist.tickers(ondolist.saved()):
        return "ondo"
    return None


def rule_for(symbol: str, span: str):
    """(rule, look-back days), or (None, None)."""
    market = market_of(symbol)
    rule = RULES.get((market, span)) if market else None
    if rule is None:
        return None, None
    return rule, LOOKBACKS.get(market, LOOKBACK)[span]


def _weekend(stamp) -> bool:
    """Saturday or Sunday in Manila (day 0, 1970-01-01, was a Thursday)."""
    return ((int(stamp) + 8 * 3600) // DAY + 3) % 7 >= 5


def replay(stamps, closes, end: int, span: str, rule: Rule, lookback: int,
           first: int | None = None) -> dict | None:
    """The label on bar `end`, or None when there is too little history.
    `first` fixes the bar the replay starts from, in place of the look-back."""
    start = (bisect_left(stamps, stamps[end] - lookback * DAY, 0, end + 1)
             if first is None else first)
    used = range(start, end + 1)
    if rule.weekdays:
        used = [i for i in used if not _weekend(stamps[i])]
    if len(used) < WARMUP + 2:
        return None
    logs = [math.log(closes[i]) for i in used]
    days = [stamps[i] for i in used]
    total = [0.0]
    for i in range(1, len(logs)):
        total.append(total[-1] + abs(logs[i] - logs[i - 1]))
    window = SPAN_DAYS[span] * DAY
    label = "neutral"
    low = high = logs[WARMUP]
    buy, sell, streak, since = math.inf, -math.inf, 0, WARMUP
    base = move = 0
    for i in range(WARMUP, len(logs)):
        price = logs[i]
        while days[base] < days[i] - window:
            base += 1
        bars = max(1, i - base)
        move = max(MIN_MOVE, (total[i] - total[base]) / bars)
        before = label
        if label == "bullish":
            high = max(high, price)
            if price < sell:
                label, low, streak = "neutral", price, 0
                buy = price + rule.rise * move
            else:
                sell = max(sell, price - rule.trail * move)
        else:
            low = min(low, price)
            high = max(high, price)
            buy = min(buy, low + rule.rise * move)
            streak = streak + 1 if price >= buy else 0
            if (streak >= rule.confirm
                    and (rule.strength is None
                         or price - logs[base] >= rule.strength * move * math.sqrt(bars))
                    and (rule.spike is None or abs(price - logs[i - 1]) <= rule.spike * move)
                    and (not rule.high
                         or price >= max(logs[max(0, i - rule.high + 1):i + 1]) - 1e-12)):
                label, high, sell = "bullish", price, price - rule.trail * move
            elif label == "bearish" and price >= buy:
                label, high = "neutral", price
        if label == "neutral" and price < high - BEAR_FACTOR * rule.trail * move:
            label = "bearish"
        if label != before:
            since = i
    price = logs[-1]
    out = {"label": label, "changed": days[since], "move": math.expm1(move)}
    if label == "bullish":
        out["sellPoint"] = math.exp(sell)
        # Never before neutral: a calmer market can pull this over the sell point.
        out["bearPoint"] = math.exp(min(sell, high - BEAR_FACTOR * rule.trail * move))
        room = (price - sell) / (rule.trail * move)
        out["score"] = round(max(0.01, min(1.0, room)), 4)
    else:
        out["buyPoint"] = math.exp(buy)
        # Where every price check in `Rule` is met, not the buy point alone.
        bull = buy
        if rule.strength is not None:
            bull = max(bull, logs[base] + rule.strength * move * math.sqrt(bars))
        if rule.high > 1:
            bull = max(bull, max(logs[-(rule.high - 1):]))
        out["bullPoint"] = math.exp(bull)
        # Days in a row needed there. A jump too big for one day takes two.
        need = max(1, rule.confirm - streak)
        if need == 1 and rule.spike is not None and abs(bull - price) > rule.spike * move:
            need = 2
        out["bullDays"] = need
        depth = (high - price) / (BEAR_FACTOR * rule.trail * move)
        out["score"] = (round(-max(0.01, min(1.0, depth)), 4) if label == "bearish" else 0.0)
        if label == "neutral":
            out["bearPoint"] = math.exp(high - BEAR_FACTOR * rule.trail * move)
    return out


def apply(call: dict | None, stamps, closes, symbol: str, span: str,
          end: int | None = None, first: int | None = None) -> dict | None:
    """`call` with this label in place of the shared one, where a rule covers it."""
    if not call:
        return call
    rule, lookback = rule_for(symbol, span)
    if rule is None:
        return call
    return _dress(call, stamps, closes, span, rule, lookback, end, first)


def _dress(call: dict, stamps, closes, span: str, rule: Rule, lookback: int,
           end: int | None = None, first: int | None = None) -> dict:
    """`apply` with the rule already looked up. The lookup reads the saved
    Ondo list from disk, so a walk over many days must do it only once."""
    end = len(closes) - 1 if end is None else end
    if not 0 <= end < min(len(stamps), len(closes)) or any(not c > 0 for c in closes[:end + 1]):
        return call
    got = replay(stamps, closes, end, span, rule, lookback, first)
    out = dict(call, driftScore=call.get("score"), held=False, lean=None,
               progress=None, pullback=False)
    if got is None:
        out.update(label="neutral", score=0.0, confidence="flat", reversal=None)
        return out
    out.update(label=got["label"], score=got["score"],
               confidence="moderate" if got["label"] != "neutral" else "flat",
               reversal={k: got[k] for k in ("changed", "move", "sellPoint", "buyPoint",
                                             "bearPoint", "bullPoint", "bullDays") if k in got}
               | {"rule": dict(rule._asdict(), window=SPAN_DAYS[span],
                               lookback=lookback)})
    return out


def judge_for(stamps, symbol: str, span: str = "3mo", readings: bool = True):
    """A judge for `onset`: the same replay on each earlier day. None when the
    shared classifier should judge.

    Days inside the newest label's run are read from the newest day's own
    replay. With a start day of their own they can disagree with it about an
    old price, and the run would then be dated to a day nothing turned.

    `readings=False` leaves out the shared classifier's side readings, which
    are slow on years of bars and never touch the label."""
    rule, lookback = rule_for(symbol, span)
    if rule is None:
        return None
    memo: dict = {}
    runs: dict = {}

    def newest_run(closes):
        """(first bar of the newest label's run, first bar of its replay)."""
        last = len(stamps) - 1
        key = closes[last]
        if key not in runs:
            got = (replay(stamps, closes, last, span, rule, lookback)
                   if all(c > 0 for c in closes[:last + 1]) else None)
            runs[key] = ((bisect_left(stamps, got["changed"]),
                          bisect_left(stamps, stamps[last] - lookback * DAY))
                         if got else (last, None))
        return runs[key]

    def judge(closes, volumes, idx):
        import onset
        if len(idx or ()) < 2:
            return None
        end = idx[-1]
        key = (end, closes[end], closes[-1])
        if key not in memo:
            run, first = newest_run(closes)
            # The shared readings are shown only for the newest day.
            call = (onset.window_call(closes, volumes, idx)
                    if readings and end == len(stamps) - 1
                    else {"label": "neutral", "score": 0.0, "bars": len(idx)})
            memo[key] = _dress(call, stamps, closes, span, rule, lookback,
                               end=end, first=first if end >= run else None)
        return memo[key]

    def run_start(closes):
        """The first bar already known to carry the newest label, or None.

        A replay reads only the bars up to its own day. Days inside the newest
        run share the newest day's start bar, so each one is a step the newest
        replay already took, with the same label. `onset` starts its walk here."""
        run, first = newest_run(closes)
        return None if first is None else max(run, first + WARMUP + 1)

    judge.run_start = run_start
    return judge


def read_for(points, tail, symbol: str, span: str):
    """Reader for `flip`: only the newest drawn close moves. None if uncovered."""
    rule, lookback = rule_for(symbol, span)
    if rule is None:
        return None
    stamps, closes = series(points, tail)

    def read(drawn):
        if not closes or not drawn:
            return None
        if rule.weekdays and _weekend(stamps[-1]) and float(drawn[-1]) != closes[-1]:
            # A weekend price moves nothing: ask about Monday's close instead.
            monday = stamps[-1]
            while _weekend(monday):
                monday += DAY
            got = replay(stamps + [monday], closes + [float(drawn[-1])], len(closes),
                         span, rule, lookback)
            return got["label"] if got else "neutral"
        got = replay(stamps, closes[:-1] + [float(drawn[-1])], len(closes) - 1,
                     span, rule, lookback)
        return got["label"] if got else "neutral"

    return read


def settle(levels, call, newest):
    """On the day a run starts, show the run's own neutral point.

    That day `flip` finds the price which would undo the turn. It sits close to
    the newest price, so the next day's line would fall in a bullish run, or
    rise in a bearish one."""
    turn = (call or {}).get("reversal")
    if levels and turn and call.get("label") == "neutral" and "bearPoint" in turn:
        # The line, its bell and the pill show one bearish point (see `ahead`).
        return dict(levels, down={"price": turn["bearPoint"], "to": "bearish"})
    if not levels or not turn or turn.get("changed") != newest:
        return levels
    side, point = {"bullish": ("down", "sellPoint"),
                   "bearish": ("up", "buyPoint")}.get(call.get("label"), (None, None))
    if side is None:
        return levels
    return dict(levels, **{side: {"price": turn[point], "to": "neutral"}})


def ahead(call) -> dict:
    """The bullish and bearish points of `call`, without the label it has.

    {"bullish"/"bearish": {"price", "side", "closes"}}, read at the asset's
    present typical daily move. A price found by moving one close alone would
    sit far off: a one-day crash raises the typical move, and so pushes the
    point away from itself. On past Ondo shares and PSE 3-month charts such a
    price missed the real bearish turn by 21% and 31% (median), these by 8%
    and 19% (2027-01-01). `closes` is the days in a row a bullish turn needs."""
    turn = (call or {}).get("reversal") or {}
    out = {}
    if "bearPoint" in turn:
        out["bearish"] = {"price": turn["bearPoint"], "side": "down", "closes": 1}
    if "bullPoint" in turn:
        out["bullish"] = {"price": turn["bullPoint"], "side": "up",
                          "closes": turn["bullDays"]}
    return out


def series(points, tail=None):
    """Stamps and closes of the bars behind the chart plus the drawn ones."""
    rows = [p for p in list(tail or []) + list(points or [])
            if isinstance(p, dict) and p.get("t") is not None
            and isinstance(p.get("c"), (int, float))]
    return [int(p["t"]) for p in rows], [float(p["c"]) for p in rows]
