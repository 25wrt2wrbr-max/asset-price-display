"""Currencies against the peso from Wise's own rate history, the series its app draws (2026-12-05).

`https://wise.com/rates/history+live` answers plain HTTPS with one mid-market
rate per day plus the rate now. It is not a published API, so any failure
here is quiet and the chart falls through to the older sources.

Wise stamps a day's rate at 00:00 UTC, which is the close of the day before
(checked against TradingView over 73 days). Saturdays and Sundays only repeat
Friday, so they are dropped like on every other currency chart here.
"""

from __future__ import annotations

import json
import queue
import re
import threading
import time
import urllib.error
import urllib.request

import crypto
import faults
import pse
import sourcestats
import trend

import server as S

# Drawn from Wise first: any currency priced in pesos (`CNYPHP=X`), and
# `PHP=X`, which is Yahoo's spelling of pesos per dollar.
SYMBOL_RE = re.compile(r"^(?!PHP)([A-Z]{3})PHP=X$")

URL = ("https://wise.com/rates/history+live?source=%s&target=%s"
       "&resolution=daily&length=%d&unit=%s")
# Wise takes months or years only; a day count or ten years is a 400.
LENGTHS = {"1mo": (1, "month"), "3mo": (3, "month"), "6mo": (6, "month"),
           "1y": (1, "year"), "2y": (2, "year"), "5y": (5, "year"),
           "10y": (5, "year")}
DAY = 86400
# Wise's daily list can be late by hours with yesterday's close (2026-12-11:
# no 00:00 UTC row at 08:30 UTC), so the day went missing from the chart.
# The hourly list already has the 00:00 rate, which is the same close.
HOURLY = ("https://wise.com/rates/history+live?source=%s&target=%s"
          "&resolution=hourly&length=3&unit=day")

# Many new connections go unanswered on some networks, so a quiet read gets
# another beside it and the first answer wins.
TRIES = 10
HEDGE = 0.7
TIMEOUT = 4
BUDGET = 10.0
# The live rate must be this recent, or the series is not today's.
MAX_AGE = 6 * 3600


def base_of(symbol: str) -> str | None:
    """The currency priced in pesos, or None when this is not such a symbol."""
    if symbol == "PHP=X":
        return "USD"
    m = SYMBOL_RE.fullmatch(symbol)
    return m.group(1) if m else None


def _get(url: str) -> list:
    with sourcestats.timed(url):
        req = urllib.request.Request(url, headers={
            "User-Agent": "AssetPriceDisplay/1.0", "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return json.loads(resp.read().decode("utf-8"))


def _read(url: str) -> list:
    """The raw rows from whichever try answers first, or []."""
    answers: queue.Queue = queue.Queue()

    def one() -> None:
        try:
            answers.put(_get(url))
        except urllib.error.HTTPError as exc:
            faults.note("wise read", exc)
            # A 4xx is Wise's answer (a currency it lacks): no more tries.
            answers.put(None if 400 <= exc.code < 500 else [])
        except Exception as exc:  # noqa: BLE001 - a thread must always answer
            faults.note("wise read", exc)
            answers.put([])

    deadline = time.monotonic() + BUDGET
    started = finished = 0
    while True:
        if started < TRIES:
            threading.Thread(target=one, daemon=True).start()
            started += 1
        left = deadline - time.monotonic()
        if left <= 0:
            return []
        try:
            rows = answers.get(
                timeout=min(left, HEDGE) if started < TRIES else left)
        except queue.Empty:
            continue
        finished += 1
        if rows is None:
            return []
        if rows or finished >= TRIES:
            return rows


def fill_closes(rows: list, base: str, quote: str) -> list:
    """`rows` with any missing 00:00 UTC close before the live rate taken
    from Wise's hourly list; `rows` unchanged when nothing is missing."""
    if len(rows) < 2:
        return rows
    live = int(rows[-1]["time"]) // 1000
    last = int(rows[-2]["time"]) // 1000
    if live % DAY == 0 or last >= live // DAY * DAY:
        return rows
    extra = []
    for row in _read(HOURLY % (base, quote)) or []:
        try:
            stamp = int(row["time"]) // 1000
        except (KeyError, TypeError, ValueError):
            continue
        if stamp % DAY == 0 and last < stamp < live:
            extra.append(row)
    if not extra:
        return rows
    return rows[:-1] + sorted(extra, key=lambda r: int(r["time"])) + rows[-1:]


def daily_bars(rows: list) -> list:
    """Wise's rows as weekday closes; the last row is the rate now."""
    bars: dict[int, float] = {}
    for i, row in enumerate(rows):
        stamp = int(row["time"]) // 1000
        value = float(row["value"])
        live = i == len(rows) - 1 and stamp % DAY != 0
        day = (stamp if live else stamp - 1) // DAY
        weekday = (day + 3) % 7                      # Monday 0 ... Sunday 6
        if weekday >= 5:
            if not live:
                continue
            if weekday == 6 and stamp % DAY >= 22 * 3600:
                day += 1                             # the new week has opened
            else:
                day -= weekday - 4                   # the weekend is Friday's
        if value > 0:
            bars[day] = value
    return [{"t": d * DAY, "c": bars[d]} for d in sorted(bars)]


# The dollar leg of a synthetic weekend cross (`fx_charts.cross_weekend_proxy`).
# That step runs on every chart read, after the memo, so the leg is kept here.
LEG_TTL = 600
_legs: dict[str, tuple[float, list]] = {}


def usd_bars(code: str, now: float | None = None) -> list:
    """`code` per dollar as daily bars, or [] when Wise has nothing current.

    A weekend's rate is filed under Friday (`daily_bars`).
    """
    now = time.time() if now is None else now
    hit = _legs.get(code)
    if hit and now - hit[0] < LEG_TTL:
        return hit[1]
    rows = _read(URL % ("USD", code, *LENGTHS["5y"]))
    try:
        if not rows or now - int(rows[-1]["time"]) / 1000 > MAX_AGE:
            return []
        bars = daily_bars(fill_closes(rows, "USD", code))
    except (KeyError, TypeError, ValueError) as exc:
        faults.note("wise leg", exc)
        return []
    _legs[code] = (now, bars)
    return bars


def chart(symbol: str, span: str, interval: str,
          now: float | None = None) -> dict | None:
    """The chart payload from Wise, or None when it has nothing current."""
    base, quote = base_of(symbol), "PHP"
    if base is None:
        return None
    length, unit = LENGTHS.get(S.FETCH_SPAN.get(span, span), LENGTHS["6mo"])
    if base in ("USD", "CNY", "SGD"):
        length, unit = LENGTHS["5y"]      # their labels look back years (`reversal`)
    rows = _read(URL % (base, quote, length, unit))
    now = time.time() if now is None else now
    try:
        if not rows or now - int(rows[-1]["time"]) / 1000 > MAX_AGE:
            return None
        bars = daily_bars(fill_closes(rows, base, quote))
        live = float(rows[-1]["value"])
    except (KeyError, TypeError, ValueError) as exc:
        faults.note("wise rows", exc)
        return None
    if interval == "1wk":
        weeks = {(p["t"] // DAY + 3) // 7: p for p in bars}
        bars = [weeks[w] for w in sorted(weeks)]
    cutoff = now - pse.RANGE_DAYS.get(span, pse.RANGE_DAYS["3mo"]) * DAY
    points = [p for p in bars if p["t"] >= cutoff]
    if len(points) < 2:
        return None
    try:
        call = trend.classify([p["c"] for p in points])
    except ValueError:
        call = None
    return {
        "symbol": symbol,
        "name": f"{base}/{quote}",
        "currency": quote,
        "exchange": "CCY",
        "type": "CURRENCY",
        "priceHint": max(4, crypto.price_hint(points[-1]["c"])),
        "previousClose": points[-2]["c"],
        "marketPrice": live,
        "points": points,
        "historyTail": [p for p in bars if p["t"] < cutoff],
        "source": "Wise",
        "liveLastBar": S.fx_day_open(points[-1]["t"], now),
        "trend": call,
    }
