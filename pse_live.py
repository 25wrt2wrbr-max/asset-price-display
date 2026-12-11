"""The current price of a Philippine listing, from PSE Edge's stock page.

TradingView's free PSE bars run 15 minutes behind, so a name's first trade of
the day is missing for a quarter hour and every later price is old. During the
session the chart's newest point takes PSE Edge's last traded price instead.

Only the price moves: the label, onset and estimate are already computed on
the TradingView bars, the same ones the tables score.
"""

from __future__ import annotations

import datetime as dt
import re
import threading
import time
import urllib.request

import faults
import market_days
import markets
import pse
import pse_edge
import sourcestats

TTL = 25.0
TIMEOUT = 4.0
DELAY_MINUTES = 15
# TradingView shows the 15:00 closing trades 15 minutes later.
UNTIL = dt.time(15, 30)

_lock = threading.Lock()
_memo: dict[str, tuple[float, float | None]] = {}

_CELL = r"<th>\s*%s\s*</th>\s*<td[^>]*>\s*([\d,]*\.?\d*)\s*</td>"
_LAST = re.compile(_CELL % "Last Traded Price")
_OPEN = re.compile(_CELL % "Open")


def parse(page: str) -> float | None:
    """The last traded price, or None when the name has not traded today
    (PSE Edge leaves Open and Last Traded Price empty then)."""
    last, opened = _LAST.search(page), _OPEN.search(page)
    if not (last and opened and last.group(1) and opened.group(1)):
        return None
    price = float(last.group(1).replace(",", ""))
    return price if price > 0 else None


def _read(ticker: str) -> float | None:
    found = pse_edge.lookup(ticker)
    if not found:
        return None
    url = "%s?cmpy_id=%s&security_id=%s" % (
        pse_edge.COMPANY_URL, found["company"], found["security"])
    # Not `pse_edge._request`: its one lock can be held for many seconds by
    # the paged directory and dividend reads, and a chart must not wait.
    with sourcestats.timed(url):
        request = urllib.request.Request(url, headers=pse_edge.HEADERS)
        with urllib.request.urlopen(request, timeout=TIMEOUT) as resp:
            return parse(resp.read().decode("utf-8", "replace"))


def last_price(ticker: str) -> float | None:
    with _lock:
        hit = _memo.get(ticker)
    if hit and time.monotonic() - hit[0] < TTL:
        return hit[1]
    try:
        price = _read(ticker)
    except Exception as exc:  # noqa: BLE001 - the delayed bar stays
        faults.note("pse_live", exc)
        price = None
    with _lock:
        _memo[ticker] = (time.monotonic(), price)
    return price


def in_session(now: dt.datetime) -> bool:
    return (market_days.pse_open_day(now.date())
            and pse.SESSION_OPEN <= now.time() < UNTIL)


def apply(out: dict, symbol: str, now: float | None = None) -> dict:
    """`out` (a daily chart) with today's current price as its newest point."""
    if out.get("source") != "TradingView" or out.get("cached"):
        return out
    now = time.time() if now is None else now
    local = dt.datetime.fromtimestamp(now, pse_edge._MANILA)
    points = out.get("points") or []
    if not points or not in_session(local):
        return out
    out = dict(out, pseSession=True)
    price = None
    if out.get("type") != "index":
        price = last_price(symbol.strip().upper().split(":")[-1])
    if price is None:
        out["delayMinutes"] = DELAY_MINUTES
        return out
    newest = points[-1]
    if dt.datetime.fromtimestamp(newest["t"], pse_edge._MANILA).date() == local.date():
        out["points"] = points[:-1] + [dict(newest, c=price)]
    else:
        stamp = int(dt.datetime.combine(
            local.date(), pse.SESSION_OPEN, tzinfo=pse_edge._MANILA).timestamp())
        out["points"] = points + [{"t": stamp, "c": price}]
        if out.get("volumes") is not None:
            out["volumes"] = list(out["volumes"]) + [None]
        out["previousClose"] = newest["c"]
        out["session"] = pse.session_window(stamp, "1d", now)
    out["marketPrice"] = price
    out["boardLot"], out["minInvestment"] = markets.minimum_investment(price)
    out["priceSource"] = pse_edge.SOURCE
    return out
