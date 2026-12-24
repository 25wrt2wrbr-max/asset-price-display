"""The dollar side of an Ondo asset's peso chart (`MCDPHP`, `USDYPHP`).

Every asset app.ondo.finance lists can be named ticker + `PHP`, with no dash
(`MCD-PHP` stays a coin, see `phpcoins`). The figure is `primaryMarketPrice`,
the price of the Ondo token as its page shows it, daily: dividends raise the
shares behind one token, so it sits above the share's own price.

The site's robots.txt asks crawlers to stay out of `/api/`. This module reads
the asset list (at most every six hours) and the price history for a chart.
The recent-assets scan reads every listed asset's peso chart with a longer,
ticker-spread history lease (`scan_ttl`), so an ordinary chart still refreshes
on its own ten-minute TTL while the sweep stays well under the site's 500
calls an hour. A 429 answer is remembered until its reset, and the scan keeps
a reserve of calls for charts the reader opens.
"""

from __future__ import annotations

import contextlib
import datetime
import http.client
import json
import re
import threading
import time
import urllib.error
import urllib.request
import zlib

import crypto
import diskcache
import faults
import market_days
import ondolist
import onset
import sourcestats
import us_bars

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
# The recent-assets sweep reads every listed asset in pesos (~490 histories).
# A one-hour lease for all of them is a 490-call burst that leaves no room for
# anything else under the site's 500-call hourly limit, so each asset's lease
# is lengthened by a ticker-fixed spread: expiries spread over two hours, the
# average lease is two hours, and the scan makes ~250 calls an hour.
SCAN_TTL = 3600
SCAN_SPREAD = 2 * 3600
# Calls kept back for charts the reader opens while a background scan runs.
CHART_RESERVE = 25

_local = threading.local()

# Longer share histories for 2y/5y peso charts are fetched through the server's
# Yahoo/Moli path (injected here to keep this module free of a cycle back into
# server). None in standalone callers and tests, which keep the `us_bars` year.
_share_fetcher = None
SHARE_HISTORY_TTL = 3600


def set_share_fetcher(fn) -> None:
    """Register `fn(ticker, span) -> (stamps, closes)` for older share bars."""
    global _share_fetcher
    _share_fetcher = fn

# The site's hourly limit, as last reported by its response headers.
_limit_reset = 0.0
_limit_remaining: int | None = None
_blocked_until = 0.0


@contextlib.contextmanager
def scan_ttl(seconds: float = SCAN_TTL, spread: float = SCAN_SPREAD):
    """A longer, ticker-spread history lease for the current thread."""
    previous = getattr(_local, "lease", None)
    _local.lease = (float(seconds), float(spread))
    try:
        yield
    finally:
        if previous is None:
            try:
                del _local.lease
            except AttributeError:
                pass
        else:
            _local.lease = previous
LISTING_KEY = "ondo:listing:v1"
LISTING_TTL = 6 * 3600
KINDS = {"stock": "Tokenized stock", "etf": "Tokenized ETF"}


class Unavailable(RuntimeError):
    """Ondo did not give a current price."""


class RateLimited(Unavailable):
    """The site's hourly call limit is spent until its reset."""


def _ttl_for(ticker: str, fund: bool) -> float:
    lease = getattr(_local, "lease", None)
    if lease is None:
        return FUND_TTL if fund else TOKEN_TTL
    base, spread = lease
    if spread <= 0:
        return base
    return base + zlib.crc32(ticker.encode("utf-8")) % int(spread)


def _read_limit(headers) -> None:
    global _limit_reset, _limit_remaining
    if not headers:
        return
    reset = headers.get("X-RateLimit-Reset")
    if reset:
        try:
            _limit_reset = float(reset)
        except (TypeError, ValueError):
            pass
    remaining = headers.get("X-RateLimit-Remaining")
    if remaining is not None:
        try:
            _limit_remaining = int(remaining)
        except (TypeError, ValueError):
            pass


def _wait_until(headers, now: float) -> float:
    raw = headers.get("Retry-After") if headers else None
    if raw:
        try:
            return now + float(raw)
        except (TypeError, ValueError):
            pass
    reset = headers.get("X-RateLimit-Reset") if headers else None
    if reset:
        try:
            return float(reset)
        except (TypeError, ValueError):
            pass
    return now + 3600


def _rate_message(now: float, until: float) -> str:
    wait = max(0.0, until - now)
    minutes = max(1, int((wait + 59) // 60))
    return f"app.ondo.finance rate limit reached; retry in {minutes} min."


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
    if ticker in FUNDS:
        return True
    shelf = ondolist.saved()
    if not shelf:
        return False
    return ticker in ondolist.tickers(shelf) or ticker in ondolist.portfolios(shelf)


def _get(path: str) -> dict:
    global _blocked_until
    now = time.time()
    if _blocked_until > now:
        raise RateLimited(_rate_message(now, _blocked_until))
    scanning = getattr(_local, "lease", None) is not None
    if _limit_remaining is not None and _limit_reset > now:
        reserve = CHART_RESERVE if scanning else 0
        if _limit_remaining <= reserve:
            if _limit_remaining <= 0:
                _blocked_until = _limit_reset
            raise RateLimited(_rate_message(now, _limit_reset))
    url = API + path
    request = urllib.request.Request(url, headers={
        "User-Agent": "asset-price-display/1.0", "Accept": "application/json"})
    try:
        with sourcestats.timed(url):
            with urllib.request.urlopen(request, timeout=40) as answer:
                _read_limit(answer.headers)
                return json.load(answer)
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            _read_limit(exc.headers)
            _blocked_until = max(_blocked_until, _wait_until(exc.headers, now))
            raise RateLimited(_rate_message(time.time(), _blocked_until)) from exc
        raise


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
    except RateLimited as exc:
        faults.note("Ondo asset list", exc)
        if stored:
            return stored[1]                    # names and addresses, not prices
        raise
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
    key = f"ondo:history:{ticker}"
    ttl = _ttl_for(ticker, fund)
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
    except RateLimited:
        raise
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


def _share_history(ticker: str, span: str) -> tuple[list, list] | None:
    """`(stamps, closes)` for the underlying NYSE share, long spans included.

    The recent sweep stores one year (`us_bars`), which fills a 3mo or 6mo
    extension but stops short of `2y` and `5y`. For those, ask the server's
    Yahoo/Moli path for the share's own longer daily history and keep it an hour
    (old daily closes do not change). A failed fetch falls back to the stored
    year rather than inventing or dropping the older stretch.
    """
    if span not in ("2y", "5y") or _share_fetcher is None:
        return None
    key = f"ondo:share-history:{ticker}:{span}"
    stored = diskcache.load(key)
    if stored and time.time() - stored[0] <= SHARE_HISTORY_TTL:
        return stored[1]
    try:
        result = _share_fetcher(ticker, span)
    except Exception as exc:
        faults.note("ondo share history", exc)
        return None
    if not result or not result[0]:
        return None
    diskcache.store(key, list(result))
    return result


def _underlying_extension(ticker: str, rows: list[list],
                          cutoff: int, span: str = "3mo") -> tuple[list[list], dict | None]:
    """Daily share closes older than Ondo's own history, level-matched at the join.

    Ondo publishes `primaryMarketPrice` only from a token's launch day, so a
    newly listed token (WEN, 2026-09-09) cannot fill a six-month chart on its
    own. The underlying NYSE listing has the earlier daily closes in the year
    the recent sweep already stores (`us_bars`), or in Yahoo's longer history
    for a 2y/5y chart. One ratio at the first Ondo day puts the two on one
    scale: every move inside the earlier stretch is the share's own, and the
    join has no step. No ratio is guessed when Yahoo has no close on the first
    Ondo day, or when the two disagree by more than a factor of two.
    """
    if not rows:
        return rows, None
    longer = _share_history(ticker, span)
    if longer is not None:
        stamps, closes = longer
    else:
        record = us_bars.get(ticker)
        if record is None:
            return rows, None
        stamps, closes, _vols, _meta = us_bars.series(record)
    yahoo: dict[int, float] = {}
    for stamp, close in zip(stamps, closes):
        day = int(stamp) // DAY * DAY
        if isinstance(close, (int, float)) and close > 0:
            yahoo[day] = float(close)
    first = rows[0][0]
    anchor = yahoo.get(first)
    if not anchor or anchor <= 0:
        return rows, None
    factor = rows[0][1] / anchor
    if not 0.5 <= factor <= 2.0:
        return rows, None
    older = [[day, round(price * factor, 8)]
             for day, price in sorted(yahoo.items())
             if cutoff <= day < first]
    if not older:
        return rows, None
    return older + rows, {
        "bars": len(older),
        "from": time.strftime("%Y-%m-%d", time.gmtime(older[0][0])),
        "to": time.strftime("%Y-%m-%d", time.gmtime(first)),
        "underlying": ticker,
        "source": "Yahoo share price",
        "factor": round(factor, 8),
    }


def bars(ticker: str, span: str, interval: str, now: float) -> tuple[dict, list]:
    """The dollar card and bars, in the shape `phpcoins` prices in pesos."""
    rows = _history(ticker)
    fund = ticker in FUNDS
    today = int(now) // DAY * DAY
    share_token = bool(not fund
                       and saved_listing().get(ticker, [""])[0].startswith("assets/"))
    if share_token:
        rows = _trading_days(rows)
        if not rows:
            raise Unavailable(f"app.ondo.finance listed no {ticker} trading day.")
    if rows[-1][0] < _oldest_current(fund, today):
        raise Unavailable(f"app.ondo.finance has no current {ticker} price.")
    cover = crypto.RANGE_DAYS.get(span, crypto.RANGE_DAYS["3mo"])
    months = crypto.RANGE_MONTHS.get(span)
    cutoff = (onset.months_back(int(now), months) if months
              else today - cover * DAY)
    extended = None
    if share_token and interval == "1d" and rows[0][0] > cutoff:
        rows, extended = _underlying_extension(ticker, rows, cutoff, span)
    out = [{"t": t, "c": c, "v": 0} for t, c in rows]
    if interval == "1wk":
        weeks = {}                  # stamped on the Monday, priced by the last day
        for bar in out:
            monday = bar["t"] - (bar["t"] // DAY + 3) % 7 * DAY
            weeks[monday] = dict(bar, t=monday)
        out = list(weeks.values())
    else:
        # The drawn window plus the bars the steadiness reading looks back over.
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
    if extended:
        card["extended"] = extended
    return card, out
