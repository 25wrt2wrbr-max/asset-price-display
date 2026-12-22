"""The dollar side of an Ondo asset's peso chart (`MCDPHP`, `USDYPHP`).

Every asset app.ondo.finance lists can be named ticker + `PHP`, with no dash
(`MCD-PHP` stays a coin, see `phpcoins`). The figure is `primaryMarketPrice`,
the price of the Ondo token as its page shows it, daily: dividends raise the
shares behind one token, so it sits above the share's own price.

The site's robots.txt asks crawlers to stay out of `/api/`. This module reads
the asset list (at most every six hours) and the price history for a chart.
The recent-assets scan reads only the two yield funds, whose history cache is
one hour; other asset histories are still read only when a chart is opened.
The site allows 500 calls an hour.
"""

from __future__ import annotations

import datetime
import http.client
import json
import re
import time
import urllib.request

import crypto
import diskcache
import faults
import market_days
import ondolist
import sourcestats

API = "https://app.ondo.finance/api/v2/"
DAY = 86400
SYMBOL_RE = re.compile(r"^([A-Z0-9.]{1,10})PHP$")
# The two yield funds: one published price a day, every day.
FUNDS = {"USDY": "Ondo US Dollar Yield",
         "OUSG": "Ondo Short-Term US Government Treasuries"}
FUND_TTL, FUND_STALE_DAYS = 3600, 2
# Stocks, ETFs and portfolios still move today; they are current from the last
# NYSE trading day on (`_oldest_current`).
TOKEN_TTL = 600
LISTING_KEY = "ondo:listing:v1"
LISTING_TTL = 6 * 3600
KINDS = {"stock": "Tokenized stock", "etf": "Tokenized ETF"}


class Unavailable(RuntimeError):
    """Ondo did not give a current price."""


def ticker_of(symbol: str) -> str | None:
    """`MCDPHP` -> `MCD` when Ondo lists it, else None. Disk only, no network."""
    text = (symbol or "").strip().upper()
    if text == "USDY-PHP":
        return "USDY"
    match = SYMBOL_RE.fullmatch(text)
    if not match:
        return None
    ticker = match.group(1)
    return ticker if is_listed(ticker) else None


def is_listed(ticker: str) -> bool:
    if ticker == "USDY":
        return True
    shelf = ondolist.saved()
    if not shelf:
        return False
    if ticker == "OUSG":
        return "ousg" in shelf["slugs"]
    return ticker in ondolist.tickers(shelf) or ticker in ondolist.portfolios(shelf)


def _get(path: str) -> dict:
    url = API + path
    request = urllib.request.Request(url, headers={
        "User-Agent": "asset-price-display/1.0", "Accept": "application/json"})
    with sourcestats.timed(url):
        with urllib.request.urlopen(request, timeout=40) as answer:
            return json.load(answer)


def saved_listing() -> dict:
    """The stored asset list, however old; {} when none was ever read."""
    stored = diskcache.load(LISTING_KEY)
    return stored[1] if stored else {}


def listing() -> dict:
    """{ticker: [price path, name, type]} for every stock, ETF and portfolio."""
    stored = diskcache.load(LISTING_KEY)
    if stored and time.time() - stored[0] <= LISTING_TTL:
        return stored[1]
    try:
        out = {}
        for asset in _get("assets")["assets"]:
            if not asset.get("ticker"):
                continue                        # the yield funds
            kind = next((tag.get("tagSlug") for tag in asset.get("tags") or []
                         if tag.get("categorySlug") == "instrument-type"), None)
            out[asset["ticker"].upper()] = [
                "assets/" + asset["symbol"].lower(), asset["assetName"],
                KINDS.get(kind, "Tokenized fund")]
        for item in _get("portfolios")["portfolios"]:
            out[item["ticker"].upper()] = [
                "portfolios/" + item["slug"], item["name"], "Intelligent portfolio"]
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError,
            AttributeError) as exc:
        faults.note("Ondo asset list", exc)
        if stored:
            return stored[1]                    # names and addresses, not prices
        raise Unavailable("app.ondo.finance did not give its asset list.") from exc
    diskcache.store(LISTING_KEY, out)
    return out


def _history(ticker: str) -> list[list]:
    """[[day stamp, dollars], ...] oldest first, one row per UTC day."""
    fund = ticker in FUNDS
    key, ttl = f"ondo:history:{ticker}", FUND_TTL if fund else TOKEN_TTL
    stored = diskcache.load(key)
    if stored and time.time() - stored[0] <= ttl:
        return stored[1]
    if fund:
        path = f"assets/{ticker.lower()}/history"
    else:
        entry = listing().get(ticker)
        if entry is None:
            raise LookupError(f"app.ondo.finance has no price for {ticker}.")
        path = entry[0] + "/history?range=all"
    try:
        days = {}
        for point in sorted(_get(path)["primaryMarketPrice"],
                            key=lambda p: p["timestamp"]):
            stamp, value = int(point["timestamp"]) // 1000, float(point["value"])
            if value > 0:
                days[stamp - stamp % DAY] = value
    except (OSError, http.client.HTTPException, ValueError, KeyError,
            TypeError) as exc:
        raise Unavailable(f"app.ondo.finance did not answer for {ticker}.") from exc
    if not days:
        raise Unavailable(f"app.ondo.finance listed no price for {ticker}.")
    rows = [list(row) for row in sorted(days.items())]
    diskcache.store(key, rows)
    return rows


def _oldest_current(fund: bool, today: int) -> int:
    """The oldest day the newest price may carry and still be drawn."""
    if fund:
        return today - FUND_STALE_DAYS * DAY
    day = datetime.date(1970, 1, 1) + datetime.timedelta(days=today // DAY - 1)
    while not market_days.nyse_open_day(day):
        day -= datetime.timedelta(days=1)
    return (day - datetime.date(1970, 1, 1)).days * DAY


def _trading_days(rows: list[list]) -> list[list]:
    """A share token's rows with one row per NYSE trading day.

    A point dated on a weekend or holiday (mostly Saturday, holding the end of
    Friday evening in New York) holds the last price of the trading day.
    """
    out: list[list] = []
    for stamp, price in rows:
        day = datetime.date(1970, 1, 1) + datetime.timedelta(days=stamp // DAY)
        if market_days.nyse_open_day(day):
            out.append([stamp, price])
        elif out:
            out[-1] = [out[-1][0], price]
    return out


def bars(ticker: str, span: str, interval: str, now: float) -> tuple[dict, list]:
    """The dollar card and bars, in the shape `phpcoins` prices in pesos."""
    rows = _history(ticker)
    fund = ticker in FUNDS
    today = int(now) // DAY * DAY
    if not fund and saved_listing().get(ticker, [""])[0].startswith("assets/"):
        rows = _trading_days(rows)
        if not rows:
            raise Unavailable(f"app.ondo.finance listed no {ticker} trading day.")
    if rows[-1][0] < _oldest_current(fund, today):
        raise Unavailable(f"app.ondo.finance has no current {ticker} price.")
    out = [{"t": t, "c": c, "v": 0} for t, c in rows]
    if interval == "1wk":
        weeks = {}                  # stamped on the Monday, priced by the last day
        for bar in out:
            monday = bar["t"] - (bar["t"] // DAY + 3) % 7 * DAY
            weeks[monday] = dict(bar, t=monday)
        out = list(weeks.values())
    else:
        # The drawn window plus the bars the steadiness reading looks back over.
        cover = crypto.RANGE_DAYS.get(span, crypto.RANGE_DAYS["3mo"])
        out = out[-(cover + 100):]
    if ticker == "USDY":
        name, kind = FUNDS[ticker], "CRYPTOCURRENCY"
    elif fund:
        name, kind = FUNDS[ticker], "Tokenized fund"
    else:
        entry = saved_listing().get(ticker) or ["", ticker, "Tokenized stock"]
        name, kind = entry[1], entry[2]
        if not name.startswith("Ondo "):
            name += " (Ondo Tokenized)"
    card = {"name": name + " USD", "source": "Ondo", "type": kind,
            "liveLastBar": bool(not fund and interval != "1wk" and rows[-1][0] == today)}
    return card, out
