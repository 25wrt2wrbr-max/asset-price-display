"""Ondo's overnight price for a US share, as a price per share (2026-12-01).

From 20:00 to 04:00 New York, between two trading days, Yahoo has no price
for US shares, but their Ondo tokens keep trading (`DISon`, `TSLAon`). The
reader asked to see that price instead of the last close.

A token is not a share. Ondo tokens are total-return trackers: dividends are
put back in, so one token can hold more than one share (2026-12-01: 1 DISon =
1.0101 DIS, 1 STRCon = 1.0752 STRC). The page's `sharesMultiplier` says how
many, and the figure shown is always per share:

    share price = token price / shares per token

Where it comes from: the asset page `app.ondo.finance/assets/<slug>` is
server-rendered and answers plain HTTPS. Its embedded data carries
`"symbol":"DISon","initialStatistics":{"primaryMarket":{"price":...,
"sharesMultiplier":...}}` and `"assetTradingStatus":{"currentSession":...}`.
Both are read *anchored on the asset's own symbol*: the same page also carries
other tokens' prices ("Investors Also Own"). The `/api/` paths are never
asked for (robots.txt keeps them out, see `ondolist`).

Rules:
* It is a separate figure, never a bar. The chart line and the trend label
  stay on Yahoo's closes, so a table row and the chart it opens still score
  the same series (invariant 1). Only the chart route asks, on a read;
  no sweep or warmer does.
* Overnight only: the page must say `overnight` and the clock must agree
  (`yahoo_chart.us_overnight`, checked by the caller).
* A price more than `MAX_GAP` from the last close is refused as a misread.
* A failure is None and the chart keeps the last close (invariant 3). Kept in
  memory for `TTL` seconds, failures too, so a dead page is not hammered.
"""

from __future__ import annotations

import html as html_tools
import re
import threading
import time
import urllib.request

import faults
import ondolist
import sourcestats

PAGE = "https://app.ondo.finance/assets/%s"
TTL = 60
TIMEOUT = 15
MAX_GAP = 0.15
USER_AGENT = "Mozilla/5.0 (asset-price-display)"

_memo: dict[str, tuple[float, dict | None]] = {}
_lock = threading.Lock()


def slug_for(ticker: str, shelf_record: dict | None) -> str | None:
    """The shelf's own slug for a stock or ETF ticker (`DIS` -> `dison`,
    `BRK-B` -> whatever the shelf spells), or None when it is not listed."""
    if not shelf_record or not ticker:
        return None
    want = re.sub(r"[.\-]", "", str(ticker).strip().lower())
    for slug in shelf_record.get("slugs") or ():
        base = ondolist.token_ticker(slug)
        if base and re.sub(r"[.\-]", "", base.lower()) == want:
            return slug
    return None


def _number(text) -> float | None:
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def parse(html: str, slug: str) -> dict | None:
    """Token price, shares per token and session for `slug`'s own asset."""
    text = html_tools.unescape(html or "").replace('\\"', '"')
    sym = re.escape(slug[:-len(ondolist.TOKEN_SUFFIX)]) + "on"
    stats = re.search(r'"symbol":"(%s)",(?:\"assetMarket\":\{[^{}]*\},)?'
                      r'"initialStatistics":\{"primaryMarket":(\{[^{}]*\})'
                      % sym, text, re.IGNORECASE)
    if not stats:
        return None
    block = stats.group(2)
    price = re.search(r'"price":"([0-9.]+)"', block)
    shares = re.search(r'"sharesMultiplier":"([0-9.]+)"', block)
    token_price = _number(price.group(1)) if price else None
    per_token = _number(shares.group(1)) if shares else None
    if token_price is None or per_token is None:
        return None
    status = re.search(r'"symbol":"%s","assetTradingStatus":(\{[^{}]*\})' % sym,
                       text, re.IGNORECASE)
    session = None
    if status:
        found = re.search(r'"currentSession":"([A-Za-z_-]+)"', status.group(1))
        session = found.group(1) if found else None
    return {"token": stats.group(1), "tokenPrice": token_price,
            "sharesPerToken": per_token, "session": session}


def _fetch_untimed(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.read().decode("utf-8", "replace")


def _fetch(url: str) -> str:
    with sourcestats.timed(url):
        return _fetch_untimed(url)


def _read(slug: str, now: float) -> dict | None:
    with _lock:
        hit = _memo.get(slug)
    if hit and now - hit[0] < TTL:
        return hit[1]
    try:
        found = parse(_fetch(PAGE % slug), slug)
        if found:
            found["readAt"] = int(now)
    except Exception as exc:                      # noqa: BLE001 - an outage, not a price
        faults.note("Ondo overnight price", exc)
        found = None
    with _lock:
        _memo[slug] = (now, found)
    return found


def overnight(ticker: str, last_close: float | None,
              now: float | None = None) -> dict | None:
    """The overnight price per share for `ticker`, or None.

    None when the ticker has no Ondo token, the page could not be read, the
    page does not say the overnight session is trading, or the figure is more
    than `MAX_GAP` from `last_close`.
    """
    now = time.time() if now is None else now
    slug = slug_for(ticker, ondolist.shelf(now))
    if not slug:
        return None
    found = _read(slug, now)
    if not found or found.get("session") != "overnight":
        return None
    share = found["tokenPrice"] / found["sharesPerToken"]
    if last_close and last_close > 0 and abs(share / last_close - 1) > MAX_GAP:
        faults.note("Ondo overnight price",
                    ValueError("%s %.4f far from close %.4f" % (slug, share, last_close)))
        return None
    return {
        "price": share,
        "tokenPrice": found["tokenPrice"],
        "sharesPerToken": found["sharesPerToken"],
        "token": found["token"],
        "readAt": found.get("readAt"),
        "source": "Ondo",
        "url": PAGE % slug,
    }


def reset() -> None:
    with _lock:
        _memo.clear()
